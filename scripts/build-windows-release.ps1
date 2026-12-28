param(
    [string]$OutputDirectory = "",
    [string]$CacheDirectory = "",
    [switch]$AllowDirty,
    [switch]$SourceOnly
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

$script:ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$script:PackagingRoot = Join-Path $script:ProjectRoot "packaging\windows"
$script:ReleaseDefinition = Join-Path $script:PackagingRoot "release.json"
$script:RequirementsLock = Join-Path $script:PackagingRoot "requirements.lock"
$script:VersionFile = Join-Path $script:ProjectRoot "config\version.py"
$script:OutputRoot = if ([string]::IsNullOrWhiteSpace($OutputDirectory)) {
    Join-Path $script:ProjectRoot "build\windows-release"
} else {
    [System.IO.Path]::GetFullPath($OutputDirectory)
}
$script:CacheRoot = if ([string]::IsNullOrWhiteSpace($CacheDirectory)) {
    Join-Path $script:ProjectRoot "build\windows-cache"
} else {
    [System.IO.Path]::GetFullPath($CacheDirectory)
}
$script:StageRoot = Join-Path $script:OutputRoot "stage\StreamGaffer"
$script:ArtifactRoot = Join-Path $script:OutputRoot "artifacts"

$script:RuntimeFiles = @(
    "background.py",
    "main.py",
    "LICENSE",
    "THIRD-PARTY-NOTICES.txt",
    "requirements.txt",
    "assets/orion.ico",
    "assets/orion-icon.png",
    "config/__init__.py",
    "config/providers.json",
    "config/services.json",
    "config/settings.json",
    "config/settings.py",
    "config/version.py",
    "data/media_profile.json",
    "scripts/orion-launch.vbs",
    "scripts/orion-tray.ps1",
    "scripts/restart_helper.py"
)
$script:RuntimePrefixes = @("app/", "models/", "ui/")
$script:ForbiddenPayloadPatterns = @(
    "^config/local\.json$",
    "^data/(?!media_profile\.json$)",
    "^logs/",
    "(^|/)\.env($|\.)",
    "(^|/)__pycache__/",
    "\.pyc$",
    "(^|/)tests?/",
    "(^|/)test[_-]media/"
)

function Assert-SafeResetTarget {
    param([string]$Path, [string]$AllowedParent)

    $candidate = [System.IO.Path]::GetFullPath($Path).TrimEnd("\")
    $parent = [System.IO.Path]::GetFullPath($AllowedParent).TrimEnd("\")
    $prefix = $parent + [System.IO.Path]::DirectorySeparatorChar

    if (-not $candidate.StartsWith($prefix, [System.StringComparison]::OrdinalIgnoreCase)) {
        throw "Refusing to reset a directory outside the release workspace."
    }
}

function Reset-Directory {
    param([string]$Path, [string]$AllowedParent)

    Assert-SafeResetTarget -Path $Path -AllowedParent $AllowedParent
    if (Test-Path -LiteralPath $Path) {
        Remove-Item -LiteralPath $Path -Recurse -Force
    }
    New-Item -ItemType Directory -Path $Path -Force | Out-Null
}

function Get-Sha256 {
    param([string]$Path)

    $stream = [System.IO.File]::OpenRead($Path)
    $algorithm = [System.Security.Cryptography.SHA256]::Create()
    try {
        $bytes = $algorithm.ComputeHash($stream)
        return ([System.BitConverter]::ToString($bytes)).Replace("-", "")
    } finally {
        $algorithm.Dispose()
        $stream.Dispose()
    }
}

function Get-OrionVersion {
    $match = Select-String -LiteralPath $script:VersionFile `
        -Pattern '^VERSION\s*=\s*["'']([^"'']+)["'']' |
        Select-Object -First 1
    if ($null -eq $match) {
        throw "Orion's version could not be read."
    }
    return $match.Matches[0].Groups[1].Value
}

function Get-GitValue {
    param([string[]]$Arguments)

    $value = & git -C $script:ProjectRoot @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Git could not identify the release source."
    }
    return ([string]$value).Trim()
}

function Test-ReleaseDirty {
    $status = & git -C $script:ProjectRoot status --porcelain
    if ($LASTEXITCODE -ne 0) {
        throw "Git could not check the release source."
    }
    return -not [string]::IsNullOrWhiteSpace((($status | Out-String).Trim()))
}

function Test-RuntimeFile {
    param([string]$RelativePath)

    $normalised = $RelativePath.Replace("\", "/")
    if ($script:RuntimeFiles -contains $normalised) {
        return $true
    }
    foreach ($prefix in $script:RuntimePrefixes) {
        if ($normalised.StartsWith($prefix, [System.StringComparison]::Ordinal)) {
            return $true
        }
    }
    return $false
}

function Assert-PayloadPathSafe {
    param([string]$RelativePath)

    $normalised = $RelativePath.Replace("\", "/")
    foreach ($pattern in $script:ForbiddenPayloadPatterns) {
        if ($normalised -match $pattern) {
            throw "A private or development-only path reached the release payload: $normalised"
        }
    }
}

function Copy-TrackedRuntimeFiles {
    $tracked = & git -C $script:ProjectRoot ls-files
    if ($LASTEXITCODE -ne 0) {
        throw "Git could not list the release files."
    }
    $selected = @($tracked | Where-Object { Test-RuntimeFile $_ } | Sort-Object)
    if ($selected.Count -eq 0) {
        throw "No Orion runtime files were selected."
    }
    foreach ($relative in $selected) {
        Assert-PayloadPathSafe $relative
        $source = Join-Path $script:ProjectRoot $relative
        if (-not (Test-Path -LiteralPath $source -PathType Leaf)) {
            throw "A tracked runtime file is missing: $relative"
        }
        $destination = Join-Path $script:StageRoot $relative
        New-Item -ItemType Directory -Path (Split-Path -Parent $destination) -Force |
            Out-Null
        Copy-Item -LiteralPath $source -Destination $destination
    }
}

function Test-NativeCommandSucceeds {
    param(
        [string]$Executable,
        [string[]]$Arguments
    )

    # Under $ErrorActionPreference = "Stop", Windows PowerShell 5.1 turns
    # anything a native command writes to stderr into a terminating error
    # even with 2>$null, so a missing or odd Python would crash this
    # script instead of reaching its own friendly message. Relax the
    # preference for just this call and judge by the exit code.
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        & $Executable @Arguments 2>$null | Out-Null
        return $LASTEXITCODE -eq 0
    }
    catch {
        return $false
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
}

function Get-BuildPythonCommand {
    $launcher = Get-Command "py.exe" -ErrorAction SilentlyContinue
    if ($null -ne $launcher) {
        if (Test-NativeCommandSucceeds $launcher.Source @(
            "-3.12", "-c", "import sys; assert sys.version_info[:2] == (3, 12)"
        )) {
            return @($launcher.Source, "-3.12")
        }
    }
    $python = Get-Command "python.exe" -ErrorAction SilentlyContinue
    if ($null -ne $python) {
        if (Test-NativeCommandSucceeds $python.Source @(
            "-c", "import sys; assert sys.version_info[:2] == (3, 12)"
        )) {
            return @($python.Source)
        }
    }
    throw "Building Orion requires Python 3.12. The resulting package includes its own runtime."
}

function Invoke-BuildPython {
    param([string[]]$Arguments)

    $command = Get-BuildPythonCommand
    $executable = $command[0]
    $prefix = @()
    if ($command.Count -gt 1) {
        $prefix = $command[1..($command.Count - 1)]
    }
    & $executable @prefix @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "The Python packaging command failed."
    }
}

function Get-VerifiedDownload {
    param([string]$Uri, [string]$Sha256, [string]$Destination)

    New-Item -ItemType Directory -Path (Split-Path -Parent $Destination) -Force |
        Out-Null
    if (-not (Test-Path -LiteralPath $Destination -PathType Leaf)) {
        Invoke-WebRequest -Uri $Uri -OutFile $Destination
    }
    $actual = Get-Sha256 $Destination
    if ($actual -ne $Sha256) {
        throw "A downloaded release input failed its SHA-256 check."
    }
    return $Destination
}

function Install-PrivateRuntime {
    param($Definition)

    $runtimeArchive = Join-Path $script:CacheRoot (
        "python-" + $Definition.python.version + "-embed-amd64.zip"
    )
    Get-VerifiedDownload -Uri $Definition.python.url `
        -Sha256 $Definition.python.sha256 -Destination $runtimeArchive |
        Out-Null

    $runtimeRoot = Join-Path $script:StageRoot "runtime"
    New-Item -ItemType Directory -Path $runtimeRoot -Force | Out-Null
    Expand-Archive -LiteralPath $runtimeArchive -DestinationPath $runtimeRoot

    $wheelRoot = Join-Path $script:CacheRoot "wheels"
    New-Item -ItemType Directory -Path $wheelRoot -Force | Out-Null
    Invoke-BuildPython @(
        "-m", "pip", "download", "--disable-pip-version-check",
        "--only-binary=:all:", "--require-hashes", "--dest", $wheelRoot,
        "--requirement", $script:RequirementsLock
    )

    $sitePackages = Join-Path $runtimeRoot "Lib\site-packages"
    New-Item -ItemType Directory -Path $sitePackages -Force | Out-Null
    Invoke-BuildPython @(
        "-m", "pip", "install", "--disable-pip-version-check", "--no-index",
        "--only-binary=:all:", "--require-hashes", "--no-compile",
        "--find-links", $wheelRoot, "--target", $sitePackages,
        "--requirement", $script:RequirementsLock
    )

    $consoleScripts = Join-Path $sitePackages "bin"
    if (Test-Path -LiteralPath $consoleScripts -PathType Container) {
        Assert-SafeResetTarget -Path $consoleScripts -AllowedParent $sitePackages
        Remove-Item -LiteralPath $consoleScripts -Recurse -Force
    }
    $packagedTests = @(Get-ChildItem -LiteralPath $sitePackages `
        -Directory -Filter "tests" -Recurse |
        Sort-Object { $_.FullName.Length } -Descending)
    foreach ($testDirectory in $packagedTests) {
        Assert-SafeResetTarget -Path $testDirectory.FullName `
            -AllowedParent $sitePackages
        Remove-Item -LiteralPath $testDirectory.FullName -Recurse -Force
    }
    foreach ($record in Get-ChildItem -LiteralPath $sitePackages `
        -Filter "RECORD" -File -Recurse) {
        $lines = @(
            Get-Content -LiteralPath $record.FullName |
            Where-Object {
                -not $_.StartsWith("../../bin/") -and
                $_ -notmatch "(^|/)tests/"
            }
        )
        [System.IO.File]::WriteAllLines(
            $record.FullName,
            $lines,
            [System.Text.UTF8Encoding]::new($false)
        )
    }

    $pth = @("python312.zip", ".", "Lib\site-packages", "..", "import site") -join `
        [Environment]::NewLine
    [System.IO.File]::WriteAllText(
        (Join-Path $runtimeRoot "python312._pth"),
        $pth + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )

    $packagedPython = Join-Path $runtimeRoot "python.exe"
    $previousBytecodeSetting = $env:PYTHONDONTWRITEBYTECODE
    $env:PYTHONDONTWRITEBYTECODE = "1"
    try {
        & $packagedPython -c "import app, flask, psutil, requests, websocket; print('Orion private runtime verified')"
    } finally {
        $env:PYTHONDONTWRITEBYTECODE = $previousBytecodeSetting
    }
    if ($LASTEXITCODE -ne 0) {
        throw "The packaged private runtime could not import Orion's dependencies."
    }

    $bytecodeCaches = @(Get-ChildItem -LiteralPath $sitePackages `
        -Directory -Filter "__pycache__" -Recurse |
        Sort-Object { $_.FullName.Length } -Descending)
    foreach ($cache in $bytecodeCaches) {
        Assert-SafeResetTarget -Path $cache.FullName -AllowedParent $sitePackages
        Remove-Item -LiteralPath $cache.FullName -Recurse -Force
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
    param($Definition)

    $pythonLicense = Join-Path $script:CacheRoot (
        "python-" + $Definition.python.version + "-LICENSE.txt"
    )
    Get-VerifiedDownload -Uri $Definition.python.license_url `
        -Sha256 $Definition.python.license_sha256 -Destination $pythonLicense |
        Out-Null

    $command = Get-BuildPythonCommand
    $executable = $command[0]
    $prefix = @()
    if ($command.Count -gt 1) {
        $prefix = $command[1..($command.Count - 1)]
    }
    & $executable @prefix `
        (Join-Path $script:ProjectRoot "scripts\collect_third_party_licenses.py") `
        --site-packages (Join-Path $script:StageRoot "runtime\Lib\site-packages") `
        --requirements (Join-Path $script:ProjectRoot "requirements.txt") `
        --notice-template (Join-Path $script:ProjectRoot "THIRD-PARTY-NOTICES.txt") `
        --python-license $pythonLicense `
        --python-version $Definition.python.version `
        --fallback-root (Join-Path $script:ProjectRoot "packaging\third-party") `
        --output-root $script:StageRoot
    if ($LASTEXITCODE -ne 0) {
        throw "Third-party licence collection failed."
    }
}

function Write-ReleaseMetadata {
    param([string]$Version, [string]$Commit, [bool]$Dirty, $Definition)

    $lockHash = (Get-Sha256 $script:RequirementsLock).ToLowerInvariant()
    $document = [ordered]@{
        schema = 1
        product = "StreamGaffer"
        version = $Version
        architecture = $Definition.architecture
        distribution = "internal-only"
        license = "GPL-3.0-or-later"
        license_file = "LICENSE"
        third_party_notice = "THIRD-PARTY-NOTICES.txt"
        signed = $false
        source_commit = $Commit
        source_dirty = $Dirty
        python = [ordered]@{
            version = $Definition.python.version
            sha256 = $Definition.python.sha256
        }
        dependency_lock_sha256 = $lockHash
    } | ConvertTo-Json -Depth 4
    [System.IO.File]::WriteAllText(
        (Join-Path $script:StageRoot "release-manifest.json"),
        $document + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )

    $notice = @"
STREAMGAFFER INTERNAL PREVIEW

This package is unsigned internal scaffolding. It is not a community-test
release and must not be distributed. The native window, first-run walkthrough,
privacy-safe diagnostics export and complete installed new-user test are still
required before external testing.
"@
    [System.IO.File]::WriteAllText(
        (Join-Path $script:StageRoot "INTERNAL-PREVIEW.txt"),
        $notice.Trim() + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )
}

function New-DeterministicArchive {
    param([string]$Source, [string]$Destination)

    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if (Test-Path -LiteralPath $Destination -PathType Leaf) {
        Remove-Item -LiteralPath $Destination -Force
    }
    $stream = [System.IO.File]::Open($Destination, [System.IO.FileMode]::CreateNew)
    try {
        $archive = [System.IO.Compression.ZipArchive]::new(
            $stream, [System.IO.Compression.ZipArchiveMode]::Create, $false
        )
        try {
            $files = Get-ChildItem -LiteralPath $Source -File -Recurse |
                Sort-Object { $_.FullName.Substring($Source.Length) }
            $fixedTime = [DateTimeOffset]::new(2000, 1, 1, 0, 0, 0, [TimeSpan]::Zero)
            foreach ($file in $files) {
                $relative = $file.FullName.Substring($Source.Length).TrimStart("\")
                $entry = $archive.CreateEntry(
                    "StreamGaffer/" + $relative.Replace("\", "/"),
                    [System.IO.Compression.CompressionLevel]::Optimal
                )
                $entry.LastWriteTime = $fixedTime
                $input = $file.OpenRead()
                $output = $entry.Open()
                try {
                    $input.CopyTo($output)
                } finally {
                    $output.Dispose()
                    $input.Dispose()
                }
            }
        } finally {
            $archive.Dispose()
        }
    } finally {
        $stream.Dispose()
    }
}

$definition = Get-Content -LiteralPath $script:ReleaseDefinition -Raw | ConvertFrom-Json
$version = Get-OrionVersion
$firstPartyLicense = Join-Path $script:ProjectRoot "LICENSE"
Assert-FirstPartyLicensePolicy -Path $firstPartyLicense
$commit = Get-GitValue @("rev-parse", "HEAD")
$dirty = Test-ReleaseDirty
if ($dirty -and -not $AllowDirty) {
    throw "Release builds require a clean Git working tree. Use -AllowDirty only for an internal preview."
}

Reset-Directory -Path (Join-Path $script:OutputRoot "stage") `
    -AllowedParent $script:OutputRoot
New-Item -ItemType Directory -Path $script:StageRoot -Force | Out-Null
New-Item -ItemType Directory -Path $script:ArtifactRoot -Force | Out-Null
Copy-TrackedRuntimeFiles

if (-not $SourceOnly) {
    Install-PrivateRuntime $definition
    Add-ThirdPartyLicenseMaterial $definition
}
Write-ReleaseMetadata -Version $version -Commit $commit -Dirty $dirty `
    -Definition $definition

if (-not $SourceOnly) {
    $archiveName = "StreamGaffer-$version-windows-x64-internal.zip"
    $archivePath = Join-Path $script:ArtifactRoot $archiveName
    New-DeterministicArchive -Source $script:StageRoot -Destination $archivePath
    $hash = (Get-Sha256 $archivePath).ToLowerInvariant()
    [System.IO.File]::WriteAllText(
        (Join-Path $script:ArtifactRoot "SHA256SUMS.txt"),
        "$hash  $archiveName" + [Environment]::NewLine,
        [System.Text.UTF8Encoding]::new($false)
    )
}

Write-Host "StreamGaffer internal Windows release payload prepared."
Write-Host "Stage: $script:StageRoot"
if (-not $SourceOnly) {
    Write-Host "Artifacts: $script:ArtifactRoot"
}
