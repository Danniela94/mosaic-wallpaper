"""Interfaz sencilla para crear y aplicar mosaicos como fondo de Windows."""

from __future__ import annotations

import json
import math
import os
import random
import threading
from pathlib import Path
from queue import Empty, Queue
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageOps, ImageTk


APP_DIR = Path(__file__).resolve().parent
CONFIG_FILE = APP_DIR / "config.json"
DEFAULTS = {
    "folder": str(Path.home() / "Pictures"),
    "width": 5860,
    "height": 2160,
    "count": 150,
    "interval": 150,
    "auto": False,
}
EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp", ".bmp", ".gif", ".tif", ".tiff"}


def load_config() -> dict:
    try:
        saved = json.loads(CONFIG_FILE.read_text(encoding="utf-8"))
        return {**DEFAULTS, **saved}
    except (OSError, ValueError, TypeError):
        return DEFAULTS.copy()


def make_mosaic(folder: Path, width: int, height: int, count: int) -> tuple[Image.Image, int]:
    files = [p for p in folder.iterdir() if p.is_file() and p.suffix.lower() in EXTENSIONS]
    if not files:
        raise ValueError("No encontré imágenes compatibles en esa carpeta.")
    chosen = random.sample(files, min(count, len(files)))
    columns = max(1, math.ceil(math.sqrt(len(chosen) * width / height)))
    rows = math.ceil(len(chosen) / columns)
    cell_w, cell_h = math.ceil(width / columns), math.ceil(height / rows)
    canvas = Image.new("RGB", (width, height), "#111111")
    for index, path in enumerate(chosen):
        try:
            with Image.open(path) as source:
                image = ImageOps.fit(source.convert("RGB"), (cell_w, cell_h), method=Image.Resampling.LANCZOS)
            x, y = (index % columns) * cell_w, (index // columns) * cell_h
            canvas.paste(image, (x, y))
        except (OSError, ValueError, Image.DecompressionBombError):
            continue
    return canvas, len(chosen)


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
        self.output = Path.home() / "Pictures" / "mosaic-wallpaper.jpg"

        root.title("Mosaic Wallpaper")
        root.geometry("760x610")
        root.minsize(680, 550)
        root.configure(bg="#f4f6f8")
        self._style()
        self._build()
        root.after(100, self._poll_events)
        root.protocol("WM_DELETE_WINDOW", self._close)
        if self.auto_var.get():
            self._schedule()

    def _style(self):
        style = ttk.Style()
        style.theme_use("clam")
        style.configure("TFrame", background="#f4f6f8")
        style.configure("Card.TFrame", background="white")
        style.configure("TLabel", background="#f4f6f8", foreground="#263244", font=("Segoe UI", 10))
        style.configure("Title.TLabel", font=("Segoe UI", 20, "bold"), foreground="#172033")
        style.configure("Hint.TLabel", foreground="#64748b")
        style.configure("TButton", font=("Segoe UI", 10), padding=(12, 8))
        style.configure("Accent.TButton", background="#4f46e5", foreground="white", font=("Segoe UI", 10, "bold"))
        style.map("Accent.TButton", background=[("active", "#4338ca")])
        style.configure("TEntry", padding=7)
        style.configure("TCheckbutton", background="white", font=("Segoe UI", 10))

    def _build(self):
        outer = ttk.Frame(self.root, padding=24)
        outer.pack(fill="both", expand=True)
        ttk.Label(outer, text="Mosaic Wallpaper", style="Title.TLabel").pack(anchor="w")
        ttk.Label(outer, text="Configura, genera y aplica un collage como fondo de escritorio.", style="Hint.TLabel").pack(anchor="w", pady=(3, 18))

        card = ttk.Frame(outer, style="Card.TFrame", padding=18)
        card.pack(fill="x")
        card.columnconfigure(1, weight=1)
        self.folder_var = tk.StringVar(value=str(self.config["folder"]))
        self.width_var = tk.StringVar(value=str(self.config["width"]))
        self.height_var = tk.StringVar(value=str(self.config["height"]))
        self.count_var = tk.StringVar(value=str(self.config["count"]))
        self.interval_var = tk.StringVar(value=str(self.config["interval"]))
        self.auto_var = tk.BooleanVar(value=bool(self.config["auto"]))

        ttk.Label(card, text="Carpeta de imágenes").grid(row=0, column=0, sticky="w", pady=7, padx=(0, 12))
        ttk.Entry(card, textvariable=self.folder_var).grid(row=0, column=1, sticky="ew", pady=7)
        ttk.Button(card, text="Elegir…", command=self._browse).grid(row=0, column=2, padx=(8, 0), pady=7)

        ttk.Label(card, text="Resolución del mosaico").grid(row=1, column=0, sticky="w", pady=7, padx=(0, 12))
        size = ttk.Frame(card, style="Card.TFrame")
        size.grid(row=1, column=1, columnspan=2, sticky="w", pady=7)
        ttk.Entry(size, textvariable=self.width_var, width=10).pack(side="left")
        ttk.Label(size, text=" × ").pack(side="left")
        ttk.Entry(size, textvariable=self.height_var, width=10).pack(side="left")
        ttk.Label(card, text="Imágenes por collage").grid(row=2, column=0, sticky="w", pady=7, padx=(0, 12))
        ttk.Entry(card, textvariable=self.count_var, width=12).grid(row=2, column=1, sticky="w", pady=7)
        ttk.Label(card, text="Intervalo automático (minutos)").grid(row=3, column=0, sticky="w", pady=7, padx=(0, 12))
        ttk.Entry(card, textvariable=self.interval_var, width=12).grid(row=3, column=1, sticky="w", pady=7)
        ttk.Checkbutton(card, text="Cambiar el fondo automáticamente", variable=self.auto_var, command=self._toggle_auto).grid(row=4, column=1, sticky="w", pady=(9, 2))

        preview_card = ttk.Frame(outer, style="Card.TFrame", padding=12)
        preview_card.pack(fill="both", expand=True, pady=16)
        self.preview = ttk.Label(preview_card, text="La vista previa aparecerá aquí", anchor="center", style="Hint.TLabel")
        self.preview.pack(fill="both", expand=True)
        self.status = tk.StringVar(value="Listo")
        ttk.Label(outer, textvariable=self.status, style="Hint.TLabel").pack(anchor="w", pady=(0, 10))
        actions = ttk.Frame(outer)
        actions.pack(fill="x")
        ttk.Button(actions, text="Guardar configuración", command=self._save).pack(side="left")
        ttk.Button(actions, text="Generar vista previa", command=self._generate).pack(side="right", padx=(8, 0))
        self.apply_button = ttk.Button(actions, text="Generar y aplicar fondo", style="Accent.TButton", command=lambda: self._generate(apply=True))
        self.apply_button.pack(side="right")

    def _browse(self):
        path = filedialog.askdirectory(initialdir=self.folder_var.get() or str(Path.home()))
        if path:
            self.folder_var.set(path)

    def _values(self) -> dict:
        values = {"folder": self.folder_var.get().strip(), "width": int(self.width_var.get()), "height": int(self.height_var.get()), "count": int(self.count_var.get()), "interval": int(self.interval_var.get()), "auto": bool(self.auto_var.get())}
        if not Path(values["folder"]).is_dir():
            raise ValueError("Selecciona una carpeta de imágenes existente.")
        if not 320 <= values["width"] <= 20000 or not 240 <= values["height"] <= 20000:
            raise ValueError("La resolución debe estar entre 320×240 y 20000×20000.")
        if not 1 <= values["count"] <= 2000 or values["interval"] < 1:
            raise ValueError("Usa entre 1 y 2000 imágenes y un intervalo de al menos 1 minuto.")
        return values

    def _save(self, quiet=False):
        try:
            self.config = self._values()
            CONFIG_FILE.write_text(json.dumps(self.config, ensure_ascii=False, indent=2), encoding="utf-8")
            self.status.set("Configuración guardada")
            if not quiet:
                messagebox.showinfo("Configuración", "Los ajustes quedaron guardados para la próxima vez.")
            return True
        except (ValueError, OSError) as error:
            if not quiet:
                messagebox.showerror("Revisa la configuración", str(error))
            return False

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
            mosaic, used = make_mosaic(Path(self.config["folder"]), self.config["width"], self.config["height"], self.config["count"])
            self.output.parent.mkdir(parents=True, exist_ok=True)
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
        self.busy = False
        self.apply_button.state(["!disabled"])
        if event[0] == "error":
            self.status.set("No se pudo crear el collage")
            messagebox.showerror("Error al crear el collage", event[1])
        else:
            _, mosaic, used, applied = event
            mosaic.thumbnail((680, 310), Image.Resampling.LANCZOS)
            self.preview_image = ImageTk.PhotoImage(mosaic)
            self.preview.configure(image=self.preview_image, text="")
            self.status.set(f"Collage creado con {used} imágenes · {self.output}")
            if applied:
                self.status.set(f"Fondo aplicado con {used} imágenes")
        if self.auto_var.get():
            self._schedule()
        self.root.after(100, self._poll_events)

    def _toggle_auto(self):
        self._save(quiet=True)
        if self.timer:
            self.root.after_cancel(self.timer)
            self.timer = None
        if self.auto_var.get():
            self._generate(apply=True)

    def _schedule(self):
        if self.timer:
            self.root.after_cancel(self.timer)
        self.timer = self.root.after(self.config["interval"] * 60_000, lambda: self._generate(apply=True))

    def _close(self):
        if self.timer:
            self.root.after_cancel(self.timer)
        self.root.destroy()


if __name__ == "__main__":
    app_root = tk.Tk()
    MosaicApp(app_root)
    app_root.mainloop()
