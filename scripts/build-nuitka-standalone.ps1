param(
    [string]$OutputDirectory = "",
    [string]$BuildPython = ""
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
$script:BuildPython = if ([string]::IsNullOrWhiteSpace($BuildPython)) {
    Join-Path $script:ProjectRoot "build\nuitka-build\venv\Scripts\python.exe"
} else {
    [System.IO.Path]::GetFullPath($BuildPython)
}

# JSON/assets/licence only - never first-party .py. Nuitka compiles
# Python; the packaged MSI must not ship readable StreamGaffer source.
# main.exe resolves config/ and data/ relative to its own install
# directory (confirmed by running the compiled exe directly), not the
# current working directory, so this is exactly what a real installed
# copy needs sitting next to it.
$script:RuntimeDataFiles = @(
    "config/providers.json",
    "config/services.json",
    "config/settings.json",
    "data/media_profile.json",
    "assets/orion.ico",
    "assets/orion-icon.png",
    "LICENSE",
    "THIRD-PARTY-NOTICES.txt"
)

$script:FirstPartyPythonPrefixes = @(
    "app\",
    "app/",
    "config\",
    "config/",
    "scripts\",
    "scripts/",
    "tests\",
    "tests/",
    "ui\",
    "ui/"
)

function Invoke-BuildPython {
    param([string[]]$Arguments)

    if (-not (Test-Path -LiteralPath $script:BuildPython -PathType Leaf)) {
        throw "Expected the pinned build environment at $script:BuildPython."
    }
    & $script:BuildPython @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed: $($Arguments -join ' ')"
    }
    return $script:BuildPython
}

function Initialize-MsvcEnvironment {
    if (Get-Command cl.exe -ErrorAction SilentlyContinue) {
        Write-Host "MSVC cl.exe already on PATH."
        return
    }

    $vswhere = "C:\Program Files (x86)\Microsoft Visual Studio\Installer\vswhere.exe"
    if (-not (Test-Path -LiteralPath $vswhere -PathType Leaf)) {
        throw "Visual Studio Build Tools with the C++ workload are required. Nuitka MinGW is known-bad for this project."
    }

    $vsPath = & $vswhere -latest -products * -requires Microsoft.VisualStudio.Component.VC.Tools.x86.x64 -property installationPath
    if ([string]::IsNullOrWhiteSpace("$vsPath")) {
        throw "Visual Studio Build Tools with the C++ workload are required. Nuitka MinGW is known-bad for this project."
    }

    $vcvars = Join-Path $vsPath.Trim() "VC\Auxiliary\Build\vcvars64.bat"
    if (-not (Test-Path -LiteralPath $vcvars -PathType Leaf)) {
        throw "Could not find MSVC vcvars64.bat at $vcvars."
    }

    Write-Host "Loading MSVC environment from $vcvars"
    cmd.exe /c "`"$vcvars`" >nul && set" | ForEach-Object {
        if ($_ -match "^(.*?)=(.*)$") {
            [System.Environment]::SetEnvironmentVariable($matches[1], $matches[2])
        }
    }

    if (-not (Get-Command cl.exe -ErrorAction SilentlyContinue)) {
        throw "MSVC cl.exe is still not on PATH after loading vcvars64.bat."
    }
}

function Invoke-NuitkaStandaloneCompile {
    param(
        [string]$EntryPoint,
        [string[]]$ExtraArguments = @(),
        [string]$FileDescription = ""
    )

    # The description is what Windows shows as the program name (taskbar,
    # Task Manager, and the "Do you want to allow..." box for the helper).
    $versionInfo = @($script:VersionInfo | ForEach-Object {
        if ($FileDescription -and $_ -like "--file-description=*") {
            "--file-description=$FileDescription"
        } else {
            $_
        }
    })

    $arguments = @(
        "-m", "nuitka",
        "--standalone",
        "--msvc=latest",
        "--file-reference-choice=runtime",
        "--assume-yes-for-downloads",
        "--output-dir=$script:OutputRoot"
    ) + $versionInfo + $ExtraArguments + @($EntryPoint)

    Push-Location $script:ProjectRoot
    try {
        & $script:BuildPython @arguments
        if ($LASTEXITCODE -ne 0) {
            throw "Nuitka compilation failed for $EntryPoint."
        }
    } finally {
        Pop-Location
    }
}

function Copy-RuntimeDataFiles {
    param(
        [string]$DistDirectory,
        [string[]]$RelativePaths = $script:RuntimeDataFiles
    )

    foreach ($relative in $RelativePaths) {
        $source = Join-Path $script:ProjectRoot $relative
        if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
            throw "A required runtime file is missing: $relative"
        }
        $destinationName = if ($relative -eq "LICENSE") { "LICENSE.txt" } else { $relative }
        $destination = Join-Path $DistDirectory $destinationName
        New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force |
            Out-Null
        Copy-Item -LiteralPath $source -Destination $destination -Force
    }
}

function Assert-FirstPartyLicensePolicy {
    param([string]$Path)

    $text = Get-Content -LiteralPath $Path -Raw
    if ($text -notmatch "GNU GENERAL PUBLIC LICENSE" -or
        $text -notmatch "Version 3" -or
        $text -match "MIT License" -or
        $text -match "Permission is hereby granted, free of charge") {
        throw "StreamGaffer's first-party licence is not GPL-3.0: $Path"
    }
}

function Add-ThirdPartyLicenseMaterial {
    param([string]$DistDirectory)

    $sitePackages = (& $script:BuildPython -c "import sysconfig; print(sysconfig.get_paths()['purelib'])").Trim()
    $pythonBase = (& $script:BuildPython -c "import sys; print(sys.base_prefix)").Trim()
    $pythonVersion = (& $script:BuildPython -c "import platform; print(platform.python_version())").Trim()
    if ($LASTEXITCODE -ne 0 -or [string]::IsNullOrWhiteSpace($pythonBase)) {
        throw "Could not identify the CPython runtime used by Nuitka."
    }
    $pythonLicense = @(
        (Join-Path $pythonBase "LICENSE.txt"),
        (Join-Path $pythonBase "LICENSE")
    ) | Where-Object { Test-Path -LiteralPath $_ -PathType Leaf } |
        Select-Object -First 1
    if ([string]::IsNullOrWhiteSpace("$pythonLicense")) {
        throw "Could not find the CPython licence under $pythonBase."
    }

    & $script:BuildPython (Join-Path $script:ProjectRoot "scripts\collect_third_party_licenses.py") `
        --site-packages $sitePackages `
        --requirements (Join-Path $script:ProjectRoot "requirements.txt") `
        --notice-template (Join-Path $script:ProjectRoot "THIRD-PARTY-NOTICES.txt") `
        --python-license $pythonLicense `
        --python-version $pythonVersion `
        --fallback-root (Join-Path $script:ProjectRoot "packaging\third-party") `
        --output-root $DistDirectory
    if ($LASTEXITCODE -ne 0) {
        throw "Third-party licence collection failed."
    }
}

function Get-FirstPartyPythonFiles {
    param([string]$Root)

    if (-not (Test-Path -LiteralPath $Root -PathType Container)) {
        throw "Expected a compiled output folder at $Root."
    }

    $rootFull = [System.IO.Path]::GetFullPath($Root)
    Get-ChildItem -LiteralPath $rootFull -Recurse -File |
        Where-Object { $_.Extension -in @(".py", ".pyw") } |
        Where-Object {
            $relative = $_.FullName.Substring($rootFull.Length).TrimStart("\", "/")
            if ($relative -ieq "background.py") {
                return $true
            }
            foreach ($prefix in $script:FirstPartyPythonPrefixes) {
                if ($relative.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
                    return $true
                }
            }
            return $false
        }
}

function Remove-FirstPartyPythonSource {
    param([string]$DistDirectory)

    $files = @(Get-FirstPartyPythonFiles -Root $DistDirectory)
    foreach ($file in $files) {
        Write-Host "Stripping first-party source from payload: $($file.FullName)"
        Remove-Item -LiteralPath $file.FullName -Force
    }

    $remaining = @(Get-FirstPartyPythonFiles -Root $DistDirectory)
    if ($remaining.Count -gt 0) {
        $list = ($remaining | ForEach-Object { $_.FullName }) -join "; "
        throw "First-party Python source remains in $DistDirectory : $list"
    }
}

function Assert-DataFoldersShipped {
    param([string]$DistDirectory)

    # The 5 October trial installer shipped without app/api/static, so every
    # page lost its stylesheet and fonts. Fail the build if any file from
    # these folders is missing from the compiled output.
    foreach ($relative in @("app\api\templates", "app\api\static", "assets")) {
        $sourceRoot = [System.IO.Path]::GetFullPath(
            (Join-Path $script:ProjectRoot $relative))

        foreach ($file in Get-ChildItem -LiteralPath $sourceRoot -Recurse -File) {
            $inner = $file.FullName.Substring($sourceRoot.Length).TrimStart("\", "/")
            $shipped = Join-Path (Join-Path $DistDirectory $relative) $inner

            if (-not (Test-Path -LiteralPath $shipped -PathType Leaf)) {
                throw "The compiled output is missing $relative\$inner"
            }
        }
    }
}

$script:AppIcon = "--windows-icon-from-ico=assets/orion.ico"
# Without version information Windows shows the bare file name (for example
# "desktop_window.exe") when right-clicking the taskbar icon and in Task Manager.
$versionLine = Select-String -LiteralPath (Join-Path $script:ProjectRoot "config\version.py") `
    -Pattern '^VERSION\s*=\s*"(\d+(?:\.\d+){0,3})"'
if (-not $versionLine) {
    throw "Could not read a numeric VERSION from config\version.py."
}
$numericVersion = $versionLine.Matches[0].Groups[1].Value
while (($numericVersion -split "\.").Count -lt 4) { $numericVersion += ".0" }
$script:VersionInfo = @(
    "--company-name=StreamGaffer",
    "--product-name=StreamGaffer",
    "--file-description=StreamGaffer",
    "--product-version=$numericVersion",
    "--file-version=$numericVersion"
)
# The background runtime, window shell and tray icon are all launched
# without a console attached (matching how pythonw.exe / a hidden
# PowerShell window run them today) - 'disable' is Nuitka's free
# no-console mode, distinct from the paid macOS bundle-only feature of
# the same name.
$script:NoConsole = "--windows-console-mode=disable"

& (Join-Path $PSScriptRoot "prepare-nuitka-build-environment.ps1") `
    -VerifyOnly -PythonPath $script:BuildPython
if ($LASTEXITCODE -ne 0) {
    throw "The pinned Nuitka build environment failed verification."
}
Initialize-MsvcEnvironment
Assert-FirstPartyLicensePolicy -Path (Join-Path $script:ProjectRoot "LICENSE")

Write-Host "Compiling background.py (Flask server and runtime)..."
Invoke-NuitkaStandaloneCompile -EntryPoint "background.py" -ExtraArguments @(
    "--include-package=app",
    "--include-package=config",
    "--include-data-dir=app/api/templates=app/api/templates",
    "--include-data-dir=app/api/static=app/api/static",
    "--include-data-dir=assets=assets",
    $script:NoConsole,
    $script:AppIcon
)

$backgroundDist = Join-Path $script:OutputRoot "background.dist"
Copy-RuntimeDataFiles -DistDirectory $backgroundDist
Assert-DataFoldersShipped -DistDirectory $backgroundDist
Add-ThirdPartyLicenseMaterial -DistDirectory $backgroundDist
Remove-FirstPartyPythonSource -DistDirectory $backgroundDist

Write-Host "Compiling scripts/desktop_window.py (pywebview shell)..."
Invoke-NuitkaStandaloneCompile -EntryPoint "scripts/desktop_window.py" -ExtraArguments @(
    $script:NoConsole,
    $script:AppIcon
)

$desktopDist = Join-Path $script:OutputRoot "desktop_window.dist"
Copy-RuntimeDataFiles -DistDirectory $desktopDist -RelativePaths @(
    "assets/orion.ico",
    "assets/orion-icon.png"
)
Remove-FirstPartyPythonSource -DistDirectory $desktopDist

Write-Host "Compiling scripts/tray_app.py (system tray controller)..."
Invoke-NuitkaStandaloneCompile -EntryPoint "scripts/tray_app.py" -ExtraArguments @(
    $script:NoConsole,
    $script:AppIcon
)

$trayDist = Join-Path $script:OutputRoot "tray_app.dist"
Copy-RuntimeDataFiles -DistDirectory $trayDist -RelativePaths @(
    "assets/orion.ico",
    "assets/orion-icon.png"
)
Remove-FirstPartyPythonSource -DistDirectory $trayDist

# The elevated helper that lets StreamGaffer read playback from an mpv that
# Stremio started with administrator rights. Its own folder, because the
# protected copy under Program Files is made from the whole folder.
Write-Host "Compiling scripts/mpv_elevation_helper.py (elevated mpv detection helper)..."
Invoke-NuitkaStandaloneCompile -EntryPoint "scripts/mpv_elevation_helper.py" -ExtraArguments @(
    $script:NoConsole,
    $script:AppIcon
) -FileDescription "StreamGaffer Playback Detection Helper"

$helperDist = Join-Path $script:OutputRoot "mpv_elevation_helper.dist"
if (-not (Test-Path -LiteralPath (Join-Path $helperDist "mpv_elevation_helper.exe") -PathType Leaf)) {
    throw "The compile did not produce mpv_elevation_helper.exe."
}
Remove-FirstPartyPythonSource -DistDirectory $helperDist

Write-Host ""
Write-Host "Standalone compile complete (unsigned payload; no first-party .py)."
Write-Host "  Runtime: $backgroundDist\background.exe"
Write-Host "  Window shell: $desktopDist\desktop_window.exe"
Write-Host "  Tray: $trayDist\tray_app.exe"
Write-Host "  Detection helper: $helperDist\mpv_elevation_helper.exe"
Write-Host ""
Write-Host "Not done by this script: WiX installer packaging - see" `
    "packaging/wix and scripts/build-wix-installer.ps1."
