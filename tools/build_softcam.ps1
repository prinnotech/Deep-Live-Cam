# Builds the bundled virtual camera DLLs (virtualcam\x64 and virtualcam\Win32)
# from softcam v1.8.1 (https://github.com/tshino/softcam, MIT License).
#
# The upstream source is patched so this camera has its own name, COM class id
# and shared-memory names; otherwise it would clash with any other app that
# also bundles softcam ("DirectShow Softcam").
#
# Requires git and Visual Studio 2022 (or Build Tools) with the C++ workload.
# Usage:  powershell -ExecutionPolicy Bypass -File tools\build_softcam.ps1

$ErrorActionPreference = "Stop"

$SoftcamTag = "v1.8.1"
$CameraName = "Deep-Live-Cam Camera"
# {a446a06c-3982-4e79-a6a7-c86c5a4df556}
$ClassIdDefine = "0xa446a06c, 0x3982, 0x4e79, 0xa6, 0xa7, 0xc8, 0x6c, 0x5a, 0x4d, 0xf5, 0x56"

$RepoRoot = Split-Path -Parent $PSScriptRoot
$OutDir = Join-Path $RepoRoot "virtualcam"
$WorkDir = Join-Path $env:TEMP "dlc-softcam-build"

$vswhere = "${env:ProgramFiles(x86)}\Microsoft Visual Studio\Installer\vswhere.exe"
$MSBuild = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -find "MSBuild\**\Bin\MSBuild.exe" | Select-Object -First 1
if (-not $MSBuild) { throw "MSBuild with the C++ tools was not found. Install Visual Studio 2022 Build Tools (C++ workload)." }

if (Test-Path $WorkDir) { Remove-Item -Recurse -Force $WorkDir }
git -c advice.detachedHead=false clone --quiet --depth 1 --branch $SoftcamTag https://github.com/tshino/softcam.git $WorkDir
if ($LASTEXITCODE -ne 0) { throw "git clone failed" }

function Edit-Source([string]$RelativePath, [string]$Pattern, [string]$Replacement) {
    $path = Join-Path $WorkDir $RelativePath
    $text = [IO.File]::ReadAllText($path)
    $patched = [regex]::Replace($text, $Pattern, $Replacement)
    if ($patched -eq $text) { throw "Patch did not apply to $RelativePath ($Pattern)" }
    [IO.File]::WriteAllText($path, $patched)
}

Edit-Source "src\softcam\softcam.cpp" "0xaef3b972, 0x5fa5, 0x4647, 0x95, 0x71, 0x35, 0x8e, 0xb4, 0x72, 0xbc, 0x9e" $ClassIdDefine
Edit-Source "src\softcam\softcam.cpp" 'L"DirectShow Softcam"' "L`"$CameraName`""
Edit-Source "src\softcamcore\FrameBuffer.cpp" '"DirectShow Softcam/' '"Deep-Live-Cam Camera/'

foreach ($Platform in "x64", "Win32") {
    & $MSBuild (Join-Path $WorkDir "softcam.sln") /t:softcam /p:Configuration=Release /p:Platform=$Platform /m /nologo /verbosity:minimal
    if ($LASTEXITCODE -ne 0) { throw "softcam build failed for $Platform" }
    $Target = Join-Path $OutDir $Platform
    New-Item -ItemType Directory -Force $Target | Out-Null
    Copy-Item (Join-Path $WorkDir "dist\bin\$Platform\softcam.dll") $Target -Force
}
Copy-Item (Join-Path $WorkDir "LICENSE") (Join-Path $OutDir "LICENSE-softcam.txt") -Force

Write-Host "Built '$CameraName' DLLs into $OutDir"
