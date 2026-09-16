param(
    [ValidateSet("Install", "Repair", "Check", "Uninstall")]
    [string]$Action = "Install",
    [ValidateSet("Default", "Enabled", "Disabled", "Keep")]
    [string]$Startup = "Default",
    [switch]$CreateDesktopShortcut,
    [switch]$KeepStopped,
    [switch]$Json
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

$script:ProjectRoot = [System.IO.Path]::GetFullPath(
    (Join-Path $PSScriptRoot "..")
)
$script:Requirements = Join-Path $script:ProjectRoot "requirements.txt"
$script:VersionFile = Join-Path $script:ProjectRoot "config\version.py"
$script:TrayScript = Join-Path $script:ProjectRoot "scripts\orion-tray.ps1"
$script:LauncherScript = Join-Path $script:ProjectRoot "scripts\orion-launch.vbs"
$script:IconPath = Join-Path $script:ProjectRoot "assets\orion.ico"
$script:VenvDirectory = Join-Path $script:ProjectRoot ".venv"
$script:VenvPython = Join-Path $script:VenvDirectory "Scripts\python.exe"
$script:VenvPythonw = Join-Path $script:VenvDirectory "Scripts\pythonw.exe"
$script:Programs = [Environment]::GetFolderPath("Programs")
$script:Desktop = [Environment]::GetFolderPath("DesktopDirectory")
$script:ShortcutDirectory = Join-Path $script:Programs "Orion Home Cinema"
$script:StartMenuShortcut = Join-Path $script:ShortcutDirectory "Orion Home Cinema.lnk"
$script:DesktopShortcutPath = if ([string]::IsNullOrWhiteSpace($script:Desktop)) {
    ""
}
else {
    Join-Path $script:Desktop "Orion Home Cinema.lnk"
}
$script:StartupPath = "HKCU:\Software\Microsoft\Windows\CurrentVersion\Run"
$script:StartupName = "OrionHomeCinema"
$script:LocalDirectory = Join-Path $env:LOCALAPPDATA "Orion"
$script:ManifestPath = Join-Path $script:LocalDirectory "installation.json"
$script:ToolsDirectory = Join-Path $env:LOCALAPPDATA "StreamGaffer"
$script:LegacyToolsDirectory = $script:LocalDirectory

function Get-TrayCommand {
    return ('wscript.exe //B //Nologo "{0}"' -f $script:LauncherScript)
}

function Get-LegacyTrayCommand {
    return (
        'powershell.exe -NoProfile -WindowStyle Hidden ' +
        '-ExecutionPolicy Bypass -File "{0}"' -f $script:TrayScript
    )
}

function Get-OrionVersion {
    try {
        $match = Select-String `
            -LiteralPath $script:VersionFile `
            -Pattern '^VERSION\s*=\s*["'']([^"'']+)["'']' `
            -ErrorAction Stop |
            Select-Object -First 1

        if ($null -ne $match) {
            return $match.Matches[0].Groups[1].Value
        }
    }
    catch {
    }

    return "unknown"
}

function Test-StartupEnabled {
    try {
        $value = Get-ItemPropertyValue `
            -Path $script:StartupPath `
            -Name $script:StartupName `
            -ErrorAction Stop
        return ([string]$value).Trim() -eq (Get-TrayCommand)
    }
    catch {
        return $false
    }
}

function Test-CommandAvailable {
    param([string]$Name)

    return $null -ne (Get-Command $Name -ErrorAction SilentlyContinue)
}

function Test-PythonDependencies {
    if (-not (Test-Path -LiteralPath $script:VenvPython -PathType Leaf)) {
        return $false
    }

    & $script:VenvPython `
        -c "import flask, psutil, requests, websocket" `
        2>$null
    return $LASTEXITCODE -eq 0
}

function Test-SoundVolumeHelper {
    param([string]$RelativePath)

    $candidates = @(
        (Join-Path $script:ToolsDirectory $RelativePath),
        (Join-Path $script:LegacyToolsDirectory $RelativePath)
    )

    foreach ($candidate in $candidates) {
        if (Test-Path -LiteralPath $candidate -PathType Leaf) {
            return $true
        }
    }

    return $false
}

function Get-InstallStatus {
    $soundVolumeView = Test-SoundVolumeHelper `
        "tools\SoundVolumeView\SoundVolumeView.exe"
    $soundVolumeCommand = Test-SoundVolumeHelper `
        "tools\SoundVolumeCommandLine\svcl.exe"

    return [ordered]@{
        action = $Action.ToLowerInvariant()
        orion_version = Get-OrionVersion
        project_root = $script:ProjectRoot
        windows = $env:OS -eq "Windows_NT"
        source_ready = (
            (Test-Path -LiteralPath $script:Requirements -PathType Leaf) -and
            (Test-Path -LiteralPath $script:TrayScript -PathType Leaf) -and
            (Test-Path -LiteralPath $script:LauncherScript -PathType Leaf) -and
            (Test-Path -LiteralPath $script:IconPath -PathType Leaf)
        )
        environment_ready = Test-Path `
            -LiteralPath $script:VenvPython `
            -PathType Leaf
        dependencies_ready = Test-PythonDependencies
        start_menu_shortcut = Test-Path `
            -LiteralPath $script:StartMenuShortcut `
            -PathType Leaf
        desktop_shortcut = (
            -not [string]::IsNullOrWhiteSpace($script:DesktopShortcutPath) -and
            (Test-Path -LiteralPath $script:DesktopShortcutPath -PathType Leaf)
        )
        start_with_windows = Test-StartupEnabled
        optional = [ordered]@{
            docker = Test-CommandAvailable "docker.exe"
            ffprobe = Test-CommandAvailable "ffprobe.exe"
            sound_volume_view = $soundVolumeView
            sound_volume_command_line = $soundVolumeCommand
        }
        manifest = Test-Path `
            -LiteralPath $script:ManifestPath `
            -PathType Leaf
    }
}

function Resolve-BasePython {
    $launcher = Get-Command "py.exe" -ErrorAction SilentlyContinue

    if ($null -ne $launcher) {
        & $launcher.Source -3.12 -c "import sys; assert sys.version_info >= (3, 12)" 2>$null

        if ($LASTEXITCODE -eq 0) {
            return @($launcher.Source, "-3.12")
        }
    }

    $python = Get-Command "python.exe" -ErrorAction SilentlyContinue

    if ($null -ne $python) {
        & $python.Source -c "import sys; assert sys.version_info >= (3, 12)" 2>$null

        if ($LASTEXITCODE -eq 0) {
            return @($python.Source)
        }
    }

    throw "Python 3.12 or newer is required. Install Python, then run Orion setup again."
}

function New-OrionEnvironment {
    if (Test-Path -LiteralPath $script:VenvPython -PathType Leaf) {
        return
    }

    $python = Resolve-BasePython
    $executable = $python[0]
    $arguments = @()

    if ($python.Count -gt 1) {
        $arguments += $python[1..($python.Count - 1)]
    }

    $arguments += @("-m", "venv", $script:VenvDirectory)
    & $executable @arguments

    if ($LASTEXITCODE -ne 0) {
        throw "Orion could not create its private Python environment."
    }
}

function Install-OrionDependencies {
    & $script:VenvPython `
        -m pip install `
        --disable-pip-version-check `
        --requirement $script:Requirements

    if ($LASTEXITCODE -ne 0 -or -not (Test-PythonDependencies)) {
        throw "Orion's Python dependencies could not be installed or verified."
    }
}

function New-OrionShortcut {
    param([string]$Path)

    $directory = Split-Path -Parent $Path
    New-Item -ItemType Directory -Path $directory -Force | Out-Null
    $shell = New-Object -ComObject WScript.Shell
    $shortcut = $shell.CreateShortcut($Path)
    $shortcut.TargetPath = Join-Path $env:SystemRoot "System32\wscript.exe"
    $shortcut.Arguments = '//B //Nologo "{0}" open' -f $script:LauncherScript
    $shortcut.WorkingDirectory = $script:ProjectRoot
    $shortcut.Description = "Open Orion Home Cinema"
    $shortcut.IconLocation = "$script:IconPath,0"
    $shortcut.Save()
}

function Set-OrionStartup {
    param([bool]$Enabled)

    if ($Enabled) {
        New-Item -Path $script:StartupPath -Force | Out-Null
        New-ItemProperty `
            -Path $script:StartupPath `
            -Name $script:StartupName `
            -PropertyType String `
            -Value (Get-TrayCommand) `
            -Force | Out-Null
    }
    else {
        Remove-ItemProperty `
            -Path $script:StartupPath `
            -Name $script:StartupName `
            -ErrorAction SilentlyContinue
    }
}

function Write-InstallManifest {
    New-Item -ItemType Directory -Path $script:LocalDirectory -Force |
        Out-Null
    $document = [ordered]@{
        version = 1
        orion_version = Get-OrionVersion
        project_root = $script:ProjectRoot
        installed_at = [DateTime]::UtcNow.ToString("o")
        start_menu_shortcut = $script:StartMenuShortcut
        start_with_windows = Test-StartupEnabled
    } | ConvertTo-Json
    [System.IO.File]::WriteAllText(
        $script:ManifestPath,
        $document + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )
}

function Start-OrionTray {
    Start-Process `
        -FilePath "wscript.exe" `
        -ArgumentList ('//B //Nologo "{0}"' -f $script:LauncherScript) `
        -WorkingDirectory $script:ProjectRoot `
        -WindowStyle Hidden
}

function Test-LegacyStartupEnabled {
    try {
        $value = Get-ItemPropertyValue `
            -Path $script:StartupPath `
            -Name $script:StartupName `
            -ErrorAction Stop
        return ([string]$value).Trim() -eq (Get-LegacyTrayCommand)
    }
    catch {
        return $false
    }
}

function Invoke-InstallOrRepair {
    if ($env:OS -ne "Windows_NT") {
        throw "Orion setup currently supports Windows only."
    }

    if (-not (Test-Path -LiteralPath $script:Requirements -PathType Leaf)) {
        throw "Run setup from a complete Orion source folder."
    }

    $legacyStartupEnabled = Test-LegacyStartupEnabled

    New-OrionEnvironment
    Install-OrionDependencies
    New-OrionShortcut $script:StartMenuShortcut

    if ($CreateDesktopShortcut) {
        if ([string]::IsNullOrWhiteSpace($script:DesktopShortcutPath)) {
            throw "Windows did not provide a Desktop folder for this account."
        }
        New-OrionShortcut $script:DesktopShortcutPath
    }

    $startupChoice = $Startup

    if ($startupChoice -eq "Default") {
        $startupChoice = if ($Action -eq "Install") { "Enabled" } else { "Keep" }
    }

    if ($startupChoice -eq "Enabled") {
        Set-OrionStartup $true
    }
    elseif ($startupChoice -eq "Disabled") {
        Set-OrionStartup $false
    }
    elseif ($legacyStartupEnabled) {
        Set-OrionStartup $true
    }

    Write-InstallManifest

    if (-not $KeepStopped) {
        Start-OrionTray
    }
}

function Invoke-Uninstall {
    Set-OrionStartup $false
    Remove-Item -LiteralPath $script:StartMenuShortcut -Force -ErrorAction SilentlyContinue
    if (-not [string]::IsNullOrWhiteSpace($script:DesktopShortcutPath)) {
        Remove-Item -LiteralPath $script:DesktopShortcutPath -Force -ErrorAction SilentlyContinue
    }
    Remove-Item -LiteralPath $script:ManifestPath -Force -ErrorAction SilentlyContinue

    if (
        (Test-Path -LiteralPath $script:ShortcutDirectory -PathType Container) -and
        -not (Get-ChildItem -LiteralPath $script:ShortcutDirectory -Force)
    ) {
        Remove-Item -LiteralPath $script:ShortcutDirectory -Force
    }
}

try {
    if ($Action -eq "Install" -or $Action -eq "Repair") {
        Invoke-InstallOrRepair
    }
    elseif ($Action -eq "Uninstall") {
        Invoke-Uninstall
    }

    $status = Get-InstallStatus

    if ($Json) {
        $status | ConvertTo-Json -Depth 4 -Compress
        exit 0
    }

    Write-Host
    Write-Host "Orion setup: $Action complete"
    Write-Host
    Write-Host "Private environment : $($status.environment_ready)"
    Write-Host "Dependencies        : $($status.dependencies_ready)"
    Write-Host "Start Menu shortcut : $($status.start_menu_shortcut)"
    Write-Host "Start with Windows  : $($status.start_with_windows)"
    Write-Host

    if ($Action -eq "Uninstall") {
        Write-Host "Orion's source, local profile and private settings were preserved."
    }
    elseif (
        ($Action -eq "Install" -or $Action -eq "Repair") -and
        -not $KeepStopped
    ) {
        Write-Host "Orion is starting in the Windows notification area."
    }
}
catch {
    if ($Json) {
        [ordered]@{
            ok = $false
            action = $Action.ToLowerInvariant()
            message = $_.Exception.Message
        } | ConvertTo-Json -Compress
    }
    else {
        Write-Error $_.Exception.Message
    }
    exit 1
}
