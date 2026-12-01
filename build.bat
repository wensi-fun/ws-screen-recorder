@echo off
chcp 65001 >nul
setlocal
set PY=C:\Python310\python.exe
cd /d "%~dp0"

if not exist "bin\ffmpeg.exe" (
    echo [ERROR] bin\ffmpeg.exe not found
    exit /b 1
)

"%PY%" -m PyInstaller --noconfirm --clean --onefile --windowed ^
  --name "ws-screen-recorder" ^
  --icon "icon.ico" ^
  --add-binary "bin\ffmpeg.exe;." ^
  --hidden-import "pystray._win32" ^
  --hidden-import "keyboard" ^
  --collect-all "mss" ^
  app.py

echo.
if exist "dist\ws-screen-recorder.exe" (
    echo [OK] dist\ws-screen-recorder.exe
) else (
    echo [FAILED] build failed
)
endlocal
