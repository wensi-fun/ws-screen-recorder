@echo off
chcp 65001 >nul
setlocal
set PY=C:\Python310\python.exe
cd /d "%~dp0"

if not exist "bin\ffmpeg.exe" (
    echo [ERROR] bin\ffmpeg.exe not found
    exit /b 1
)

echo Building fast-start (onedir) version ...
"%PY%" -m PyInstaller --noconfirm --clean --onedir --windowed ^
  --name "ws-screen-recorder" ^
  --icon "icon.ico" ^
  --add-binary "bin\ffmpeg.exe;." ^
  --hidden-import "pystray._win32" ^
  --hidden-import "keyboard" ^
  --collect-all "mss" ^
  --distpath "dist-fast" ^
  --workpath "build-fast" ^
  app.py
if errorlevel 1 goto :fail

echo.
echo [OK] dist-fast\ws-screen-recorder.exe
echo [OK] Startup is ~1.5s (vs ~17s for the old onefile build).
echo Keep the whole dist-fast folder together when copying.
exit /b 0

:fail
echo [FAILED] build failed
exit /b 1
