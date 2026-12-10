# Mosaic Wallpaper

Aplicación de escritorio para Windows que crea un collage con imágenes de una carpeta y lo puede aplicar como fondo. Incluye una interfaz para ajustar la carpeta, la resolución, el número de imágenes y el intervalo de cambio automático.

## Requisitos

- Windows 10 o 11
- Python 3.10 o posterior
- Pillow

## Instalación y uso

```powershell
py -m pip install -r requirements.txt
py app.py
```

Selecciona la carpeta, ajusta los valores y usa **Generar vista previa** o **Generar y aplicar fondo**. La configuración se guarda en `config.json` junto a la aplicación. El mosaico se guarda en `Pictures/mosaic-wallpaper.jpg`.

Para generar el mosaico periódicamente, marca **Cambiar el fondo automáticamente**. La app debe permanecer abierta para mantener ese temporizador.

## Notas

- Se admiten imágenes JPG, PNG, WEBP, BMP, GIF y TIFF.
- Si hay menos imágenes que la cantidad solicitada, se usan todas las disponibles.
- `back.py` conserva el script original que dio origen al proyecto.
