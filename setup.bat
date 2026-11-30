@echo off
rem One-time setup on Windows: Python 3.12, packages for your GPU (NVIDIA,
rem AMD/Intel via DirectML, or CPU), ffmpeg, face models, the virtual camera
rem and a desktop shortcut. Safe to run again. Options are passed through,
rem e.g.  setup.bat -Runtime cpu   or   setup.bat -SkipCamera
setlocal
cd /d "%~dp0"
powershell -NoProfile -ExecutionPolicy Bypass -File "%~dp0tools\setup.ps1" %*
set RESULT=%ERRORLEVEL%
if not "%RESULT%"=="0" (
    echo.
    echo [setup] Setup did not finish, see the messages above.
)
if /i not "%DLC_SETUP_NO_PAUSE%"=="1" pause
endlocal & exit /b %RESULT%
