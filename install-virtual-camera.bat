@echo off
rem Registers "Deep-Live-Cam Camera" (virtualcam\*\softcam.dll) with Windows so
rem WhatsApp, Discord, Zoom, OBS and browsers can select it as a webcam.
rem Run once. Run it again if you move this folder. Needs admin rights.
setlocal
cd /d "%~dp0"

net session >nul 2>nul
if errorlevel 1 (
    echo Asking for administrator rights...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

set FAILED=0
"%SystemRoot%\System32\regsvr32.exe" /s "%~dp0virtualcam\x64\softcam.dll"
if errorlevel 1 set FAILED=1
if exist "%SystemRoot%\SysWOW64\regsvr32.exe" (
    "%SystemRoot%\SysWOW64\regsvr32.exe" /s "%~dp0virtualcam\Win32\softcam.dll"
    if errorlevel 1 set FAILED=1
)

if "%FAILED%"=="1" (
    echo Registration failed. Make sure the virtualcam folder is complete.
) else (
    echo "Deep-Live-Cam Camera" is installed. Restart apps that were already open.
)
pause
endlocal
