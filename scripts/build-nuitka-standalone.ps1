param(
    [string]$OutputDirectory = ""
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

# Proven working 2026-09-16: MSVC is the pinned Nuitka compiler backend
# for this project. Nuitka's own auto-downloaded MinGW64
# (winlibs 15.2.0posix-13.0.0-msvcrt-r6) has a real packaging bug where
# propsys.h's own <structuredquerycondition.h> include fails to
# resolve even though the file exists in the correctly-searched
# directory - confirmed with a minimal raw-gcc repro, not an app or
# Nuitka bug. Install Visual Studio Build Tools with the C++ workload
# before running this script:
#   winget install --id Microsoft.VisualStudio.2022.BuildTools --silent `
#     --accept-package-agreements --accept-source-agreements --override `
#     "--quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended"

$script:ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$script:OutputRoot = if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    Join-Path $script:ProjectRoot "build\nuitka-standalone"
} else {
    [System.IO.Path]::GetFullPath($OutputDirectory)
}

# Mirrors build-windows-release.ps1's $RuntimeFiles list (the private
# ZIP payload's file inventory) - keep the two in sync by hand for now.
# main.exe resolves config/ and data/ relative to its own install
# directory (confirmed by running the compiled exe directly), not the
# current working directory, so this is exactly what a real installed
# copy needs sitting next to it.
$script:RuntimeDataFiles = @(
    "config/__init__.py",
    "config/cinema_scenes.json",
    "config/providers.json",
    "config/services.json",
    "config/settings.json",
    "config/settings.py",
    "config/version.py",
    "data/media_profile.json",
    "assets/orion.ico",
    "assets/orion-icon.png"
)

function Invoke-BuildPython {
    param([string[]]$Arguments)

    $venvPython = Join-Path $script:ProjectRoot ".venv\Scripts\python.exe"
    if (-not (Test-Path -LiteralPath $venvPython -PathType Leaf)) {
        throw "Expected a project virtual environment at $venvPython."
    }
    & $venvPython @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed: $($Arguments -join ' ')"
    }
    return $venvPython
}

function Install-Nuitka {
    $venvPython = Join-Path $script:ProjectRoot ".venv\Scripts\python.exe"
    & $venvPython -m pip show nuitka *>$null
    if ($LASTEXITCODE -ne 0) {
        Write-Host "Installing Nuitka into the project virtual environment..."
        Invoke-BuildPython @("-m", "pip", "install", "--disable-pip-version-check", "nuitka") | Out-Null
    }
}

function Invoke-NuitkaStandaloneCompile {
    param(
        [string]$EntryPoint,
        [string[]]$ExtraArguments = @()
    )

    $venvPython = Join-Path $script:ProjectRoot ".venv\Scripts\python.exe"
    $arguments = @(
        "-m", "nuitka",
        "--standalone",
        "--msvc=latest",
        "--assume-yes-for-downloads",
        "--output-dir=$script:OutputRoot"
    ) + $ExtraArguments + @($EntryPoint)

    Push-Location $script:ProjectRoot
    try {
        & $venvPython @arguments
        if ($LASTEXITCODE -ne 0) {
            throw "Nuitka compilation failed for $EntryPoint."
        }
    } finally {
        Pop-Location
    }
}

function Copy-RuntimeDataFiles {
    param([string]$DistDirectory)

    foreach ($relative in $script:RuntimeDataFiles) {
        $source = Join-Path $script:ProjectRoot $relative
        if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
            throw "A required runtime file is missing: $relative"
        }
        $destination = Join-Path $DistDirectory $relative
        New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force |
            Out-Null
        Copy-Item -LiteralPath $source -Destination $destination -Force
    }
}

$script:AppIcon = "--windows-icon-from-ico=assets/orion.ico"
# The background runtime, window shell and tray icon are all launched
# without a console attached (matching how pythonw.exe / a hidden
# PowerShell window run them today) - 'disable' is Nuitka's free
# no-console mode, distinct from the paid macOS bundle-only feature of
# the same name.
$script:NoConsole = "--windows-console-mode=disable"

Install-Nuitka

Write-Host "Compiling background.py (Flask server and runtime)..."
Invoke-NuitkaStandaloneCompile -EntryPoint "background.py" -ExtraArguments @(
    "--include-data-dir=app/api/templates=app/api/templates",
    $script:NoConsole,
    $script:AppIcon
)

$backgroundDist = Join-Path $script:OutputRoot "background.dist"
Copy-RuntimeDataFiles -DistDirectory $backgroundDist

Write-Host "Compiling scripts/desktop_window.py (pywebview shell)..."
Invoke-NuitkaStandaloneCompile -EntryPoint "scripts/desktop_window.py" -ExtraArguments @(
    $script:NoConsole,
    $script:AppIcon
)

Write-Host "Compiling scripts/tray_app.py (system tray controller)..."
Invoke-NuitkaStandaloneCompile -EntryPoint "scripts/tray_app.py" -ExtraArguments @(
    $script:NoConsole,
    $script:AppIcon
)

Write-Host ""
Write-Host "Standalone compile complete."
Write-Host "  Runtime: $backgroundDist\background.exe"
Write-Host "  Window shell: $script:OutputRoot\desktop_window.dist\desktop_window.exe"
Write-Host "  Tray: $script:OutputRoot\tray_app.dist\tray_app.exe"
Write-Host ""
Write-Host "Not done by this script: WiX installer packaging - see" `
    "packaging/wix and scripts/build-wix-installer.ps1."
