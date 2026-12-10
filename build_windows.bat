@echo off
setlocal
py -m pip install --upgrade -r requirements-build.txt
if errorlevel 1 exit /b %errorlevel%
py -m PyInstaller --noconfirm --clean --windowed --onefile --name MosaicWallpaper --collect-all pystray --collect-all PIL app.py
if errorlevel 1 exit /b %errorlevel%
echo.
echo Build complete: dist\MosaicWallpaper.exe
endlocal
