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
except ImportError:
    pystray = None


APP_DIR = Path(__file__).resolve().parent
APP_DATA_DIR = Path(os.environ.get("APPDATA", Path.home())) / "MosaicWallpaper"
CONFIG_FILE = APP_DATA_DIR / "config.json"
LEGACY_CONFIG_FILE = APP_DIR / "config.json"
STARTUP_KEY = r"Software\Microsoft\Windows\CurrentVersion\Run"
STARTUP_VALUE = "MosaicWallpaper"
BACKGROUND = (17, 25, 42)
ACCENT = "#36d9ff"
DEFAULTS = {
    "folder": str(Path.home() / "Pictures"),
    "width": 5860,
    "height": 2160,
    "count": 150,
    "rows": 6,
    "interval": 150,
    "auto": False,
    "style_mode": "Difuminado",
    "startup": False,
}
EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}
MAX_IMAGE_COUNT = 5000


def load_config() -> dict:
    for path in (CONFIG_FILE, LEGACY_CONFIG_FILE):
        try:
            saved = json.loads(path.read_text(encoding="utf-8"))
            config = {**DEFAULTS, **saved}
            if "style_mode" not in saved:
                config["style_mode"] = "Saturado" if saved.get("fit_mode") == "Llenar (recortar)" else "Difuminado"
            config["rows"] = saved.get("rows", 6)
            return config
        except (OSError, ValueError, TypeError):
            continue
    return DEFAULTS.copy()


def recommended_count(width: int, height: int, rows: int, source_aspect: float = 16 / 9, available: int = 0) -> int:
    """Estimate tiles needed for fixed row height and typical image proportions."""
    rows = max(1, rows)
    source_aspect = max(0.35, min(source_aspect, 4.0))
    row_height = height / rows
    per_row = max(1, math.ceil(width / (row_height * source_aspect)))
    count = rows * per_row
    count = min(count, MAX_IMAGE_COUNT)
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


def make_mosaic(folder: Path, width: int, height: int, count: int, rows: int, style_mode: str) -> tuple[Image.Image, int]:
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

    if style_mode == "Saturado":
        # Match original.py: proportional thumbnails, pasted left-to-right, then
        # wrap to the next line. The selected row count controls thumbnail height.
        canvas = Image.new("RGB", (width, height), "black")
        x = 0
        y = 0
        max_tile_size = (max(1, width // 2), max(1, height // rows))
        used = 0
        for path in usable:
            try:
                with Image.open(path) as source:
                    image = ImageOps.exif_transpose(source).convert("RGB")
                    image.thumbnail(max_tile_size, Image.Resampling.LANCZOS)
                canvas.paste(image, (x, y))
                x += image.width
                if x >= width:
                    x = 0
                    y += image.height
                used += 1
            except (OSError, ValueError, Image.DecompressionBombError):
                continue
        return canvas, used

    rows = max(1, min(rows, len(usable)))
    base, extra = divmod(len(usable), rows)
    row_counts = [base + (1 if row < extra else 0) for row in range(rows)]
    canvas = Image.new("RGB", (width, height), BACKGROUND)
    used = 0
    image_index = 0

    for row, columns in enumerate(row_counts):
        y0 = round(height * row / rows)
        y1 = round(height * (row + 1) / rows)
        cell_h = max(1, y1 - y0)
        group = usable[image_index:image_index + columns]
        image_index += columns
        widths = [round(width * (column + 1) / columns) - round(width * column / columns) for column in range(columns)]

        x0 = 0
        for path, cell_w in zip(group, widths):
            cell_w = max(1, cell_w)
            try:
                with Image.open(path) as source:
                    source = ImageOps.exif_transpose(source).convert("RGBA")
                    tile = ImageOps.fit(source, (cell_w, cell_h), method=Image.Resampling.LANCZOS)
                    tile = tile.filter(ImageFilter.GaussianBlur(radius=max(5, cell_h // 12)))
                    contained = ImageOps.contain(source, (cell_w, cell_h), method=Image.Resampling.LANCZOS)
                    tile.alpha_composite(contained, ((cell_w - contained.width) // 2, (cell_h - contained.height) // 2))
                    canvas.paste(tile.convert("RGB"), (x0, y0))
                    used += 1
            except (OSError, ValueError, Image.DecompressionBombError):
                pass
            x0 += cell_w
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
        self.style_preview_job = None
        self.preview_image = None
        self.tray_icon = None
        self.folder_aspect = 16 / 9
        self.available_images = 0
        self.folder_scan_job = None
        self.folder_scan_id = 0
        self.output = APP_DATA_DIR / "mosaic-wallpaper.jpg"

        root.title("MOSAIC // WALLPAPER")
        root.geometry("1200x780")
        root.minsize(940, 660)
        root.configure(bg="#080d18")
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
        style.configure("TFrame", background="#080d18")
        style.configure("Card.TFrame", background="#101a2b")
        style.configure("TLabel", background="#080d18", foreground="#dce8ff", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI Semibold", 23), foreground="#f3f7ff")
        style.configure("Eyebrow.TLabel", font=("Segoe UI", 9, "bold"), foreground=ACCENT)
        style.configure("CardEyebrow.TLabel", background="#101a2b", foreground=ACCENT, font=("Segoe UI", 9, "bold"))
        style.configure("Hint.TLabel", foreground="#8293b2")
        style.configure("Card.TLabel", background="#101a2b", foreground="#cbd8f0")
        style.configure("CardHint.TLabel", background="#101a2b", foreground="#8293b2")
        style.configure("TButton", font=("Segoe UI Semibold", 9), padding=(12, 8), background="#1a2940", foreground="#e9f2ff", borderwidth=0)
        style.map("TButton", background=[("active", "#263957"), ("disabled", "#151e2d")], foreground=[("disabled", "#65748d")])
        style.configure("Accent.TButton", background="#36d9ff", foreground="#07111d", font=("Segoe UI Semibold", 10), padding=(15, 9))
        style.map("Accent.TButton", background=[("active", "#78e8ff")])
        style.configure("TEntry", padding=8, fieldbackground="#0b1322", foreground="#f3f7ff", insertcolor=ACCENT, bordercolor="#283956")
        style.configure("TSpinbox", padding=7, fieldbackground="#0b1322", foreground="#f3f7ff", arrowcolor=ACCENT)
        style.configure("TCheckbutton", background="#101a2b", foreground="#cbd8f0", font=("Segoe UI", 10))
        style.map("TCheckbutton", foreground=[("active", "#ffffff")], background=[("active", "#101a2b")])
        style.configure("Card.TRadiobutton", background="#101a2b", foreground="#cbd8f0", font=("Segoe UI", 10))
        style.map("Card.TRadiobutton", foreground=[("active", "#ffffff")], background=[("active", "#101a2b")])

    def _build(self):
        outer = ttk.Frame(self.root, padding=20)
        outer.pack(fill="both", expand=True)

        header = ttk.Frame(outer)
        header.pack(fill="x", pady=(0, 16))
        logo = tk.Canvas(header, width=42, height=42, bg="#080d18", highlightthickness=0)
        logo.pack(side="left", padx=(0, 12))
        logo.create_rectangle(4, 4, 18, 18, outline=ACCENT, width=2)
        logo.create_rectangle(24, 4, 38, 18, fill="#825bff", outline="#825bff")
        logo.create_rectangle(4, 24, 18, 38, fill="#825bff", outline="#825bff")
        logo.create_rectangle(24, 24, 38, 38, outline=ACCENT, width=2)
        titles = ttk.Frame(header)
        titles.pack(side="left", fill="x", expand=True)
        ttk.Label(titles, text="MOSAIC // WALLPAPER", style="Title.TLabel").pack(anchor="w")
        ttk.Label(titles, text="DESKTOP ENGINE  /  CONTROL DE COMPOSICIÓN", style="Eyebrow.TLabel").pack(anchor="w", pady=(2, 0))

        body = ttk.Frame(outer)
        body.pack(fill="both", expand=True)
        settings = ttk.Frame(body, style="Card.TFrame", padding=16, width=360)
        settings.pack(side="left", fill="y")
        settings.pack_propagate(False)
        main = ttk.Frame(body, style="Card.TFrame", padding=16)
        main.pack(side="left", fill="both", expand=True, padx=(14, 0))

        ttk.Label(settings, text="AJUSTES DEL MOSAICO", style="Eyebrow.TLabel").pack(anchor="w", pady=(0, 12))
        self.folder_var = tk.StringVar(value=str(self.config["folder"]))
        self.width_var = tk.StringVar(value=str(self.config["width"]))
        self.height_var = tk.StringVar(value=str(self.config["height"]))
        self.count_var = tk.StringVar(value=str(self.config["count"]))
        self.rows_var = tk.StringVar(value=str(self.config["rows"]))
        self.interval_var = tk.StringVar(value=str(self.config["interval"]))
        self.auto_var = tk.BooleanVar(value=bool(self.config["auto"]))
        self.style_mode_var = tk.StringVar(value=self.config["style_mode"])
        self.startup_var = tk.BooleanVar(value=bool(self.config["startup"]))
        self.folder_var.trace_add("write", self._queue_folder_scan)
        self.height_var.trace_add("write", self._update_row_hint)
        self.rows_var.trace_add("write", self._update_row_hint)
        self.width_var.trace_add("write", self._update_recommendation)
        self.height_var.trace_add("write", self._update_recommendation)
        self.rows_var.trace_add("write", self._update_recommendation)
        self.style_mode_var.trace_add("write", self._on_style_change)

        form = ttk.Frame(settings, style="Card.TFrame")
        form.pack(fill="x")
        form.columnconfigure(0, weight=1)
        self._field_label(form, "01  /  CARPETA", 0)
        ttk.Entry(form, textvariable=self.folder_var).grid(row=1, column=0, sticky="ew", pady=(0, 5))
        ttk.Button(form, text="EXPLORAR CARPETA", command=self._browse).grid(row=2, column=0, sticky="ew", pady=(0, 11))

        self._field_label(form, "02  /  RESOLUCIÓN", 3)
        size = ttk.Frame(form, style="Card.TFrame")
        size.grid(row=4, column=0, sticky="w", pady=(0, 10))
        ttk.Entry(size, textvariable=self.width_var, width=9).pack(side="left")
        ttk.Label(size, text="  ×  ", style="Card.TLabel").pack(side="left")
        ttk.Entry(size, textvariable=self.height_var, width=9).pack(side="left")

        self._field_label(form, "03  /  IMÁGENES", 5)
        ttk.Entry(form, textvariable=self.count_var, width=12).grid(row=6, column=0, sticky="w", pady=(0, 4))
        self.recommendation = ttk.Label(form, text="", style="CardHint.TLabel", wraplength=320)
        self.recommendation.grid(row=7, column=0, sticky="w", pady=(0, 5))
        ttk.Button(form, text="USAR CANTIDAD SUGERIDA", command=self._use_recommended).grid(row=8, column=0, sticky="ew", pady=(0, 11))

        self._field_label(form, "04  /  FILAS", 9)
        row_control = ttk.Frame(form, style="Card.TFrame")
        row_control.grid(row=10, column=0, sticky="ew", pady=(0, 3))
        ttk.Spinbox(row_control, from_=1, to=60, textvariable=self.rows_var, width=8).pack(side="left")
        self.row_hint = ttk.Label(row_control, text="", style="CardHint.TLabel")
        self.row_hint.pack(side="left", padx=(10, 0))

        self._field_label(form, "05  /  ESTILO", 11)
        self.mode_radios = []
        diffuse = ttk.Radiobutton(form, text="DIFUMINADO", variable=self.style_mode_var, value="Difuminado", style="Card.TRadiobutton")
        diffuse.grid(row=12, column=0, sticky="w", pady=2)
        saturated = ttk.Radiobutton(form, text="SATURADO · ORIGINAL", variable=self.style_mode_var, value="Saturado", style="Card.TRadiobutton")
        saturated.grid(row=13, column=0, sticky="w", pady=2)
        self.mode_radios.extend([diffuse, saturated])
        ttk.Label(form, text="Original: miniaturas proporcionales en secuencia.", style="CardHint.TLabel", wraplength=320).grid(row=14, column=0, sticky="w", pady=(1, 10))

        self._field_label(form, "06  /  INTERVALO · MIN", 15)
        ttk.Entry(form, textvariable=self.interval_var, width=10).grid(row=16, column=0, sticky="w", pady=(0, 8))
        ttk.Checkbutton(form, text="CAMBIO AUTOMÁTICO", variable=self.auto_var, command=self._toggle_auto).grid(row=17, column=0, sticky="w", pady=2)
        ttk.Checkbutton(form, text="INICIAR CON WINDOWS", variable=self.startup_var, command=self._toggle_startup).grid(row=18, column=0, sticky="w", pady=2)

        toolbar = ttk.Frame(main, style="Card.TFrame")
        toolbar.pack(fill="x", pady=(0, 12))
        ttk.Label(toolbar, text="VISTA PRINCIPAL", style="Eyebrow.TLabel").pack(side="left", pady=8)
        self.save_button = ttk.Button(toolbar, text="GUARDAR AJUSTES", command=self._save)
        self.save_button.pack(side="right", padx=(8, 0))
        self.apply_button = ttk.Button(toolbar, text="GENERAR Y APLICAR", style="Accent.TButton", command=lambda: self._generate(apply=True))
        self.apply_button.pack(side="right")
        self.preview_button = ttk.Button(toolbar, text="VISTA PREVIA", command=self._generate)
        self.preview_button.pack(side="right", padx=(8, 0))

        preview_card = ttk.Frame(main, style="Card.TFrame", padding=10)
        preview_card.pack(fill="both", expand=True)
        self.preview = ttk.Label(preview_card, text="PREVIEW // AÚN SIN GENERAR", anchor="center", style="CardHint.TLabel")
        self.preview.pack(fill="both", expand=True)
        self.status = tk.StringVar(value="SISTEMA LISTO  ·  LA VENTANA SE PUEDE MINIMIZAR A LA BANDEJA")
        ttk.Label(main, textvariable=self.status, style="Eyebrow.TLabel", wraplength=760).pack(anchor="w", pady=(10, 0))
        self._update_recommendation()
        self._update_row_hint()

    def _on_style_change(self, *_):
        if not hasattr(self, "preview"):
            return
        self.preview_image = None
        self.preview.configure(image="", text=f"ESTILO {self.style_mode_var.get().upper()} SELECCIONADO\nGenera una vista previa para ver este render.")
        if hasattr(self, "status"):
            self.status.set(f"ESTILO {self.style_mode_var.get().upper()}  ·  VISTA PREVIA PENDIENTE")
        if self.style_preview_job:
            self.root.after_cancel(self.style_preview_job)
        self.style_preview_job = self.root.after(180, self._render_selected_style)

    def _render_selected_style(self):
        self.style_preview_job = None
        self._generate(apply=False)

    def _field_label(self, parent, text, row):
        ttk.Label(parent, text=text, style="CardEyebrow.TLabel").grid(row=row, column=0, sticky="w", pady=7, padx=(0, 16))

    def _update_row_hint(self, *_):
        try:
            height, rows = int(self.height_var.get()), int(self.rows_var.get())
            if rows < 1:
                raise ValueError
            self.row_hint.configure(text=f"{height} // {rows} = {height // rows} px")
            self._update_recommendation()
        except (ValueError, tk.TclError):
            self.row_hint.configure(text="Ingresa filas y altura válidas")

    def _update_recommendation(self, *_):
        try:
            width, height = int(self.width_var.get()), int(self.height_var.get())
            rows = int(self.rows_var.get())
            if width < 1 or height < 1 or rows < 1:
                raise ValueError
            count = recommended_count(width, height, rows, self.folder_aspect, self.available_images)
            detail = f" · {self.available_images} archivos compatibles" if self.available_images else " · analizando carpeta"
            self.recommendation.configure(text=f"SUGERENCIA  {count} imágenes  /  {rows} filas{detail}")
        except (ValueError, tk.TclError):
            self.recommendation.configure(text="Ingresa una resolución y número de filas válidos")

    def _use_recommended(self):
        try:
            count = recommended_count(int(self.width_var.get()), int(self.height_var.get()), int(self.rows_var.get()), self.folder_aspect, self.available_images)
            self.count_var.set(str(count))
        except ValueError:
            messagebox.showerror("Resolución inválida", "Ingresa valores enteros para la resolución y las filas.")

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
            "rows": int(self.rows_var.get()),
            "interval": int(self.interval_var.get()),
            "auto": bool(self.auto_var.get()),
            "style_mode": self.style_mode_var.get(),
            "startup": bool(self.startup_var.get()),
        }
        if not Path(values["folder"]).is_dir():
            raise ValueError("Selecciona una carpeta de imágenes existente.")
        if not 320 <= values["width"] <= 12000 or not 240 <= values["height"] <= 12000:
            raise ValueError("La resolución debe estar entre 320×240 y 12000×12000.")
        if values["width"] * values["height"] > 100_000_000:
            raise ValueError("La resolución supera los 100 megapíxeles y requiere demasiada memoria.")
        if not 1 <= values["count"] <= MAX_IMAGE_COUNT or not 1 <= values["rows"] <= min(60, values["height"]):
            raise ValueError("Usa entre 1 y 5000 imágenes y entre 1 y 60 filas.")
        if values["count"] > values["width"] * values["rows"]:
            raise ValueError("La cantidad de imágenes es demasiado alta para el ancho y filas seleccionados.")
        if values["interval"] < 1:
            raise ValueError("El intervalo debe ser de al menos 1 minuto.")
        return values

    def _save(self, quiet=False):
        try:
            self.config = self._values()
            APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
            CONFIG_FILE.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")
            self.status.set("AJUSTES GUARDADOS")
            if self.timer and self.config["auto"]:
                self._schedule()
            if not quiet:
                messagebox.showinfo("Mosaic Wallpaper", "Los ajustes quedaron guardados.")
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
            self.status.set("ARRANQUE DE WINDOWS ACTUALIZADO")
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
        config = self.config.copy()
        self.apply_button.state(["disabled"])
        self.preview_button.state(["disabled"])
        for radio in self.mode_radios:
            radio.state(["disabled"])
        self.status.set(f"GENERANDO MOSAICO {config['style_mode'].upper()}…")
        threading.Thread(target=self._worker, args=(apply, config), daemon=True).start()

    def _worker(self, apply, config):
        try:
            mosaic, used = make_mosaic(
                Path(config["folder"]),
                config["width"],
                config["height"],
                config["count"],
                config["rows"],
                config["style_mode"],
            )
            APP_DATA_DIR.mkdir(parents=True, exist_ok=True)
            mosaic.save(self.output, "JPEG", quality=94, optimize=True)
            if apply:
                apply_wallpaper(self.output)
            self.events.put(("done", mosaic.copy(), used, apply, config["style_mode"]))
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
                    self.status.set(f"CARPETA LISTA  ·  {aspect:.2f}:1  ·  {count} IMÁGENES")
                else:
                    self.status.set(f"NO SE PUDO ANALIZAR LA CARPETA  ·  {error}")
            self.root.after(100, self._poll_events)
            return
        self.busy = False
        self.apply_button.state(["!disabled"])
        self.preview_button.state(["!disabled"])
        for radio in self.mode_radios:
            radio.state(["!disabled"])
        if event[0] == "error":
            self.status.set("ERROR AL GENERAR EL MOSAICO")
            messagebox.showerror("Error al crear el collage", event[1])
        else:
            _, mosaic, used, applied, style_mode = event
            mosaic.thumbnail((780, 340), Image.Resampling.LANCZOS)
            from PIL import ImageTk

            self.preview_image = ImageTk.PhotoImage(mosaic)
            self.preview.configure(image=self.preview_image, text="")
            self.preview_mode = style_mode
            self.status.set(f"RENDER {style_mode.upper()} COMPLETO  ·  {used} IMÁGENES")
            if applied:
                self.status.set(f"FONDO {style_mode.upper()} APLICADO  ·  {used} IMÁGENES  ·  ACTIVA EN SEGUNDO PLANO")
        if self.auto_var.get():
            self._schedule()
        self.root.after(100, self._poll_events)

    def _schedule(self):
        if self.timer:
            self.root.after_cancel(self.timer)
        self.timer = self.root.after(self.config["interval"] * 60_000, lambda: self._generate(apply=True))

    def _start_tray_icon(self):
        if pystray is None:
            self.status.set("BANDEJA NO DISPONIBLE  ·  instala los requisitos")
            return
        icon_image = Image.new("RGB", (64, 64), (8, 13, 24))
        draw = ImageDraw.Draw(icon_image)
        draw.rectangle((8, 8, 27, 27), outline=(54, 217, 255), width=3)
        draw.rectangle((35, 8, 55, 27), fill=(130, 91, 255))
        draw.rectangle((8, 35, 27, 55), fill=(130, 91, 255))
        draw.rectangle((35, 35, 55, 55), outline=(54, 217, 255), width=3)
        menu = pystray.Menu(
            pystray.MenuItem("Mostrar panel", lambda icon, item: self.root.after(0, self._show_window)),
            pystray.MenuItem("Generar y aplicar", lambda icon, item: self.root.after(0, lambda: self._generate(apply=True))),
            pystray.MenuItem("Salir", lambda icon, item: self.root.after(0, self._exit)),
        )
        self.tray_icon = pystray.Icon("MosaicWallpaper", icon_image, "Mosaic Wallpaper", menu)
        self.tray_icon.run_detached()

    def _show_window(self):
        self.root.deiconify()
        self.root.lift()

    def _hide_to_tray(self):
        if pystray is None:
            messagebox.showwarning("Bandeja no disponible", "La ventana seguirá abierta porque no se encontró pystray.")
            return
        self.root.withdraw()
        if self.tray_icon:
            self.tray_icon.notify("La app sigue activa en segundo plano.", "Mosaic Wallpaper")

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
