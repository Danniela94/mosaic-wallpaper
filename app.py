"""Configura mosaicos de imágenes y los aplica como fondo en Windows."""

from __future__ import annotations

import json
import math
import os
import random
import statistics
import sys
import threading
import tkinter as tk
from pathlib import Path
from queue import Empty, Queue
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageDraw, ImageFilter, ImageOps

try:
    import pystray
except ImportError:  # Permite ejecutar la interfaz durante desarrollo sin la bandeja.
    pystray = None


APP_DIR = Path(__file__).resolve().parent
APP_DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "MosaicWallpaper"
CONFIG_FILE = APP_DATA_DIR / "config.json"
LEGACY_CONFIG_FILE = APP_DIR / "config.json"
STARTUP_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_VALUE = "MosaicWallpaper"
TARGET_TILE_WIDTH = 320
TARGET_TILE_HEIGHT = 180
BACKGROUND = (31, 36, 48)
DEFAULTS = {
    "folder": str(Path.home() / "Pictures"),
    "width": 5860,
    "height": 2160,
    "count": 150,
    "interval": 150,
    "auto": False,
    "fit_mode": "Sin recortar",
    "startup": False,
}
EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}


def load_config() -> dict:
    for path in (CONFIG_FILE, LEGACY_CONFIG_FILE):
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            return {**DEFAULTS, **saved}
        except (OSError, ValueError, TypeError):
            continue
    return DEFAULTS.copy()


def recommended_count(width: int, height: int, source_aspect: float = 16 / 9, available: int = 0) -> int:
    """Suggest enough tiles for the screen and the collection's typical image shape."""
    source_aspect = max(0.35, min(source_aspect, 4.0))
    tile_area = TARGET_TILE_HEIGHT**2 * source_aspect
    count = max(1, math.ceil(width * height / tile_area))
    return min(count, available) if available > 0 else count


def measure_folder(folder: Path) -> tuple[float, int]:
    """Estimate the typical image aspect ratio from up to 500 files."""
    files = [path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in EXTENSIONS]
    sample = random.sample(files, min(500, len(files)))
    aspects: list[float] = []
    for path in sample:
        try:
            with Image.open(path) as image:
                width, height = image.size
                if image.getexif().get(274) in (5, 6, 7, 8):
                    width, height = height, width
                if height:
                    aspects.append(width / height)
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    return (statistics.median(aspects) if aspects else 16 / 9), len(files)


def make_mosaic(folder: Path, width: int, height: int, count: int, fit_mode: str, source_aspect: float) -> tuple[Image.Image, int]:
    files = [path for path in folder.iterdir() if path.is_file() and path.suffix.lower() in EXTENSIONS]
    if not files:
        raise ValueError("No encontré imágenes compatibles en esa carpeta.")

    candidates = random.sample(files, min(count, len(files)))
    usable: list[Path] = []
    for path in candidates:
        try:
            with Image.open(path) as source:
                source.verify()
            usable.append(path)
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    if not usable:
        raise ValueError("No pude leer imágenes válidas en esa carpeta.")

    # Match cell proportions to the selected folder while covering the full canvas.
    target_aspect = max(0.35, min(source_aspect, 4.0))
    rows = max(1, min(len(usable), round(math.sqrt(len(usable) * height * target_aspect / width))))
    base, extra = divmod(len(usable), rows)
    row_counts = [base + (1 if row < extra else 0) for row in range(rows)]
    canvas = Image.new("RGB", (width, height), BACKGROUND)
    used = 0
    image_index = 0

    for row, columns in enumerate(row_counts):
        y0 = round(height * row / rows)
        y1 = round(height * (row + 1) / rows)
        cell_h = y1 - y0
        for column in range(columns):
            x0 = round(width * column / columns)
            x1 = round(width * (column + 1) / columns)
            cell_w = x1 - x0
            path = usable[image_index]
            image_index += 1
            try:
                with Image.open(path) as source:
                    source = ImageOps.exif_transpose(source).convert("RGBA")
                    if fit_mode == "Llenar (recortar)":
                        tile = ImageOps.fit(source, (cell_w, cell_h), method=Image.Resampling.LANCZOS)
                    else:
                        # The full image stays visible; a blurred cover of that same image
                        # fills the side bands so portrait photos do not sit in dark bars.
                        tile = ImageOps.fit(source, (cell_w, cell_h), method=Image.Resampling.LANCZOS)
                        tile = tile.filter(ImageFilter.GaussianBlur(radius=max(5, min(cell_w, cell_h) // 12)))
                        contained = ImageOps.contain(source, (cell_w, cell_h), method=Image.Resampling.LANCZOS)
                        tile.alpha_composite(contained, ((cell_w - contained.width) // 2, (cell_h - contained.height) // 2))
                    canvas.paste(tile.convert("RGB"), (x0, y0))
                    used += 1
            except (OSError, ValueError, Image.DecompressionBombError):
                # Keep the cell filled with the neutral background if a file changes mid-run.
                continue
    return canvas, used


def apply_wallpaper(path: Path) -> None:
    if os.name != "nt":
        raise OSError("Aplicar el fondo está disponible en Windows.")
    import ctypes

    if not ctypes.windll.user32.SystemParametersInfoW(20, 0, str(path), 3):
        raise OSError("Windows no pudo aplicar el fondo de pantalla.")


class MosaicApp:
    def __init__(self, root: tk.Tk):
        self.root = root
        self.config = load_config()
        self.events: Queue = Queue()
        self.busy = False
        self.timer = None
        self.preview_image = None
        self.tray_icon = None
        self.folder_aspect = 16 / 9
        self.available_images = 0
        self.folder_scan_job = None
        self.folder_scan_id = 0
        self.output = APP_DATA_DIR / "mosaic-wallpaper.jpg"

        root.title("Mosaic Wallpaper")
        root.geometry("820x720")
        root.minsize(700, 650)
        root.configure(bg="#f4f6f8")
        self._style()
        self._build()
        self._start_tray_icon()
        root.after(100, self._poll_events)
        root.after(350, self._scan_folder_profile)
        root.protocol("WM_DELETE_WINDOW", self._hide_to_tray)
        if self.auto_var.get():
            root.after(250, lambda: self._generate(apply=True))

    def _style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#f4f6f8")
        style.configure("Card.TFrame", background="white")
        style.configure("TLabel", background="#f4f6f8", foreground="#263244", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 20, "bold"), foreground="#172033")
        style.configure("Hint.TLabel", foreground="#64748b")
        style.configure("Card.TLabel", background="white")
        style.configure("TButton", font=("Segoe UI", 10), padding=(12, 8))
        style.configure("Accent.TButton", background="#4f46e5", foreground="white", font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#4338ca")])
        style.configure("TEntry", padding=7)
        style.configure("TCheckbutton", background="white", font=("Segoe UI", 10))
        style.configure("Card.TRadiobutton", background="white", font=("Segoe UI", 10))

    def _build(self):
        outer = ttk.Frame(self.root, padding=24)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Mosaic Wallpaper", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text="Configura y aplica un collage como fondo. Al cerrar, seguirá activa en la bandeja del sistema.", style="Hint.TLabel", wraplength=760).pack(anchor="w", pady=(3, 16))

        card = ttk.Frame(outer, style="Card.TFrame", padding=18)
        card.pack(fill="x")
        card.columnconfigure(1, weight=1)
        self.folder_var = tk.StringVar(value=str(self.config["folder"]))
        self.width_var = tk.StringVar(value=str(self.config["width"]))
        self.height_var = tk.StringVar(value=str(self.config["height"]))
        self.count_var = tk.StringVar(value=str(self.config["count"]))
        self.interval_var = tk.StringVar(value=str(self.config["interval"]))
        self.auto_var = tk.BooleanVar(value=bool(self.config["auto"]))
        self.fit_mode_var = tk.StringVar(value=self.config["fit_mode"])
        self.startup_var = tk.BooleanVar(value=bool(self.config["startup"]))
        self.folder_var.trace_add("write", self._queue_folder_scan)

        ttk.Label(card, text="Carpeta de imágenes", style="Card.TLabel").grid(row=0, column=0, sticky="w", pady=7, padx=(0, 12))
        ttk.Entry(card, textvariable=self.folder_var).grid(row=0, column=1, sticky="ew", pady=7)
        ttk.Button(card, text="Elegir…", command=self._browse).grid(row=0, column=2, padx=(8, 0), pady=7)

        ttk.Label(card, text="Resolución del mosaico", style="Card.TLabel").grid(row=1, column=0, sticky="w", pady=7, padx=(0, 12))
        size = ttk.Frame(card, style="Card.TFrame")
        size.grid(row=1, column=1, columnspan=2, sticky="w", pady=7)
        ttk.Entry(size, textvariable=self.width_var, width=10).pack(side="left")
        ttk.Label(size, text=" × ", style="Card.TLabel").pack(side="left")
        ttk.Entry(size, textvariable=self.height_var, width=10).pack(side="left")

        ttk.Label(card, text="Imágenes por collage", style="Card.TLabel").grid(row=2, column=0, sticky="w", pady=7, padx=(0, 12))
        ttk.Entry(card, textvariable=self.count_var, width=12).grid(row=2, column=1, sticky="w", pady=7)
        suggestion = ttk.Frame(card, style="Card.TFrame")
        suggestion.grid(row=3, column=1, columnspan=2, sticky="w", pady=(0, 6))
        self.recommendation = ttk.Label(suggestion, text="", style="Hint.TLabel")
        self.recommendation.pack(side="left")
        ttk.Button(suggestion, text="Usar sugerida", command=self._use_recommended).pack(side="left", padx=(10, 0))
        self.width_var.trace_add("write", self._update_recommendation)
        self.height_var.trace_add("write", self._update_recommendation)

        ttk.Label(card, text="Encuadre", style="Card.TLabel").grid(row=4, column=0, sticky="w", pady=7, padx=(0, 12))
        modes = ttk.Frame(card, style="Card.TFrame")
        modes.grid(row=4, column=1, columnspan=2, sticky="w", pady=7)
        ttk.Radiobutton(modes, text="Mostrar completa (sin recortar)", variable=self.fit_mode_var, value="Sin recortar", style="Card.TRadiobutton").pack(side="left")
        ttk.Radiobutton(modes, text="Llenar celda (recorta bordes)", variable=self.fit_mode_var, value="Llenar (recortar)", style="Card.TRadiobutton").pack(side="left", padx=(14, 0))

        ttk.Label(card, text="Intervalo automático (minutos)", style="Card.TLabel").grid(row=5, column=0, sticky="w", pady=7, padx=(0, 12))
        ttk.Entry(card, textvariable=self.interval_var, width=12).grid(row=5, column=1, sticky="w", pady=7)
        ttk.Checkbutton(card, text="Cambiar el fondo automáticamente", variable=self.auto_var, command=self._toggle_auto).grid(row=6, column=1, sticky="w", pady=(8, 3))
        ttk.Checkbutton(card, text="Iniciar Mosaic Wallpaper con Windows", variable=self.startup_var, command=self._toggle_startup).grid(row=7, column=1, sticky="w", pady=(3, 2))

        preview_card = ttk.Frame(outer, style="Card.TFrame", padding=12)
        preview_card.pack(fill="both", expand=True, pady=14)
        self.preview = ttk.Label(preview_card, text="La vista previa aparecerá aquí", anchor="center", style="Hint.TLabel")
        self.preview.pack(fill="both", expand=True)
        self.status = tk.StringVar(value="Listo · cerrar la ventana la deja activa en la bandeja")
        ttk.Label(outer, textvariable=self.status, style="Hint.TLabel", wraplength=760).pack(anchor="w", pady=(0, 9))

        actions = ttk.Frame(outer)
        actions.pack(fill="x")
        ttk.Button(actions, text="Guardar configuración", command=self._save).pack(side="left")
        ttk.Button(actions, text="Generar vista previa", command=self._generate).pack(side="right", padx=(8, 0))
        self.apply_button = ttk.Button(actions, text="Generar y aplicar fondo", style="Accent.TButton", command=lambda: self._generate(apply=True))
        self.apply_button.pack(side="right")
        self._update_recommendation()

    def _update_recommendation(self, *_):
        try:
            width, height = int(self.width_var.get()), int(self.height_var.get())
            if width < 1 or height < 1:
                raise ValueError
            count = recommended_count(width, height, self.folder_aspect, self.available_images)
            detail = f" · {self.available_images} disponibles" if self.available_images else " · analizando carpeta…"
            self.recommendation.configure(text=f"Sugerencia: {count} imágenes{detail}")
        except (ValueError, tk.TclError):
            self.recommendation.configure(text="Ingresa una resolución válida para calcular la sugerencia.")

    def _use_recommended(self):
        try:
            self.count_var.set(str(recommended_count(int(self.width_var.get()), int(self.height_var.get()), self.folder_aspect, self.available_images)))
        except ValueError:
            messagebox.showerror("Resolución inválida", "Ingresa el ancho y el alto como números enteros.")

    def _queue_folder_scan(self, *_):
        self.folder_scan_id += 1
        if self.folder_scan_job:
            self.root.after_cancel(self.folder_scan_job)
        self.folder_scan_job = self.root.after(600, self._scan_folder_profile)

    def _scan_folder_profile(self):
        self.folder_scan_job = None
        folder = Path(self.folder_var.get().strip())
        request_id = self.folder_scan_id
        if not folder.is_dir():
            self.available_images = 0
            self._update_recommendation()
            return
        threading.Thread(target=self._folder_profile_worker, args=(folder, request_id), daemon=True).start()

    def _folder_profile_worker(self, folder: Path, request_id: int):
        try:
            aspect, count = measure_folder(folder)
            self.events.put(("profile", request_id, str(folder), aspect, count, None))
        except OSError as error:
            self.events.put(("profile", request_id, str(folder), 16 / 9, 0, str(error)))

    def _browse(self):
        path = filedialog.askdirectory(initialdir=self.folder_var.get() or str(Path.home()))
        if path:
            self.folder_var.set(path)

    def _values(self) -> dict:
        values = {
            "folder": self.folder_var.get().strip(),
            "width": int(self.width_var.get()),
            "height": int(self.height_var.get()),
            "count": int(self.count_var.get()),
            "interval": int(self.interval_var.get()),
            "auto": bool(self.auto_var.get()),
            "fit_mode": self.fit_mode_var.get(),
            "startup": bool(self.startup_var.get()),
        }
        if not Path(values["folder"]).is_dir():
            raise ValueError("Selecciona una carpeta de imágenes existente.")
        if not 320 <= values["width"] <= 12000 or not 240 <= values["height"] <= 12000:
            raise ValueError("La resolución debe estar entre 320×240 y 12000×12000.")
        if values["width"] * values["height"] > 100_000_000:
            raise ValueError("La resolución supera los 100 megapíxeles y requiere demasiada memoria.")
        if not 1 <= values["count"] <= 5000 or values["interval"] < 1:
            raise ValueError("Usa entre 1 y 5000 imágenes y un intervalo de al menos 1 minuto.")
        return values

    def _save(self, quiet=False):
        try:
            self.config = self._values()
            APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
            CONFIG_FILE.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")
            self.status.set("Configuración guardada")
            if self.timer and self.config["auto"]:
                self._schedule()
            if not quiet:
                messagebox.showinfo("Configuración", "Los ajustes quedaron guardados para la próxima vez.")
            return True
        except (ValueError, OSError) as error:
            if not quiet:
                messagebox.showerror("Revisa la configuración", str(error))
            return False

    def _toggle_auto(self):
        if not self._save(quiet=True):
            self.auto_var.set(not self.auto_var.get())
            messagebox.showerror("Revisa la configuración", "Verifica la carpeta y los valores ingresados.")
            return
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        if self.auto_var.get():
            self._generate(apply=True)

    def _toggle_startup(self):
        if not self._save(quiet=True):
            self.startup_var.set(not self.startup_var.get())
            messagebox.showerror("Revisa la configuración", "Verifica la carpeta y los valores ingresados.")
            return
        try:
            import winreg

            with winreg.CreateKeyEx(winreg.HKEY_CURRENT_USER, STARTUP_KEY, 0, winreg.KEY_SET_VALUE) as key:
                if self.startup_var.get():
                    executable = sys.executable
                    if not getattr(sys, "frozen", False):
                        pythonw = Path(executable).with_name("pythonw.exe")
                        if pythonw.exists():
                            executable = str(pythonw)
                        command = f'"{executable}" "{Path(__file__).resolve()}" --background'
                    else:
                        command = f'"{executable}" --background'
                    winreg.SetValueEx(key, STARTUP_VALUE, 0, winreg.REG_SZ, command)
                else:
                    try:
                        winreg.DeleteValue(key, STARTUP_VALUE)
                    except FileNotFoundError:
                        pass
            self.status.set("Inicio de Windows actualizado")
        except OSError as error:
            self.startup_var.set(False)
            self.config["startup"] = False
            self._save(quiet=True)
            messagebox.showerror("No se pudo actualizar el inicio", str(error))

    def _generate(self, apply=False):
        if self.busy:
            return
        if not self._save(quiet=True):
            messagebox.showerror("Revisa la configuración", "Verifica la carpeta y los valores ingresados.")
            return
        self.busy = True
        self.apply_button.state(["disabled"])
        self.status.set("Creando el collage…")
        threading.Thread(target=self._worker, args=(apply,), daemon=True).start()

    def _worker(self, apply):
        try:
            mosaic, used = make_mosaic(
                Path(self.config["folder"]),
                self.config["width"],
                self.config["height"],
                self.config["count"],
                self.config["fit_mode"],
                self.folder_aspect,
            )
            APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
            mosaic.save(self.output, "JPEG", quality=94, optimize=True)
            if apply:
                apply_wallpaper(self.output)
            self.events.put(("done", mosaic.copy(), used, apply))
        except Exception as error:
            self.events.put(("error", str(error)))

    def _poll_events(self):
        try:
            event = self.events.get_nowait()
        except Empty:
            self.root.after(100, self._poll_events)
            return
        if event[0] == "profile":
            _, request_id, folder, aspect, count, error = event
            if request_id == self.folder_scan_id and folder == self.folder_var.get().strip():
                if not error:
                    self.folder_aspect = aspect
                    self.available_images = count
                    self._update_recommendation()
                    self.status.set(f"Carpeta analizada · proporción típica {aspect:.2f}:1 · {count} imágenes")
                else:
                    self.status.set(f"No pude analizar la carpeta: {error}")
            self.root.after(100, self._poll_events)
            return
        self.busy = False
        self.apply_button.state(["!disabled"])
        if event[0] == "error":
            self.status.set("No se pudo crear el collage")
            messagebox.showerror("Error al crear el collage", event[1])
        else:
            _, mosaic, used, applied = event
            mosaic.thumbnail((720, 320), Image.Resampling.LANCZOS)
            from PIL import ImageTk

            self.preview_image = ImageTk.PhotoImage(mosaic)
            self.preview.configure(image=self.preview_image, text="")
            self.status.set(f"Collage creado con {used} imágenes · {self.output}")
            if applied:
                self.status.set(f"Fondo aplicado con {used} imágenes")
        if self.auto_var.get():
            self._schedule()
        self.root.after(100, self._poll_events)

    def _schedule(self):
        if self.timer:
            self.root.after_cancel(self.timer)
        self.timer = self.root.after(self.config["interval"] * 60_000, lambda: self._generate(apply=True))

    def _start_tray_icon(self):
        if pystray is None:
            self.status.set("Bandeja no disponible; instala los requisitos para mantenerla activa al cerrar")
            return
        icon_image = Image.new("RGB", (64, 64), (79, 70, 229))
        draw = ImageDraw.Draw(icon_image)
        draw.rectangle((10, 10, 27, 27), fill="white")
        draw.rectangle((34, 10, 53, 27), fill="#c7d2fe")
        draw.rectangle((10, 34, 27, 53), fill="#c7d2fe")
        draw.rectangle((34, 34, 53, 53), fill="white")
        menu = pystray.Menu(
            pystray.MenuItem("Mostrar ventana", lambda icon, item: self.root.after(0, self._show_window)),
            pystray.MenuItem("Generar y aplicar ahora", lambda icon, item: self.root.after(0, lambda: self._generate(apply=True))),
            pystray.MenuItem("Salir", lambda icon, item: self.root.after(0, self._exit)),
        )
        self.tray_icon = pystray.Icon("MosaicWallpaper", icon_image, "Mosaic Wallpaper", menu)
        self.tray_icon.run_detached()

    def _show_window(self):
        self.root.deiconify()
        self.root.lift()

    def _hide_to_tray(self):
        if pystray is None:
            messagebox.showwarning("Bandeja no disponible", "Instala los requisitos de la aplicación antes de cerrarla. Mientras tanto, la ventana seguirá abierta.")
            return
        self.root.withdraw()
        if self.tray_icon:
            self.tray_icon.notify("La app continuará cambiando el fondo según tu intervalo.", "Mosaic Wallpaper sigue activa")

    def _exit(self):
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        if self.tray_icon:
            self.tray_icon.stop()
            self.tray_icon = None
        self.root.destroy()


if __name__ == "__main__":
    app_root = tk.Tk()
    if "--background" in sys.argv:
        app_root.withdraw()
    MosaicApp(app_root)
    app_root.mainloop()
