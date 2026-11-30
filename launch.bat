@echo off
rem Starts Deep-Live-Cam from this folder's venv with the best GPU backend
rem (run.py picks CUDA > DirectML > OpenVINO > CPU) and virtual camera output on.
rem Extra arguments are passed through, e.g.  launch.bat --execution-provider cpu
setlocal
cd /d "%~dp0"
rem albumentations (pulled in by insightface) otherwise checks PyPI for updates on every start.
set NO_ALBUMENTATIONS_UPDATE=1

if not exist "venv\Scripts\python.exe" (
    echo [start] No venv found in %~dp0venv
    echo [start] Set it up first:
    echo     python -m venv venv
    echo     venv\Scripts\python -m pip install -r requirements.txt
    pause
    exit /b 1
)

where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo [start] ffmpeg was not found on PATH. Install it with:  winget install Gyan.FFmpeg
    pause
    exit /b 1
)

"venv\Scripts\python.exe" run.py --virtual-camera %*
if errorlevel 1 (
    echo.
    echo [start] Deep-Live-Cam exited with an error, see the messages above.
    pause
)
endlocal
