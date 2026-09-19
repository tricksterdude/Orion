param(
    [switch]$SkipNuitka,
    [string]$NuitkaOutputDirectory = "",
    [string]$FfprobeBundleDirectory = "",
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
$script:FfprobeDefinitionPath = Join-Path $script:ProjectRoot "packaging\ffprobe\bundle.json"
$script:FfprobeBundleRoot = if ([string]::IsNullOrWhiteSpace($FfprobeBundleDirectory)) {
    Join-Path $script:ProjectRoot "build\ffprobe-bundle"
} else {
    [System.IO.Path]::GetFullPath($FfprobeBundleDirectory)
}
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

Write-Host "Preparing the pinned LGPL FFprobe bundle..."
& (Join-Path $PSScriptRoot "fetch-ffprobe.ps1") `
    -OutputDirectory $script:FfprobeBundleRoot
if ($LASTEXITCODE -ne 0) {
    throw "FFprobe bundle preparation failed."
}
$ffprobeDefinition = Get-Content -LiteralPath $script:FfprobeDefinitionPath -Raw |
    ConvertFrom-Json
$ffprobeBundleSize = (
    Get-ChildItem -LiteralPath $script:FfprobeBundleRoot -File |
    Measure-Object -Property Length -Sum
).Sum

$versionModule = Join-Path $script:ProjectRoot "config\version.py"
$versionLine = Select-String -LiteralPath $versionModule -Pattern '^VERSION\s*=\s*"([^"]+)"'
if (-not $versionLine) {
    throw "Could not read VERSION from $versionModule."
}
$script:ProductVersion = $versionLine.Matches[0].Groups[1].Value
Write-Host "Packaging unsigned StreamGaffer $script:ProductVersion (SmartScreen warnings expected)..."

dotnet build $script:WixProject `
    --configuration Release `
    --output $script:WixOutputRoot `
    "/p:ProductVersion=$script:ProductVersion" `
    "/p:ProjectRoot=$script:ProjectRoot" `
    "/p:BackgroundDistDir=$(Join-Path $script:NuitkaOutputRoot 'background.dist')" `
    "/p:DesktopWindowDistDir=$(Join-Path $script:NuitkaOutputRoot 'desktop_window.dist')" `
    "/p:TrayAppDistDir=$(Join-Path $script:NuitkaOutputRoot 'tray_app.dist')" `
    "/p:FfprobeBundleDir=$script:FfprobeBundleRoot"

if ($LASTEXITCODE -ne 0) {
    throw "WiX packaging failed."
}

$msiPath = Join-Path $script:WixOutputRoot "StreamGaffer.msi"
if (-not (Test-Path -LiteralPath $msiPath -PathType Leaf)) {
    throw "WiX did not produce $msiPath."
}

$msiFiles = Get-MsiLongFileNames -MsiPath $msiPath
$requiredFfprobeFiles = @(
    @($ffprobeDefinition.files | ForEach-Object { [string]$_.name }) +
    "THIRD-PARTY-NOTICES.txt" +
    "FFPROBE-BUNDLE.json"
)
foreach ($requiredFile in $requiredFfprobeFiles) {
    if ($msiFiles -notcontains $requiredFile) {
        throw "The MSI is missing required FFprobe file $requiredFile."
    }
}
foreach ($forbiddenFile in $ffprobeDefinition.excluded_executables) {
    if ($msiFiles -contains [string]$forbiddenFile) {
        throw "The MSI contains forbidden executable $forbiddenFile."
    }
}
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
    artifact_bytes = (Get-Item -LiteralPath $msiPath).Length
    sha256 = $sha256
    ffprobe = [ordered]@{
        version = $ffprobeDefinition.version
        architecture = $ffprobeDefinition.architecture
        license = $ffprobeDefinition.license
        installed_bytes = $ffprobeBundleSize
        provider = $ffprobeDefinition.provider
        archive = $ffprobeDefinition.archive
        source = $ffprobeDefinition.source
        build_recipe = $ffprobeDefinition.build_recipe
        files = $ffprobeDefinition.files
        excluded_executables = $ffprobeDefinition.excluded_executables
    }
}
$manifest | ConvertTo-Json -Depth 8 |
    Set-Content -LiteralPath $manifestPath -Encoding utf8

Write-Host ""
Write-Host "UNSIGNED community MSI (SmartScreen warnings expected)"
Write-Host "MSI: $msiPath"
Write-Host "SHA256: $sha256"
Write-Host "Manifest: $manifestPath"
