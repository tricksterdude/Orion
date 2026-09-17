param(
    [switch]$SkipNuitka,
    [string]$NuitkaOutputDirectory = "",
    [string]$OutputDirectory = ""
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

$script:ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$script:NuitkaOutputRoot = if ([string]::IsNullOrWhiteSpace($NuitkaOutputDirectory)) {
    Join-Path $script:ProjectRoot "build\nuitka-standalone"
} else {
    [System.IO.Path]::GetFullPath($NuitkaOutputDirectory)
}
$script:WixOutputRoot = if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    Join-Path $script:ProjectRoot "build\wix-output"
} else {
    [System.IO.Path]::GetFullPath($OutputDirectory)
}
$script:WixProject = Join-Path $script:ProjectRoot "packaging\wix\StreamGaffer.wixproj"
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

function Test-FirstPartyPythonRelativePath {
    param([string]$Name)

    $normalised = $Name.Replace("/", "\").TrimStart("\")
    if ($normalised -ieq "background.py") {
        return $true
    }
    foreach ($prefix in $script:FirstPartyPythonPrefixes) {
        $prefixNormalised = $prefix.Replace("/", "\")
        if ($normalised.StartsWith(
            $prefixNormalised,
            [System.StringComparison]::OrdinalIgnoreCase
        )) {
            return $true
        }
    }
    return $false
}

function Test-FirstPartyPythonMsiFileName {
    param([string]$Name)

    # The MSI File table stores the leaf name, not the harvested
    # relative path. Only fail on uniquely first-party entry points
    # so third-party packages that still ship a few .py files are
    # not treated as StreamGaffer source.
    $leaf = [System.IO.Path]::GetFileName($Name)
    return $leaf -in @(
        "background.py",
        "tray_app.py",
        "desktop_window.py",
        "local_configuration.py",
        "setup_profile.py"
    )
}

function Assert-NoFirstPartyPythonInDist {
    param([string]$DistDirectory)

    $rootFull = [System.IO.Path]::GetFullPath($DistDirectory)
    $leaked = Get-ChildItem -LiteralPath $rootFull -Recurse -File |
        Where-Object { $_.Extension -in @(".py", ".pyw") } |
        Where-Object {
            $relative = $_.FullName.Substring($rootFull.Length).TrimStart("\", "/")
            Test-FirstPartyPythonRelativePath -Name $relative
        }
    if (@($leaked).Count -gt 0) {
        $list = ($leaked | ForEach-Object { $_.FullName }) -join "; "
        throw "First-party Python source is still in $DistDirectory : $list"
    }
}

function Get-MsiLongFileNames {
    param([string]$MsiPath)

    $installer = New-Object -ComObject WindowsInstaller.Installer
    $database = $installer.OpenDatabase($MsiPath, 0)
    $view = $database.OpenView("SELECT FileName FROM File")
    $view.Execute() | Out-Null
    $names = New-Object System.Collections.Generic.List[string]
    while ($record = $view.Fetch()) {
        $raw = [string]$record.StringData(1)
        if ($raw.Contains("|")) {
            $names.Add($raw.Split("|")[-1])
        } else {
            $names.Add($raw)
        }
    }
    $view.Close()
    return $names
}

function Get-WebView2Bootstrapper {
    param([string]$Destination)

    $url = "https://go.microsoft.com/fwlink/p/?LinkId=2124703"
    New-Item -ItemType Directory -Path (Split-Path -Parent $Destination) -Force |
        Out-Null
    Write-Host "Downloading Microsoft WebView2 Evergreen bootstrapper..."
    Invoke-WebRequest -Uri $url -OutFile $Destination -UseBasicParsing
    if (-not (Test-Path -LiteralPath $Destination -PathType Leaf)) {
        throw "WebView2 bootstrapper download produced no file at $Destination."
    }
    if ((Get-Item -LiteralPath $Destination).Length -lt 1024) {
        throw "WebView2 bootstrapper download looks empty: $Destination"
    }
    return $Destination
}

if (-not $SkipNuitka) {
    Write-Host "Compiling background.exe, desktop_window.exe and tray_app.exe with Nuitka..."
    & (Join-Path $PSScriptRoot "build-nuitka-standalone.ps1") -OutputDirectory $script:NuitkaOutputRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Nuitka compilation failed."
    }
}

foreach ($distName in @("background.dist", "desktop_window.dist", "tray_app.dist")) {
    $distPath = Join-Path $script:NuitkaOutputRoot $distName
    if (-not (Test-Path -LiteralPath $distPath -PathType Container)) {
        throw "Expected a Nuitka output at $distPath. Run without -SkipNuitka first."
    }
    Assert-NoFirstPartyPythonInDist -DistDirectory $distPath
}

$versionModule = Join-Path $script:ProjectRoot "config\version.py"
$versionLine = Select-String -LiteralPath $versionModule -Pattern '^VERSION\s*=\s*"([^"]+)"'
if (-not $versionLine) {
    throw "Could not read VERSION from $versionModule."
}
$script:ProductVersion = $versionLine.Matches[0].Groups[1].Value
Write-Host "Packaging unsigned StreamGaffer $script:ProductVersion (SmartScreen warnings expected)..."

$webview2Setup = Join-Path $script:WixOutputRoot "MicrosoftEdgeWebView2Setup.exe"
Get-WebView2Bootstrapper -Destination $webview2Setup | Out-Null
$webview2Sha = (Get-FileHash -LiteralPath $webview2Setup -Algorithm SHA256).Hash.ToLowerInvariant()

dotnet build $script:WixProject `
    --configuration Release `
    --output $script:WixOutputRoot `
    "/p:ProductVersion=$script:ProductVersion" `
    "/p:ProjectRoot=$script:ProjectRoot" `
    "/p:BackgroundDistDir=$(Join-Path $script:NuitkaOutputRoot 'background.dist')" `
    "/p:DesktopWindowDistDir=$(Join-Path $script:NuitkaOutputRoot 'desktop_window.dist')" `
    "/p:TrayAppDistDir=$(Join-Path $script:NuitkaOutputRoot 'tray_app.dist')" `
    "/p:WebView2Bootstrapper=$webview2Setup"

if ($LASTEXITCODE -ne 0) {
    throw "WiX packaging failed."
}

$msiPath = Join-Path $script:WixOutputRoot "StreamGaffer.msi"
if (-not (Test-Path -LiteralPath $msiPath -PathType Leaf)) {
    throw "WiX did not produce $msiPath."
}

$msiFiles = Get-MsiLongFileNames -MsiPath $msiPath
$leakedMsi = @($msiFiles | Where-Object { Test-FirstPartyPythonMsiFileName -Name $_ })
if ($leakedMsi.Count -gt 0) {
    throw "First-party Python source is present in the MSI File table: $($leakedMsi -join '; ')"
}

$venvPython = Join-Path $script:ProjectRoot ".venv\Scripts\python.exe"
$nuitkaVersion = "unknown"
if (Test-Path -LiteralPath $venvPython -PathType Leaf) {
    $nuitkaVersion = (& $venvPython -m nuitka --version 2>$null | Select-Object -First 1)
    if ([string]::IsNullOrWhiteSpace("$nuitkaVersion")) {
        $nuitkaVersion = "unknown"
    }
}

$sourceCommit = & git -C $script:ProjectRoot rev-parse HEAD
if ($LASTEXITCODE -ne 0) {
    $sourceCommit = "unknown"
}

$sha256 = (Get-FileHash -LiteralPath $msiPath -Algorithm SHA256).Hash.ToLowerInvariant()
$manifestPath = Join-Path $script:WixOutputRoot "release-manifest.json"
$manifest = [ordered]@{
    product = "StreamGaffer"
    version = $script:ProductVersion
    distribution = "community-unsigned"
    signed = $false
    source_commit = "$sourceCommit"
    nuitka_version = "$nuitkaVersion"
    artifact = "StreamGaffer.msi"
    sha256 = $sha256
    webview2_bootstrapper = "MicrosoftEdgeWebView2Setup.exe"
    webview2_bootstrapper_sha256 = $webview2Sha
    webview2_bootstrapper_install = "skipped when WebView2 is already present; otherwise /silent /install as the current user, Administrator only if Windows asks"
}
$manifest | ConvertTo-Json | Set-Content -LiteralPath $manifestPath -Encoding utf8

Write-Host ""
Write-Host "UNSIGNED community MSI (SmartScreen warnings expected)"
Write-Host "MSI: $msiPath"
Write-Host "SHA256: $sha256"
Write-Host "Manifest: $manifestPath"
