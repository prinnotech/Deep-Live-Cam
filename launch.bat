@echo off
rem Starts Deep-Live-Cam with the virtual camera on. On first use it runs
rem setup.bat (Python, packages for this PC's GPU, ffmpeg, models, camera).
rem At startup the app checks the GPU backend really works, falls back
rem (CUDA > DirectML > CPU) if not, and tunes its defaults on first launch.
rem Extra arguments are passed through, e.g.  launch.bat --execution-provider cpu
setlocal
cd /d "%~dp0"
rem albumentations (pulled in by insightface) otherwise checks PyPI for updates on every start.
set NO_ALBUMENTATIONS_UPDATE=1

if not exist "venv\Scripts\python.exe" (
    echo [launch] First run: setting up Deep-Live-Cam for this PC...
    set DLC_SETUP_NO_PAUSE=1
    call "%~dp0setup.bat"
    if errorlevel 1 (
        pause
        exit /b 1
    )
)

rem Pick up tools setup just installed (ffmpeg) without opening a new window.
for /f "usebackq delims=" %%p in (`powershell -NoProfile -Command "[Environment]::GetEnvironmentVariable('Path','Machine') + ';' + [Environment]::GetEnvironmentVariable('Path','User')"`) do set "PATH=%%p"

where ffmpeg >nul 2>nul
if errorlevel 1 (
    echo [launch] ffmpeg was not found. Run setup.bat, or install it with:  winget install Gyan.FFmpeg
    pause
    exit /b 1
)

reg query "HKCR\CLSID\{83c14f95-20b4-4fe9-8929-3b0a7632b294}\InprocServer32" >nul 2>nul || reg query "HKCR\CLSID\{a446a06c-3982-4e79-a6a7-c86c5a4df556}\InprocServer32" >nul 2>nul
if errorlevel 1 (
    echo [launch] "Deep-Live-Cam Camera" is not installed yet. To use it in WhatsApp,
    echo [launch] Discord, Zoom or OBS, run install-virtual-camera.bat once.
)

"venv\Scripts\python.exe" run.py --virtual-camera %*
if errorlevel 1 (
    echo.
    echo [launch] Deep-Live-Cam exited with an error, see the messages above.
    pause
)
endlocal
