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

if (-not $SkipNuitka) {
    Write-Host "Compiling background.exe, desktop_window.exe and tray_app.exe with Nuitka..."
    & (Join-Path $PSScriptRoot "build-nuitka-standalone.ps1") -OutputDirectory $script:NuitkaOutputRoot
}

foreach ($distName in @("background.dist", "desktop_window.dist", "tray_app.dist")) {
    $distPath = Join-Path $script:NuitkaOutputRoot $distName
    if (-not (Test-Path -LiteralPath $distPath -PathType Container)) {
        throw "Expected a Nuitka output at $distPath. Run without -SkipNuitka first."
    }
}

$versionModule = Join-Path $script:ProjectRoot "config\version.py"
$versionLine = Select-String -LiteralPath $versionModule -Pattern '^VERSION\s*=\s*"([^"]+)"'
if (-not $versionLine) {
    throw "Could not read VERSION from $versionModule."
}
$script:ProductVersion = $versionLine.Matches[0].Groups[1].Value
Write-Host "Packaging StreamGaffer $script:ProductVersion..."

dotnet build $script:WixProject `
    --configuration Release `
    --output $script:WixOutputRoot `
    "/p:ProductVersion=$script:ProductVersion" `
    "/p:ProjectRoot=$script:ProjectRoot" `
    "/p:BackgroundDistDir=$(Join-Path $script:NuitkaOutputRoot 'background.dist')" `
    "/p:DesktopWindowDistDir=$(Join-Path $script:NuitkaOutputRoot 'desktop_window.dist')" `
    "/p:TrayAppDistDir=$(Join-Path $script:NuitkaOutputRoot 'tray_app.dist')"

if ($LASTEXITCODE -ne 0) {
    throw "WiX packaging failed."
}

Write-Host ""
Write-Host "MSI: $script:WixOutputRoot\StreamGaffer.msi"
