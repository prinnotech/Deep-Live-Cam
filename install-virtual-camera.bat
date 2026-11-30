@echo off
rem Installs "Deep-Live-Cam Camera" so WhatsApp, Discord, Zoom, OBS, browsers
rem and the Windows Camera app can select it as a webcam. Run once; run it
rem again after moving this folder or updating the app. Needs admin rights.
rem   Windows 11:  Media Foundation virtual camera (virtualcam\mfcam), seen by all apps
rem   All:         DirectShow camera (virtualcam\x64, virtualcam\Win32), for older apps
rem Pass /quiet to skip the final pause.
setlocal
cd /d "%~dp0"

net session >nul 2>nul
if errorlevel 1 (
    echo Asking for administrator rights...
    powershell -NoProfile -Command "Start-Process -FilePath '%~f0' -ArgumentList '%*' -Verb RunAs"
    exit /b
)

set FAILED=0

rem --- DirectShow camera (softcam) ---
"%SystemRoot%\System32\regsvr32.exe" /s "%~dp0virtualcam\x64\softcam.dll"
if errorlevel 1 set FAILED=1
if exist "%SystemRoot%\SysWOW64\regsvr32.exe" (
    "%SystemRoot%\SysWOW64\regsvr32.exe" /s "%~dp0virtualcam\Win32\softcam.dll"
    if errorlevel 1 set FAILED=1
)

rem --- Windows 11 camera ---
powershell -NoProfile -Command "exit [int]([Environment]::OSVersion.Version.Build -lt 22000)"
if errorlevel 1 (
    echo Windows 10 detected: skipping the Windows 11 camera.
    goto done
)

rem The camera service runs as LOCAL SERVICE and cannot read files under the
rem user profile, so the camera DLL lives in ProgramData. The app writes its
rem frames to the same folder.
set CAMDIR=%ProgramData%\DeepLiveCam
set SETUP=%~dp0virtualcam\mfcam\bin\x64\dlc_camera_setup.exe
if not exist "%CAMDIR%" mkdir "%CAMDIR%"
icacls "%CAMDIR%" /grant *S-1-5-32-545:(OI)(CI)M *S-1-5-19:(OI)(CI)RX /T /C /Q >nul

rem Release the old DLL if the camera service has it loaded.
"%SETUP%" remove >nul 2>nul
net stop FrameServer /y >nul 2>nul
copy /y "%~dp0virtualcam\mfcam\bin\x64\DlcCameraSource.dll" "%CAMDIR%\DlcCameraSource.dll" >nul
if errorlevel 1 (
    echo Could not copy the camera DLL. Close apps that use a camera and try again.
    set FAILED=1
    goto done
)
"%SystemRoot%\System32\regsvr32.exe" /s "%CAMDIR%\DlcCameraSource.dll"
if errorlevel 1 set FAILED=1
"%SETUP%" install
if errorlevel 1 set FAILED=1

:done
if "%FAILED%"=="1" (
    echo Installation failed, see the messages above.
) else (
    echo "Deep-Live-Cam Camera" is installed. Restart apps that were already open.
)
if /i not "%~1"=="/quiet" pause
endlocal & exit /b %FAILED%
