param(
    [string]$CacheDirectory = "",
    [string]$OutputDirectory = ""
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

$script:ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$script:DefinitionPath = Join-Path $script:ProjectRoot "packaging\ffprobe\bundle.json"
$script:NoticePath = Join-Path $script:ProjectRoot "packaging\ffprobe\THIRD-PARTY-NOTICES.txt"
$script:LicensesSourceRoot = Join-Path $script:ProjectRoot "packaging\ffprobe\third-party-licenses"
$script:LicensesDirectoryName = "third-party-licenses"
$script:CacheRoot = if ([string]::IsNullOrWhiteSpace($CacheDirectory)) {
    Join-Path $script:ProjectRoot "build\ffprobe-cache"
} else {
    [System.IO.Path]::GetFullPath($CacheDirectory)
}
$script:OutputRoot = if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    Join-Path $script:ProjectRoot "build\ffprobe-bundle"
} else {
    [System.IO.Path]::GetFullPath($OutputDirectory)
}

function Get-Sha256 {
    param([string]$Path)

    return (Get-FileHash -LiteralPath $Path -Algorithm SHA256).Hash.ToLowerInvariant()
}

function Assert-FileMatches {
    param($Definition, [string]$Path)

    if (-not (Test-Path -LiteralPath $Path -PathType Leaf)) {
        throw "Expected file is missing: $Path"
    }
    $item = Get-Item -LiteralPath $Path
    if ($item.Length -ne [long]$Definition.bytes) {
        throw "Size mismatch for $($Definition.name): $($item.Length)"
    }
    $actual = Get-Sha256 $Path
    if ($actual -ne [string]$Definition.sha256) {
        throw "SHA-256 mismatch for $($Definition.name): $actual"
    }
}

$definition = Get-Content -LiteralPath $script:DefinitionPath -Raw |
    ConvertFrom-Json
$archivePath = Join-Path $script:CacheRoot $definition.archive.filename
New-Item -ItemType Directory -Path $script:CacheRoot -Force | Out-Null

if (-not (Test-Path -LiteralPath $archivePath -PathType Leaf)) {
    Write-Host "Downloading the pinned LGPL FFprobe build..."
    Invoke-WebRequest -UseBasicParsing -Uri $definition.archive.url `
        -OutFile $archivePath
}

$archiveDefinition = [pscustomobject]@{
    name = $definition.archive.filename
    bytes = $definition.archive.bytes
    sha256 = $definition.archive.sha256
}
Assert-FileMatches -Definition $archiveDefinition -Path $archivePath

$expectedNames = @(
    @($definition.files | ForEach-Object { [string]$_.name }) +
    "THIRD-PARTY-NOTICES.txt" +
    "FFPROBE-BUNDLE.json"
)
if (Test-Path -LiteralPath $script:OutputRoot -PathType Container) {
    $unexpected = @(
        Get-ChildItem -LiteralPath $script:OutputRoot -Force |
        Where-Object {
            $expectedNames -notcontains $_.Name -and
            $_.Name -ne $script:LicensesDirectoryName
        }
    )
    if ($unexpected.Count -gt 0) {
        throw "Refusing to replace an FFprobe output folder containing unexpected files."
    }
    foreach ($name in $expectedNames) {
        $existing = Join-Path $script:OutputRoot $name
        if (Test-Path -LiteralPath $existing -PathType Leaf) {
            Remove-Item -LiteralPath $existing -Force
        }
    }
    $existingLicenses = Join-Path $script:OutputRoot $script:LicensesDirectoryName
    if (Test-Path -LiteralPath $existingLicenses -PathType Container) {
        Remove-Item -LiteralPath $existingLicenses -Recurse -Force
    }
} else {
    New-Item -ItemType Directory -Path $script:OutputRoot -Force | Out-Null
}

Add-Type -AssemblyName System.IO.Compression
Add-Type -AssemblyName System.IO.Compression.FileSystem
$archive = [System.IO.Compression.ZipFile]::OpenRead($archivePath)
try {
    foreach ($file in $definition.files) {
        $entryName = (
            [string]$definition.archive.root + "/" +
            [string]$file.archive_path
        )
        $entries = @($archive.Entries | Where-Object { $_.FullName -eq $entryName })
        if ($entries.Count -ne 1) {
            throw "Expected exactly one archive entry named $entryName."
        }
        $destination = Join-Path $script:OutputRoot $file.name
        $input = $entries[0].Open()
        $output = [System.IO.File]::Open(
            $destination,
            [System.IO.FileMode]::CreateNew,
            [System.IO.FileAccess]::Write,
            [System.IO.FileShare]::None
        )
        try {
            $input.CopyTo($output)
        } finally {
            $output.Dispose()
            $input.Dispose()
        }
        Assert-FileMatches -Definition $file -Path $destination
    }
} finally {
    $archive.Dispose()
}

Copy-Item -LiteralPath $script:NoticePath `
    -Destination (Join-Path $script:OutputRoot "THIRD-PARTY-NOTICES.txt")
Copy-Item -LiteralPath $script:DefinitionPath `
    -Destination (Join-Path $script:OutputRoot "FFPROBE-BUNDLE.json")

$licensesOutput = Join-Path $script:OutputRoot $script:LicensesDirectoryName
Copy-Item -LiteralPath $script:LicensesSourceRoot -Destination $licensesOutput -Recurse

$expectedLicenseDirs = @(
    Get-ChildItem -LiteralPath $script:LicensesSourceRoot -Directory |
    ForEach-Object { $_.Name } | Sort-Object
)
$actualLicenseDirs = @(
    Get-ChildItem -LiteralPath $licensesOutput -Directory |
    ForEach-Object { $_.Name } | Sort-Object
)
if (@(Compare-Object $expectedLicenseDirs $actualLicenseDirs).Count -gt 0) {
    throw "The copied third-party licence folder did not match its source exactly."
}
foreach ($directory in $expectedLicenseDirs) {
    $licenseFile = Join-Path $licensesOutput "$directory\LICENSE.txt"
    if (-not (Test-Path -LiteralPath $licenseFile -PathType Leaf)) {
        throw "Missing LICENSE.txt for third-party component: $directory"
    }
}

$forbidden = @(
    Get-ChildItem -LiteralPath $script:OutputRoot -File -Recurse |
    Where-Object { $definition.excluded_executables -contains $_.Name }
)
if ($forbidden.Count -gt 0) {
    throw "A forbidden FFmpeg executable reached the FFprobe bundle."
}

$actualNames = @(
    Get-ChildItem -LiteralPath $script:OutputRoot -File |
    ForEach-Object { $_.Name }
)
$missing = @($expectedNames | Where-Object { $actualNames -notcontains $_ })
$extra = @($actualNames | Where-Object { $expectedNames -notcontains $_ })
if ($missing.Count -gt 0 -or $extra.Count -gt 0) {
    throw "The prepared FFprobe bundle did not match its exact file allowlist."
}

$totalBytes = (
    Get-ChildItem -LiteralPath $script:OutputRoot -File |
    Measure-Object -Property Length -Sum
).Sum
Write-Host "Verified LGPL FFprobe bundle prepared."
Write-Host "Bundle: $script:OutputRoot"
Write-Host "Files: $($actualNames.Count)"
Write-Host "Bytes: $totalBytes"
