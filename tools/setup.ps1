# One-time setup for Deep-Live-Cam on Windows. Started by setup.bat (and by
# launch.bat when no venv exists yet). Safe to run again: it reuses what is
# already there and switches the ONNX runtime if the GPU changed.
#
#   -Runtime auto|nvidia|directml|cpu   force a runtime (default: detect)
#   -SkipCamera                         do not install the virtual camera
#   -SkipShortcut                       do not create the desktop shortcut

param(
    [ValidateSet("auto", "nvidia", "directml", "cpu")]
    [string]$Runtime = "auto",
    [switch]$SkipCamera,
    [switch]$SkipShortcut
)

# Not "Stop": in Windows PowerShell 5.1 that turns any stderr line from a
# native tool (pip warnings, py probing) into a fatal error. Failures are
# checked explicitly through exit codes instead.
$ErrorActionPreference = "Continue"
$RepoRoot = Split-Path -Parent $PSScriptRoot
Set-Location $RepoRoot

# Must match the bundled wheels\insightface-*-cp312-* and requirements.txt.
$PythonVersion = "3.12"
$OrtVersion = "1.26.0"
$OrtDirectMlVersion = "1.24.4"
$CudnnVersion = "9.10.2.21"   # newer cuDNN breaks CUDA on RTX 50-series (see README)

function Write-Step([string]$Message) { Write-Host "`n[setup] $Message" -ForegroundColor Cyan }

function Update-SessionPath {
    $env:Path = [Environment]::GetEnvironmentVariable("Path", "Machine") + ";" +
                [Environment]::GetEnvironmentVariable("Path", "User")
}

# winget exit codes that mean "already there": UPDATE_NOT_APPLICABLE and
# PACKAGE_ALREADY_INSTALLED.
$WingetAlreadyInstalled = @(-1978335189, -1978335135)

function Invoke-Winget([string]$What, [string]$PackageId, [string[]]$ExtraArgs = @()) {
    winget install --id $PackageId -e --silent --accept-package-agreements --accept-source-agreements $ExtraArgs
    if ($LASTEXITCODE -ne 0 -and $WingetAlreadyInstalled -notcontains $LASTEXITCODE) {
        throw "$What failed (winget exit code $LASTEXITCODE)"
    }
}

function Invoke-Checked([string]$What, [scriptblock]$Command) {
    & $Command
    if ($LASTEXITCODE -ne 0) { throw "$What failed (exit code $LASTEXITCODE)" }
}

function Find-Python {
    $candidates = @()
    if (Get-Command py -ErrorAction SilentlyContinue) {
        $found = & py "-$PythonVersion" -c "import sys; print(sys.executable)" 2>$null
        if ($LASTEXITCODE -eq 0 -and $found) { $candidates += $found.Trim() }
    }
    $candidates += Join-Path $env:LOCALAPPDATA "Programs\Python\Python312\python.exe"
    $candidates += Join-Path $env:ProgramFiles "Python312\python.exe"
    foreach ($candidate in $candidates) {
        if ($candidate -and (Test-Path $candidate)) {
            $version = & $candidate -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
            if ($version -eq $PythonVersion) { return $candidate }
        }
    }
    return $null
}

function Get-Runtime {
    if ($Runtime -ne "auto") { return $Runtime }
    $smi = Get-Command nvidia-smi -ErrorAction SilentlyContinue
    if ($smi) {
        cmd /c "`"$($smi.Source)`" -L >nul 2>nul"
        if ($LASTEXITCODE -eq 0) { return "nvidia" }
    }
    $gpus = Get-CimInstance Win32_VideoController | Where-Object {
        $_.AdapterCompatibility -match "Advanced Micro Devices|AMD|ATI|Intel" -and $_.Name -notmatch "Basic Display|Remote"
    }
    if ($gpus) { return "directml" }
    return "cpu"
}

if ([Environment]::OSVersion.Platform -ne "Win32NT") { throw "setup.ps1 is for Windows. See the README for macOS and Linux." }
# This window may predate tools installed since (Python, ffmpeg).
Update-SessionPath

# --- Python ---
Write-Step "Looking for Python $PythonVersion"
$Python = Find-Python
if (-not $Python) {
    if (-not (Get-Command winget -ErrorAction SilentlyContinue)) {
        throw "Python $PythonVersion is not installed and winget is unavailable. Install Python $PythonVersion from python.org and run setup again."
    }
    Write-Step "Installing Python $PythonVersion with winget"
    Invoke-Winget "Python install" "Python.Python.$PythonVersion" @("--scope", "user")
    Update-SessionPath
    $Python = Find-Python
    if (-not $Python) { throw "Python $PythonVersion was installed but could not be found. Open a new window and run setup again." }
}
Write-Host "Using $Python"

# --- virtual environment ---
$VenvPython = Join-Path $RepoRoot "venv\Scripts\python.exe"
if (Test-Path $VenvPython) {
    $venvVersion = & $VenvPython -c "import sys; print('%d.%d' % sys.version_info[:2])" 2>$null
    if ($venvVersion -ne $PythonVersion) {
        throw "venv uses Python $venvVersion, but this setup needs $PythonVersion. Delete the venv folder and run setup again."
    }
} else {
    Write-Step "Creating the virtual environment"
    Invoke-Checked "venv creation" { & $Python -m venv venv }
}
Invoke-Checked "pip upgrade" { & $VenvPython -m pip install --quiet --upgrade pip }

# --- packages ---
$Selected = Get-Runtime
Write-Step "Installing packages for the '$Selected' runtime (this can take a while)"
# requirements.txt targets NVIDIA; the runtime-specific lines are installed below.
$BaseRequirements = Join-Path $env:TEMP "dlc-requirements-base.txt"
Get-Content requirements.txt | Where-Object { $_ -notmatch '^\s*(onnxruntime|nvidia-cudnn|insightface)' } |
    Set-Content -Encoding utf8 $BaseRequirements
Invoke-Checked "requirements install" { & $VenvPython -m pip install --quiet -r $BaseRequirements }

# Only one ONNX runtime package may be installed: they share the module name.
# @(...) keeps a one-package result a list (PowerShell unwraps it to a string).
$runtimePackages = @(switch ($Selected) {
    "nvidia"   { "onnxruntime-gpu[cuda,cudnn]==$OrtVersion"; "nvidia-cudnn-cu12==$CudnnVersion" }
    "directml" { "onnxruntime-directml==$OrtDirectMlVersion" }
    "cpu"      { "onnxruntime==$OrtVersion" }
})
# Lists are passed as plain array arguments, never splatted: splatting a
# one-item list hands pip the package name one character at a time.
$keep = $runtimePackages[0] -replace '[\[=].*$', ''
$installed = @(& $VenvPython -m pip list --format=freeze 2>$null | ForEach-Object { ($_ -split '==')[0].ToLower() })
$toRemove = @(@("onnxruntime", "onnxruntime-gpu", "onnxruntime-directml") |
    Where-Object { $_ -ne $keep -and $installed -contains $_ })
if ($toRemove.Count -gt 0) { Invoke-Checked "old runtime removal" { & $VenvPython -m pip uninstall --quiet -y $toRemove } }
Invoke-Checked "runtime install" { & $VenvPython -m pip install --quiet $runtimePackages }

# insightface has no Windows wheel on PyPI; use the bundled build (no compiler needed).
$wheel = Get-ChildItem (Join-Path $RepoRoot "wheels") -Filter "insightface-*-cp312-*win_amd64.whl" -ErrorAction SilentlyContinue | Select-Object -First 1
if ($wheel) {
    Invoke-Checked "insightface install" { & $VenvPython -m pip install --quiet $wheel.FullName }
} else {
    Write-Host "No bundled insightface wheel found; building it needs Visual Studio C++ Build Tools."
    Invoke-Checked "insightface install" { & $VenvPython -m pip install --quiet "insightface==0.7.3" }
}

# --- ffmpeg ---
if (-not (Get-Command ffmpeg -ErrorAction SilentlyContinue)) {
    Write-Step "Installing ffmpeg with winget"
    if (Get-Command winget -ErrorAction SilentlyContinue) {
        Invoke-Winget "ffmpeg install" "Gyan.FFmpeg"
        Update-SessionPath
    } else {
        Write-Host "winget is unavailable: install ffmpeg yourself and add it to PATH." -ForegroundColor Yellow
    }
}

# --- models ---
Write-Step "Downloading face models (about 600 MB, only the first time)"
$env:NO_ALBUMENTATIONS_UPDATE = "1"
Invoke-Checked "model download" { & $VenvPython tools\prefetch_models.py }

# --- check the runtime actually works ---
Write-Step "Checking that the '$Selected' runtime works"
& $VenvPython -c "import sys; sys.path.insert(0, '.'); from modules.provider_check import report; sys.exit(report())"

# --- virtual camera ---
if (-not $SkipCamera) {
    Write-Step "Installing the virtual camera (Windows will ask for administrator rights)"
    $camera = Start-Process cmd.exe -ArgumentList "/c `"`"$RepoRoot\install-virtual-camera.bat`" /quiet`"" -Verb RunAs -Wait -PassThru -WindowStyle Hidden
    if ($camera.ExitCode -ne 0) {
        Write-Host "The virtual camera was not installed. Run install-virtual-camera.bat later to add it." -ForegroundColor Yellow
    }
}

# --- desktop shortcut ---
if (-not $SkipShortcut) {
    $desktop = [Environment]::GetFolderPath("Desktop")
    $shell = New-Object -ComObject WScript.Shell
    $link = $shell.CreateShortcut((Join-Path $desktop "Deep-Live-Cam.lnk"))
    $link.TargetPath = Join-Path $RepoRoot "launch.bat"
    $link.WorkingDirectory = $RepoRoot
    $link.IconLocation = "$env:SystemRoot\System32\shell32.dll,204"
    $link.Save()
    Write-Host "Created a Deep-Live-Cam shortcut on the desktop."
}

Write-Step "Done. Start the app with launch.bat or the desktop shortcut."
