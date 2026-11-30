@echo off
rem Removes "Deep-Live-Cam Camera" (both the Windows 11 and the DirectShow
rem camera) from Windows. Needs admin rights. Pass /quiet to skip the pause.
setlocal
cd /d "%~dp0"

net session >nul 2>nul
if errorlevel 1 (
    echo Asking for administrator rights...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
    exit /b
)

set CAMDIR=%ProgramData%\DeepLiveCam
if exist "%~dp0virtualcam\mfcam\bin\x64\dlc_camera_setup.exe" (
    "%~dp0virtualcam\mfcam\bin\x64\dlc_camera_setup.exe" remove
)
if exist "%CAMDIR%\DlcCameraSource.dll" (
    "%SystemRoot%\System32\regsvr32.exe" /u /s "%CAMDIR%\DlcCameraSource.dll"
    net stop FrameServer /y >nul 2>nul
    del /q "%CAMDIR%\DlcCameraSource.dll" >nul 2>nul
)
del /q "%CAMDIR%\camera-frame.bin" >nul 2>nul

"%SystemRoot%\System32\regsvr32.exe" /u /s "%~dp0virtualcam\x64\softcam.dll"
if exist "%SystemRoot%\SysWOW64\regsvr32.exe" (
    "%SystemRoot%\SysWOW64\regsvr32.exe" /u /s "%~dp0virtualcam\Win32\softcam.dll"
)
echo "Deep-Live-Cam Camera" was removed.
if /i not "%~1"=="/quiet" pause
endlocal
