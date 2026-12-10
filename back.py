import os
import glob
import random
import time
from PIL import Image, ImageTk
from PIL.Image import DecompressionBombError
import tkinter as tk
import ctypes

# Ruta de la carpeta que contiene las imágenes originales
folder_path = r"D:\compartida\fondos"

# Ruta de la carpeta para almacenar las imágenes redimensionadas (cache)
cache_folder_path = r"D:\seudocache"

# Obtener la lista de todas las imágenes en la carpeta
image_files = glob.glob(os.path.join(folder_path, "*.jpg")) + glob.glob(os.path.join(folder_path, "*.png"))

# Tamaño máximo permitido para las imágenes redimensionadas
max_image_size = (10096, 10096)

# Tamaño del mosaico
mosaic_width = 5860
mosaic_height = 2160

# Número de imágenes a tomar en cada ejecución
num_images_per_iteration = 150

def get_resized_image(image_path, target_size):
    # Obtener el nombre del archivo sin la extensión
    filename = os.path.splitext(os.path.basename(image_path))[0]

    # Comprobar si la imagen redimensionada ya existe en la carpeta cache
    cached_image_path = os.path.join(cache_folder_path, f"{filename}_resized.jpg")
    if os.path.exists(cached_image_path):
        # Cargar la imagen redimensionada desde el cache
        try:
            image = Image.open(cached_image_path)
            return image
        except:
            print(f"Error al cargar la imagen redimensionada desde el cache: {cached_image_path}")
            return None

    try:
        # Cargar la imagen original
        image = Image.open(image_path)
        
        # Convertir la imagen al modo RGB si está en modo RGBA
        if image.mode == 'RGBA':
            image = image.convert('RGB')

        # Redimensionar la imagen con resampling LANCZOS
        image.thumbnail(target_size, Image.LANCZOS)

        # Verificar si la imagen redimensionada excede el tamaño máximo permitido
        if image.size[0] > max_image_size[0] or image.size[1] > max_image_size[1]:
            print(f"La imagen {image_path} excede el límite de tamaño y será omitida.")
            return None

        # Guardar la imagen redimensionada en el cache
        image.save(cached_image_path, "JPEG")

        return image

    except Image.DecompressionBombError:
        print(f"La imagen {image_path} excede el límite de tamaño y será omitida.")
        return None

def create_mosaic(window):
    images_sample = random.sample(image_files, num_images_per_iteration)

    mosaic = Image.new("RGB", (mosaic_width, mosaic_height))

    x = 0
    y = 0
    for image_path in images_sample:
        image = get_resized_image(image_path, (mosaic_width // 2, mosaic_height // 6))

        if image is None:
            continue

        mosaic.paste(image, (x, y))

        x += image.width
        if x >= mosaic_width:
            x = 0
            y += image.height

    temp_file = os.path.join(folder_path, "temp_mosaic.jpg")
    mosaic.save(temp_file)

    SPI_SETDESKWALLPAPER = 20
    ctypes.windll.user32.SystemParametersInfoW(SPI_SETDESKWALLPAPER, 0, temp_file, 3)

    os.remove(temp_file)

    window.after(150000, create_mosaic, window)

# Crear la ventana de tkinter
window = tk.Tk()
window.geometry(f"{mosaic_width}x{mosaic_height}")

# Ocultar la ventana
window.withdraw()

# Ejecutar la función para crear el mosaico
create_mosaic(window)

# Ejecutar el bucle principal de tkinter
window.mainloop()
