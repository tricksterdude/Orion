param(
    [switch]$VerifyOnly,
    [string]$PythonPath = ""
)

$ErrorActionPreference = "Stop"
Set-StrictMode -Version 2.0

$script:ProjectRoot = [System.IO.Path]::GetFullPath((Join-Path $PSScriptRoot ".."))
$script:BuildRoot = Join-Path $script:ProjectRoot "build\nuitka-build"
$script:CacheRoot = Join-Path $script:ProjectRoot "build\nuitka-lock-wheels"
$script:ReleaseDefinitionPath = Join-Path $script:ProjectRoot "packaging\windows\release.json"
$script:ReleaseDefinition = Get-Content -LiteralPath $script:ReleaseDefinitionPath -Raw |
    ConvertFrom-Json
$script:BuildDefinition = $script:ReleaseDefinition.nuitka_build
$script:LockPath = Join-Path (
    Split-Path -Parent $script:ReleaseDefinitionPath
) $script:BuildDefinition.requirements_lock
$script:PythonInstallRoot = Join-Path $script:BuildRoot (
    "python-" + $script:BuildDefinition.python_version
)
$script:DefaultPython = Join-Path $script:BuildRoot "venv\Scripts\python.exe"
$script:SelectedPython = if ([string]::IsNullOrWhiteSpace($PythonPath)) {
    $script:DefaultPython
} else {
    [System.IO.Path]::GetFullPath($PythonPath)
}

function Assert-UnderBuildRoot {
    param([string]$Path)

    $full = [System.IO.Path]::GetFullPath($Path)
    $allowed = [System.IO.Path]::GetFullPath(
        (Join-Path $script:ProjectRoot "build")
    ).TrimEnd("\") + "\"
    if (-not $full.StartsWith(
        $allowed,
        [System.StringComparison]::OrdinalIgnoreCase
    )) {
        throw "The isolated build environment must stay under $allowed : $full"
    }
}

function Invoke-CheckedPython {
    param(
        [string]$Executable,
        [string[]]$Arguments
    )

    & $Executable @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "Python command failed: $($Arguments -join ' ')"
    }
}

function Get-LockedPackages {
    $packages = [ordered]@{}
    $current = ""
    foreach ($line in Get-Content -LiteralPath $script:LockPath) {
        if ($line -match '^([A-Za-z0-9_.-]+)==([^\s\\]+)') {
            $current = $matches[1]
            $packages[$current] = [ordered]@{
                version = $matches[2]
                sha256 = ""
            }
        } elseif ($current -and $line -match '--hash=sha256:([0-9a-f]{64})') {
            $packages[$current].sha256 = $matches[1]
            $current = ""
        }
    }
    foreach ($name in $packages.Keys) {
        if ([string]::IsNullOrWhiteSpace($packages[$name].sha256)) {
            throw "Missing SHA-256 for $name in $script:LockPath."
        }
    }
    return $packages
}

function Get-CachedLockedFile {
    param(
        [string]$PackageName,
        [System.Collections.IDictionary]$Packages
    )

    $expected = $Packages[$PackageName].sha256
    foreach ($file in Get-ChildItem -LiteralPath $script:CacheRoot -File) {
        $actual = (Get-FileHash -LiteralPath $file.FullName -Algorithm SHA256).
            Hash.ToLowerInvariant()
        if ($actual -eq $expected) {
            return $file.FullName
        }
    }
    throw "The verified $PackageName package was not downloaded to $script:CacheRoot."
}

function Get-RegisteredBuildPython {
    $registryPaths = @(
        "HKCU:\Software\Python\PythonCore\3.12\InstallPath",
        "HKLM:\Software\Python\PythonCore\3.12\InstallPath",
        "HKLM:\Software\WOW6432Node\Python\PythonCore\3.12\InstallPath"
    )
    foreach ($registryPath in $registryPaths) {
        if (-not (Test-Path -LiteralPath $registryPath)) {
            continue
        }
        $key = Get-Item -LiteralPath $registryPath
        $registeredRoot = [string]$key.GetValue("")
        $registeredPython = Join-Path $registeredRoot "python.exe"
        if (-not (Test-Path -LiteralPath $registeredPython -PathType Leaf)) {
            continue
        }
        $version = (& $registeredPython -c "import platform; print(platform.python_version())").Trim()
        if ($LASTEXITCODE -ne 0 -or
            $version -ne $script:BuildDefinition.python_version) {
            throw (
                "Python 3.12 is already registered at $registeredRoot, but it is " +
                "$version instead of $($script:BuildDefinition.python_version). " +
                "Prepare the build under a clean dedicated Windows account; the " +
                "official installer must not upgrade an existing Python in place."
            )
        }
        $signature = Get-AuthenticodeSignature -FilePath $registeredPython
        if ($signature.Status -ne "Valid" -or
            $signature.SignerCertificate.Subject -notmatch "Python Software Foundation") {
            throw "Registered Python $registeredPython is not validly signed by the Python Software Foundation."
        }
        return $registeredPython
    }
    return $null
}

function Copy-CleanPythonRuntime {
    param(
        [string]$SourcePython,
        [string]$Destination
    )

    if (Test-Path -LiteralPath $Destination) {
        throw "Refusing to copy over an incomplete build runtime: $Destination"
    }
    $sourceRoot = Split-Path -Parent $SourcePython
    New-Item -ItemType Directory -Path $Destination | Out-Null
    $excludedTopLevel = @("Doc", "Scripts", "tcl", "Tools", "__pycache__")
    foreach ($item in Get-ChildItem -LiteralPath $sourceRoot -Force) {
        if ($item.Name -in $excludedTopLevel) {
            continue
        }
        if ($item.Name -ieq "Lib") {
            $destinationLib = Join-Path $Destination "Lib"
            New-Item -ItemType Directory -Path $destinationLib | Out-Null
            foreach ($libItem in Get-ChildItem -LiteralPath $item.FullName -Force) {
                if ($libItem.Name -in @("site-packages", "test", "__pycache__")) {
                    continue
                }
                Copy-Item -LiteralPath $libItem.FullName -Destination $destinationLib -Recurse
            }
            continue
        }
        Copy-Item -LiteralPath $item.FullName -Destination $Destination -Recurse
    }
}

function Assert-PinnedBuildEnvironment {
    param([string]$Executable)

    if (-not (Test-Path -LiteralPath $Executable -PathType Leaf)) {
        throw "The isolated build Python is missing: $Executable. Run this script without -VerifyOnly."
    }
    Assert-UnderBuildRoot -Path $Executable

    $pythonVersion = (& $Executable -c "import platform; print(platform.python_version())").Trim()
    if ($LASTEXITCODE -ne 0 -or
        $pythonVersion -ne $script:BuildDefinition.python_version) {
        throw "Expected Python $($script:BuildDefinition.python_version), found $pythonVersion."
    }

    $packages = Get-LockedPackages
    $installedJson = & $Executable -m pip list --disable-pip-version-check --format=json
    if ($LASTEXITCODE -ne 0) {
        throw "Could not inspect the isolated build environment."
    }
    $installed = @{}
    foreach ($item in ($installedJson | ConvertFrom-Json)) {
        $normalised = $item.name.ToLowerInvariant().Replace("_", "-").Replace(".", "-")
        $installed[$normalised] = $item.version
    }
    $mismatches = New-Object System.Collections.Generic.List[string]
    foreach ($name in $packages.Keys) {
        $normalised = $name.ToLowerInvariant().Replace("_", "-").Replace(".", "-")
        $actual = $installed[$normalised]
        $expected = $packages[$name].version
        if ($actual -ne $expected) {
            $found = if ($actual) { $actual } else { "missing" }
            $mismatches.Add("$name : expected $expected, found $found")
        }
    }
    if ($mismatches.Count -gt 0) {
        throw (
            "The isolated build environment does not match $script:LockPath : " +
            ($mismatches -join "; ")
        )
    }

    # Windows PowerShell 5.1 treats a native command's stderr as a
    # terminating error under "Stop" even with 2>$null, so relax it for
    # this one call.
    $previousPreference = $ErrorActionPreference
    $ErrorActionPreference = "Continue"
    try {
        $nuitkaOutput = @(& $Executable -m nuitka --version 2>$null)
        $nuitkaExitCode = $LASTEXITCODE
    }
    finally {
        $ErrorActionPreference = $previousPreference
    }
    $nuitkaVersion = ([string]$nuitkaOutput[0]).Trim()
    if ($nuitkaExitCode -ne 0 -or
        $nuitkaVersion -ne $script:BuildDefinition.nuitka_version) {
        throw "Expected Nuitka $($script:BuildDefinition.nuitka_version), found $nuitkaVersion."
    }

    Write-Host "Verified isolated Nuitka build environment:"
    Write-Host "  Python: $pythonVersion"
    Write-Host "  Nuitka: $nuitkaVersion"
    Write-Host "  Lock: $script:LockPath"
}

Assert-UnderBuildRoot -Path $script:BuildRoot
Assert-UnderBuildRoot -Path $script:CacheRoot
Assert-UnderBuildRoot -Path $script:SelectedPython

if ($VerifyOnly) {
    Assert-PinnedBuildEnvironment -Executable $script:SelectedPython
    return
}

New-Item -ItemType Directory -Path $script:BuildRoot -Force | Out-Null
New-Item -ItemType Directory -Path $script:CacheRoot -Force | Out-Null

$installerPath = Join-Path $script:CacheRoot $script:BuildDefinition.python_installer
if (-not (Test-Path -LiteralPath $installerPath -PathType Leaf)) {
    Write-Host "Downloading the pinned Python build runtime..."
    Invoke-WebRequest -Uri $script:BuildDefinition.python_url -OutFile $installerPath
}
$installerFile = Get-Item -LiteralPath $installerPath
if ($installerFile.Length -ne $script:BuildDefinition.python_size) {
    throw "Python installer size mismatch: expected $($script:BuildDefinition.python_size), found $($installerFile.Length)."
}
$installerHash = (Get-FileHash -LiteralPath $installerPath -Algorithm SHA256).
    Hash.ToLowerInvariant()
if ($installerHash -ne $script:BuildDefinition.python_sha256) {
    throw "Python installer SHA-256 mismatch: $installerHash"
}

$basePython = Join-Path $script:PythonInstallRoot "python.exe"
if (-not (Test-Path -LiteralPath $basePython -PathType Leaf)) {
    $registeredPython = Get-RegisteredBuildPython
    if ($registeredPython) {
        Write-Host "Copying the exact signed Python runtime into the ignored build directory..."
        Copy-CleanPythonRuntime -SourcePython $registeredPython -Destination $script:PythonInstallRoot
    } else {
        Write-Host "Installing Python only inside the ignored build directory..."
        $installerArguments = @(
            "/quiet",
            "InstallAllUsers=0",
            "TargetDir=$script:PythonInstallRoot",
            "Include_launcher=0",
            "InstallLauncherAllUsers=0",
            "AssociateFiles=0",
            "PrependPath=0",
            "AppendPath=0",
            "Shortcuts=0",
            "Include_doc=0",
            "Include_debug=0",
            "Include_dev=1",
            "Include_exe=1",
            "Include_lib=1",
            "Include_pip=1",
            "Include_symbols=0",
            "Include_tcltk=0",
            "Include_test=0",
            "Include_tools=0",
            "CompileAll=0"
        )
        $process = Start-Process -FilePath $installerPath -ArgumentList $installerArguments -Wait -PassThru
        if ($process.ExitCode -ne 0) {
            throw "The isolated Python installer exited with code $($process.ExitCode)."
        }
    }
}

if (-not (Test-Path -LiteralPath $basePython -PathType Leaf)) {
    throw (
        "The verified installer returned without creating $basePython. " +
        "Use a clean dedicated Windows account with no registered Python 3.12."
    )
}

$baseVersion = (& $basePython -c "import platform; print(platform.python_version())").Trim()
if ($LASTEXITCODE -ne 0 -or
    $baseVersion -ne $script:BuildDefinition.python_version) {
    throw "Expected base Python $($script:BuildDefinition.python_version), found $baseVersion."
}

if (-not (Test-Path -LiteralPath $script:DefaultPython -PathType Leaf)) {
    $venvRoot = Split-Path -Parent (Split-Path -Parent $script:DefaultPython)
    Invoke-CheckedPython -Executable $basePython -Arguments @("-m", "venv", $venvRoot)
}

$packages = Get-LockedPackages
Write-Host "Downloading exact hash-locked build packages..."
Invoke-CheckedPython -Executable $script:DefaultPython -Arguments @(
    "-m", "pip", "download",
    "--disable-pip-version-check",
    "--no-deps",
    "--only-binary=:all:",
    "--dest", $script:CacheRoot,
    "setuptools==$($packages['setuptools'].version)",
    "wheel==$($packages['wheel'].version)"
)

$setuptoolsFile = Get-CachedLockedFile -PackageName "setuptools" -Packages $packages
$wheelFile = Get-CachedLockedFile -PackageName "wheel" -Packages $packages
Invoke-CheckedPython -Executable $script:DefaultPython -Arguments @(
    "-m", "pip", "install",
    "--disable-pip-version-check",
    "--no-deps",
    $setuptoolsFile,
    $wheelFile
)

Invoke-CheckedPython -Executable $script:DefaultPython -Arguments @(
    "-m", "pip", "download",
    "--disable-pip-version-check",
    "--no-deps",
    "--no-build-isolation",
    "--require-hashes",
    "--dest", $script:CacheRoot,
    "--requirement", $script:LockPath
)
Invoke-CheckedPython -Executable $script:DefaultPython -Arguments @(
    "-m", "pip", "install",
    "--disable-pip-version-check",
    "--no-index",
    "--find-links", $script:CacheRoot,
    "--no-build-isolation",
    "--require-hashes",
    "--requirement", $script:LockPath
)

Assert-PinnedBuildEnvironment -Executable $script:DefaultPython
Write-Host "Pinned Nuitka build environment is ready at $script:BuildRoot"
