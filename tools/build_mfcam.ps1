# Builds the Windows 11 "Deep-Live-Cam Camera" into virtualcam\mfcam\bin\x64:
#   DlcCameraSource.dll   media source, adapted from VCamSample (MIT,
#                         https://github.com/smourier/VCamSample); source in
#                         virtualcam\mfcam\source
#   dlc_camera_setup.exe  creates/removes the camera (virtualcam\mfcam\setup)
#
# Requires Visual Studio 2022 (or Build Tools) with the C++ workload.
# Usage:  powershell -ExecutionPolicy Bypass -File tools\build_mfcam.ps1

$ErrorActionPreference = "Stop"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$CamRoot = Join-Path $RepoRoot "virtualcam\mfcam"
$Project = Join-Path $CamRoot "source\VCamSampleSource.vcxproj"
$OutDir = Join-Path $CamRoot "bin\x64"
# MSBuild wants SolutionDir with a trailing backslash; packages\ restores there.
$SolutionDir = $CamRoot + "\"

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$VsPath = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
if (-not $VsPath) { throw "Visual Studio C++ tools not found. Install Visual Studio 2022 Build Tools (C++ workload)." }
$MSBuild = Join-Path $VsPath "MSBuild\Current\Bin\MSBuild.exe"

& $MSBuild $Project /t:restore /p:RestorePackagesConfig=true /p:SolutionDir=$SolutionDir /nologo /verbosity:minimal
if ($LASTEXITCODE -ne 0) { throw "NuGet restore failed" }

& $MSBuild $Project /p:Configuration=Release /p:Platform=x64 /p:PlatformToolset=v143 /p:SolutionDir=$SolutionDir /p:TargetName=DlcCameraSource /m /nologo /verbosity:minimal
if ($LASTEXITCODE -ne 0) { throw "DlcCameraSource build failed" }

$SetupDir = Join-Path $CamRoot "setup"
$DevCmd = Join-Path $VsPath "Common7\Tools\VsDevCmd.bat"
cmd /c "`"$DevCmd`" -arch=x64 -no_logo >nul && cd /d `"$SetupDir`" && cl /nologo /O2 /EHsc /W4 /DUNICODE /D_UNICODE dlc_camera_setup.cpp /link /SUBSYSTEM:CONSOLE"
if ($LASTEXITCODE -ne 0) { throw "dlc_camera_setup build failed" }
Remove-Item (Join-Path $SetupDir "*.obj") -ErrorAction SilentlyContinue

New-Item -ItemType Directory -Force $OutDir | Out-Null
Copy-Item (Join-Path $CamRoot "x64\Release\DlcCameraSource.dll") $OutDir -Force
Move-Item (Join-Path $SetupDir "dlc_camera_setup.exe") $OutDir -Force
Write-Host "Built Windows 11 camera into $OutDir"
