# Mosaic Wallpaper

Aplicación de escritorio para Windows que crea mosaicos con imágenes de una carpeta y los aplica como fondo. La interfaz recomienda la cantidad de imágenes según la resolución, permite mostrarlas completas o recortarlas para llenar cada celda y puede seguir funcionando desde la bandeja del sistema.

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
- Recomendación aproximada de una imagen por celda de 320×180 píxeles. Por ejemplo, 5760×1080 sugiere 108 imágenes.
- Distribución de celdas que cubre todo el lienzo, incluso si la cantidad no forma una cuadrícula exacta.
- Encuadre **Sin recortar** como opción predeterminada, o **Llenar (recortar)**.
- Al cerrar la ventana, la aplicación queda en la bandeja del sistema. Usa **Salir** en el menú de la bandeja para detenerla por completo.
- Opción **Iniciar Mosaic Wallpaper con Windows** para registrar el arranque automático de tu usuario.
- Configuración y fondo generado en `%APPDATA%\MosaicWallpaper`.

## Formatos

JPG, PNG, WEBP, BMP, GIF y TIFF.
