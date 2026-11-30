@echo off
rem Removes "Deep-Live-Cam Camera" from Windows. Needs admin rights.
setlocal
cd /d "%~dp0"

net session >nul 2>nul
if errorlevel 1 (
    echo Asking for administrator rights...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -Verb RunAs"
    exit /b
)

"%SystemRoot%\System32\regsvr32.exe" /u /s "%~dp0virtualcam\x64\softcam.dll"
if exist "%SystemRoot%\SysWOW64\regsvr32.exe" (
    "%SystemRoot%\SysWOW64\regsvr32.exe" /u /s "%~dp0virtualcam\Win32\softcam.dll"
)
echo "Deep-Live-Cam Camera" was removed.
pause
endlocal
