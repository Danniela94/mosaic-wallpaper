# Mosaic Wallpaper

Aplicación de escritorio para Windows que crea mosaicos con imágenes de una carpeta y los aplica como fondo. Permite ajustar el número de filas, recomienda la cantidad de imágenes a partir de la resolución y proporción de la carpeta, y ofrece un tema de interfaz oscuro con acentos cian y violeta.

## Usar la versión empaquetada

Descarga `MosaicWallpaper.exe` desde el artefacto de la última ejecución correcta en la pestaña **Actions** de GitHub. Es una aplicación empaquetada y no requiere que Python esté instalado.

También puedes compilarla en Windows ejecutando `build_windows.bat`. El ejecutable queda en `dist\MosaicWallpaper.exe`.

## Ejecutar desde el código fuente

Requiere Python 3.10 o posterior.

```powershell
py -m pip install -r requirements.txt -r requirements-build.txt
py app.py
```

## Funciones

- Selección de carpeta, resolución, cantidad de imágenes e intervalo.
- Define el número de filas; el alto aproximado de cada una se muestra como `alto ÷ filas` (por defecto, `mosaic_height // 6`).
- Analiza hasta 500 imágenes de la carpeta y estima su proporción mediana para recomendar la cantidad.
- Distribuye celdas por toda la resolución, incluso cuando la cantidad no forma una cuadrícula exacta.
- Alterna entre **Difuminado**, que conserva la foto completa, y **Saturado**, un mosaico compacto con colores realzados inspirado en `back.py`.
- Al cerrar la ventana, la aplicación queda en la bandeja del sistema. Usa **Salir** en el menú de la bandeja para detenerla por completo.
- Opción **Iniciar Mosaic Wallpaper con Windows** para registrar el arranque automático de tu usuario.
- Configuración y fondo generado en `%APPDATA%\MosaicWallpaper`.

## Formatos

JPG, PNG, WEBP, BMP, GIF y TIFF.
