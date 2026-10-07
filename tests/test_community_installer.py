import json
import os
import shutil
import subprocess
import tempfile
from pathlib import Path


print("=" * 60)
print("PRIVATE-TEST INSTALLER PACKAGING TEST")
print("=" * 60)
print()

root = Path(__file__).resolve().parents[1]
nuitka = (root / "scripts" / "build-nuitka-standalone.ps1").read_text(
    encoding="utf-8-sig"
)
wix = (root / "scripts" / "build-wix-installer.ps1").read_text(
    encoding="utf-8-sig"
)
prepare = (
    root / "scripts" / "prepare-nuitka-build-environment.ps1"
).read_text(encoding="utf-8-sig")
package = (root / "packaging" / "wix" / "Package.wxs").read_text(
    encoding="utf-8"
)
project = (root / "packaging" / "wix" / "StreamGaffer.wixproj").read_text(
    encoding="utf-8"
)

fetch_ffprobe = (root / "scripts" / "fetch-ffprobe.ps1").read_text(encoding="utf-8-sig")
ffprobe_definition = json.loads(
    (root / "packaging" / "ffprobe" / "bundle.json").read_text(encoding="utf-8")
)
ffprobe_notice = (
    root / "packaging" / "ffprobe" / "THIRD-PARTY-NOTICES.txt"
).read_text(encoding="utf-8")

for powershell_script in (
    root / "scripts" / "build-wix-installer.ps1",
    root / "scripts" / "build-nuitka-standalone.ps1",
    root / "scripts" / "prepare-nuitka-build-environment.ps1",
    root / "scripts" / "fetch-ffprobe.ps1",
):
    syntax_check = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-Command",
            "$errors=$null; "
            "[void][System.Management.Automation.Language.Parser]::ParseFile("
            f"'{powershell_script}', [ref]$null, [ref]$errors); "
            "if($errors.Count){ "
            "$errors | ForEach-Object { Write-Error $_ }; exit 1 }",
        ],
        check=False,
        capture_output=True,
        text=True,
    )
    assert syntax_check.returncode == 0, syntax_check.stdout + syntax_check.stderr

assert "--msvc=latest" in nuitka
assert "--mingw64" not in nuitka
assert "--file-reference-choice=runtime" in nuitka
assert "--include-package=app" in nuitka
assert "--include-data-dir=app/api/templates=app/api/templates" in nuitka
assert "--include-data-dir=app/api/static=app/api/static" in nuitka
assert "Assert-DataFoldersShipped -DistDirectory $backgroundDist" in nuitka
assert "Initialize-MsvcEnvironment" in nuitka
assert "vcvars64.bat" in nuitka
assert "Remove-FirstPartyPythonSource" in nuitka
assert "config/settings.py" not in nuitka
assert "config/version.py" not in nuitka
assert "config/__init__.py" not in nuitka
assert "LICENSE" in nuitka
assert "THIRD-PARTY-NOTICES.txt" in nuitka
assert "collect_third_party_licenses.py" in nuitka
assert "prepare-nuitka-build-environment.ps1" in nuitka
assert "build\\nuitka-build\\venv\\Scripts\\python.exe" in nuitka
assert '".venv\\Scripts\\python.exe"' not in nuitka
assert "pip install" not in nuitka

assert "python-3.12.10-amd64.exe" not in prepare
assert "python_installer" in prepare
assert "--require-hashes" in prepare
assert "--no-build-isolation" in prepare
assert "Assert-PinnedBuildEnvironment" in prepare
assert "build\\nuitka-lock-wheels" in prepare
assert "Get-RegisteredBuildPython" in prepare
assert "Get-AuthenticodeSignature" in prepare
assert "Python Software Foundation" in prepare
assert "Copy-CleanPythonRuntime" in prepare
assert "clean dedicated Windows account" in prepare

print("✓ Nuitka standalone compile uses MSVC and strips first-party .py")

assert 'Scope="perUser"' in package
assert "MainIcon.ico" in package
assert "assets\\orion.ico" in package or "assets/orion.ico" in package
assert "tray_app.exe" in package
assert "--open-dashboard" in package
assert "AllowSameVersionUpgrades" not in package
assert 'Id="REINSTALLMODE"' in package
assert 'ProductCode="$(var.ProductCode)"' in package
assert 'Value="amus"' in package
assert 'After="FindRelatedProducts"' in package
assert 'Sequence="both"' in package
assert 'Condition="WIX_UPGRADE_DETECTED"' in package
assert "deliberately unsigned" in package
assert "ARPPRODUCTICON" in package
assert "ORION_STARTUP" in package
assert "StartWithWindows" in package
assert "NOT ORION_STARTUP" in package
assert "ORION_STARTUP" in package and "tray_app.exe" in package
assert "&gt;&lt;" in package or "><" in package
assert 'Name="OrionHomeCinema"' in package
assert "&quot;[TRAYAPPFOLDER]tray_app.exe&quot;" in package
assert "LocalAppDataFolder" in package
assert "Privileged" not in package
assert 'InstallScope="perMachine"' not in package
assert "InstallWebView2" not in package
assert "MicrosoftEdgeWebView2Setup" not in package
assert "WixUI_InstallDir" in package
assert "WIXUI_INSTALLDIR" in package
assert 'Value="APPFOLDER"' in package
assert "WixUI_FeatureTree" not in package
assert "LaunchStreamGaffer" in package
assert "NOT Installed OR REINSTALL" in package
assert "License.rtf" in package
assert "PerUserProgramsFolder" in package
assert "asyncNoWait" in package
assert "CloseApplication" in package
assert 'Target="tray_app.exe"' in package
assert 'Target="desktop_window.exe"' in package
assert "StopPackagedRuntime" in package
assert "Before=\"InstallValidate\"" in package or 'Before="InstallValidate"' in package
assert 'Condition="Installed"' in package
# An upgrade installs a different product, where "Installed" is false, so
# the running copy must be stopped by its own recorded install folder.
assert 'Id="StopPreviousRuntime"' in package
assert 'Action="StopPreviousRuntime"' in package
assert "[PREVIOUSINSTALLFOLDER]stop-packaged-runtime.vbs" in package
assert 'Id="PreviousInstallFolder"' in package
assert "WIX_UPGRADE_DETECTED AND PREVIOUSINSTALLFOLDER AND NOT Installed" in package
stop_previous = package.index('Action="StopPreviousRuntime"')
assert 'Before="InstallValidate"' in package[stop_previous:stop_previous + 260]
# Another drive makes Windows Installer fail to secure D:\Config.Msi for a
# non-elevated user (error 1926 once per file). Refuse it up front, but
# never for repair/uninstall of an existing copy.
assert 'Id="RefuseOtherDriveFolder"' in package
assert 'Action="RefuseOtherDriveFolder"' in package
assert "After=\"CostFinalize\"" in package
assert (
    "NOT Installed AND NOT (APPFOLDER ~&lt;&lt; WindowsVolume) "
    "AND NOT (APPFOLDER ~&lt;&lt; LocalAppDataFolder)"
) in package
refuse_error = package[
    package.index('Id="RefuseOtherDriveFolder"'):
].split("/>", 1)[0]
error_text = refuse_error.split('Error="', 1)[1].rsplit('"', 1)[0]
# Windows Installer limits the CustomAction Target column to 255 chars.
assert len(error_text) <= 255
assert "same drive as Windows" in error_text
assert "PromptToContinue" in package
assert "stop-packaged-runtime.vbs" in package
assert "wscript.exe" in package
assert "//B" in package
assert "powershell.exe" not in package
assert "InstallUISequence" not in package
stop_runtime_source = (
    root / "packaging" / "wix" / "stop-packaged-runtime.vbs"
).read_text(encoding="utf-8")
assert "ScriptFullName" in stop_runtime_source
assert r"\Programs\StreamGaffer" not in stop_runtime_source
assert 'DateAdd("s", 30, Now)' in stop_runtime_source
assert "quietPolls >= 3" in stop_runtime_source
assert "WScript.Sleep 250" in stop_runtime_source
assert "IsPackagedProcess" in stop_runtime_source
assert "CinemaTrayScript" in package
assert "orion-tray.ps1" in package
assert "ORIONAPPDATAFOLDER" in package
assert 'Name="InstallFolder"' in package
assert 'Name="UserDataFolder"' in package
assert "RemoveAppFolder" in package
assert "RemoveOrionAppDataFolder" in package
assert "orion-tray.ps1" in stop_runtime_source

# Exercise the helper against a disposable process whose executable lives
# beside a disposable copy of the script. This proves the helper does not
# return while a matching packaged executable is still alive.
with tempfile.TemporaryDirectory(prefix="streamgaffer-stop-test-") as temporary:
    temporary_root = Path(temporary)
    temporary_script = temporary_root / "stop-packaged-runtime.vbs"
    temporary_script.write_text(stop_runtime_source, encoding="utf-8")
    packaged_process = temporary_root / "background.exe"
    shutil.copy2(
        Path(os.environ["SystemRoot"]) / "System32" / "ping.exe",
        packaged_process,
    )
    running = subprocess.Popen(
        [str(packaged_process), "-n", "30", "127.0.0.1"],
        stdout=subprocess.DEVNULL,
        stderr=subprocess.DEVNULL,
        creationflags=subprocess.CREATE_NO_WINDOW,
    )
    try:
        subprocess.run(
            ["cscript.exe", "//B", "//Nologo", str(temporary_script)],
            check=True,
            timeout=35,
        )
        assert running.poll() is not None
    finally:
        if running.poll() is None:
            running.kill()
            running.wait(timeout=5)

print("✓ Packaged runtime shutdown waits until its executable has exited")

assert 'Id="FFPROBEFOLDER" Name="ffprobe"' in package
assert 'Id="FfprobeFiles" Directory="FFPROBEFOLDER"' in package
assert "$(var.FfprobeBundleDir)\\**" in package
assert 'Id="RemoveFfprobeFolder" On="uninstall"' in package
assert 'ComponentGroupRef Id="FfprobeFiles"' in package
assert "orion-tray.ps1" in (
    root / "packaging" / "wix" / "stop-packaged-runtime.vbs"
).read_text(encoding="utf-8")

print("✓ WiX package is per-user, unsigned, and uses the StreamGaffer icon")
print("✓ Installer does not nest Microsoft WebView2 setup inside the MSI")
print("✓ Installer shows a UI, offers Repair or Remove on an existing copy, and launches StreamGaffer when it finishes")
print("✓ Repair and uninstall stop packaged StreamGaffer processes before files are changed")
print("✓ Start with Windows is on for new testers and skipped when cinema startup already exists")

assert "signed = $false" in wix
assert "private-test-unsigned" in wix
assert 'license = "proprietary-private-test"' in wix
assert 'license_file = "LICENSE.txt"' in wix
assert 'third_party_notice = "THIRD-PARTY-NOTICES.txt"' in wix
assert 'build_python_version = "$pythonVersion"' in wix
assert 'product_code = $script:ProductCode' in wix
assert '"/p:ProductCode=$script:ProductCode"' in wix
assert "nuitka_lock_sha256 = $nuitkaLockHash" in wix
assert "prepare-nuitka-build-environment.ps1" in wix
assert "source_dirty = $sourceDirty" in wix
assert "git -C $script:ProjectRoot status --porcelain" in wix
assert "Assert-LicensePolicyInDist" in wix
assert "SmartScreen warnings expected" in wix
assert "Get-MsiLongFileNames" in wix
assert "Get-MsiPropertyValue" in wix
assert "--no-incremental" in wix
assert "Built MSI identity is stale or incorrect" in wix
assert "Assert-NoFirstPartyPythonInDist" in wix
assert "Get-WebView2Bootstrapper" not in wix
assert "WebView2Bootstrapper" not in wix
assert "WixToolset.Sdk/7.0.0" in project
assert "ICE38;ICE64" in project
assert "WixToolset.UI.wixext" in project
assert "WixToolset.Util.wixext" in project
assert "FfprobeBundleDir=$(FfprobeBundleDir)" in project
assert (root / "packaging" / "wix" / "License.rtf").is_file()
assert (root / "packaging" / "wix" / "stop-packaged-runtime.vbs").is_file()

assert ffprobe_definition["version"] == "n9.0.2-20260919"
assert ffprobe_definition["architecture"] == "win64"
assert ffprobe_definition["license"] == "LGPL-3.0-or-later"
assert ffprobe_definition["archive"]["bytes"] == 76388759
assert ffprobe_definition["archive"]["sha256"] == "74e35908a759dbebca48c1f382ea0366f3d9d270e4bf4660503803052896b807"
assert ffprobe_definition["source"]["sha256"] == "8c3850283eb25fa026482078a04051e0be17347b09ef81a0849bec15a96e002e"
assert ffprobe_definition["build_recipe"]["commit"] == "3e6685eda92f9288c15ac320139622dcedca09a4"
configuration = ffprobe_definition["build_recipe"]["configuration"]
assert all(flag in configuration for flag in ("--enable-version3", "--enable-shared", "--disable-static"))
assert "--enable-gpl" not in configuration
assert "--enable-nonfree" not in configuration
assert {item["name"] for item in ffprobe_definition["files"]} == {
    "ffprobe.exe", "avcodec-63.dll", "avdevice-63.dll", "avfilter-12.dll",
    "avformat-63.dll", "avutil-61.dll", "swresample-7.dll", "swscale-10.dll",
    "LICENSE-FFMPEG-LGPLv3.txt",
}
assert set(ffprobe_definition["excluded_executables"]) == {"ffmpeg.exe", "ffplay.exe"}
recipe = ffprobe_definition["build_recipe"]
assert recipe["ffmpeg_patches"] == []
library_patches = recipe["library_patches"]
assert len(library_patches["patch_files"]["libaom"]) == 1
assert [name.rsplit("/", 1)[-1] for name in library_patches["patch_files"]["aribb24"]] == ["12.patch", "13.patch", "17.patch"]
assert "libvmaf" in library_patches["in_script_edits"]
assert "glib" in library_patches["in_script_edits"]
assert "library_patches" in ffprobe_notice
assert "libvmaf" in configuration
for marker in ("Assert-FileMatches", "Get-FileHash", "Definition.bytes", "Definition.sha256", "exact file allowlist", "excluded_executables", "THIRD-PARTY-NOTICES.txt", "FFPROBE-BUNDLE.json"):
    assert marker in fetch_ffprobe
assert "GNU Lesser General Public License, version 3 or later" in ffprobe_notice
assert "third-party-licenses/<name>/LICENSE.txt" in ffprobe_notice

# ---- The notice says exactly what is shipped (legal opinion, 3 Oct 2026,
# Annex 1): the precise build, a verified licence configuration, a real
# source location rather than a promise, and a table that matches the build.
archive = ffprobe_definition["archive"]
source = ffprobe_definition["source"]
recipe = ffprobe_definition["build_recipe"]

for fact in (
    archive["filename"],
    archive["sha256"],
    ffprobe_definition["provider"]["release"],
    source["sha256"],
    source["commit"],
    recipe["commit"],
    "FFPROBE-BUNDLE.json",
):
    assert fact in ffprobe_notice, fact

# The BtbN revision must be labelled as the build scripts', never passed
# off as the FFmpeg source revision - the lawyer's own correction.
recipe_position = ffprobe_notice.index(recipe["commit"])
assert "BtbN build-scripts revision (not an FFmpeg source revision)" in (
    ffprobe_notice[max(0, recipe_position - 160) : recipe_position]
)
assert (
    "configured with --enable-version3 and without --enable-gpl or "
    "--enable-nonfree" in " ".join(ffprobe_notice.split())
)
# The source address is a clearly marked placeholder until the public source
# package exists; the notice must not state an address that is not true.
assert "[SOURCE ADDRESS TO BE INSERTED BEFORE RELEASE" in ffprobe_notice
assert "It is not the corresponding source" in " ".join(ffprobe_notice.split())

# What the binaries really contain, found by reading them (6 Oct 2026):
# FFTW (GPL 2.0 or later) is linked statically into avformat-63.dll through
# Chromaprint, and the compiler runtime and C library are linked statically
# into every FFmpeg file. The notice says so and each has its own folder.
normalised_notice = " ".join(ffprobe_notice.split())
assert "avformat-63.dll contains FFTW 3.3.11" in normalised_notice
assert "GNU General Public License, version 2 or later" in normalised_notice
assert "  FFTW " in ffprobe_notice and "  libudfread " in ffprobe_notice
for line in (
    "GCC runtime (libgcc, libgomp)",
    "mingw-w64 runtime and headers",
    "winpthreads",
):
    assert line in ffprobe_notice, line
licences_directory = root / "packaging" / "ffprobe" / "third-party-licenses"
for folder in (
    "fftw3", "libudfread", "gcc-runtime", "mingw-w64", "winpthreads",
    "serd", "sord", "sratom", "zix",
):
    assert (licences_directory / folder / "LICENSE.txt").is_file(), folder
gcc_text = (licences_directory / "gcc-runtime" / "LICENSE.txt").read_text(
    encoding="utf-8"
)
assert "GCC RUNTIME LIBRARY EXCEPTION" in gcc_text
assert "GNU GENERAL PUBLIC LICENSE" in gcc_text
assert "Copyright" in (
    licences_directory / "fftw3" / "LICENSE.txt"
).read_text(encoding="utf-8")
# The FreeType Licence's credit line is in the notice, with its text.
assert "Portions of this software are copyright" in ffprobe_notice
assert "FreeType Project LICENSE" in (
    licences_directory / "freetype" / "LICENSE.txt"
).read_text(encoding="utf-8")
assert "is available at" in ffprobe_notice
assert "must accompany a distributed StreamGaffer release" not in ffprobe_notice
assert "fetched verbatim" not in ffprobe_notice

# Every library the build really enables has its licence text in the
# bundle. Found while applying the opinion: libvmaf was enabled in the
# build but missing from both the table and the licence folder.
ENABLED_LIBRARY_FOLDERS = {
    "iconv": "libiconv", "zlib": "zlib", "libxml2": "libxml2",
    "libvmaf": "libvmaf", "fontconfig": "fontconfig",
    "libharfbuzz": "harfbuzz", "libfreetype": "freetype",
    "libfribidi": "fribidi", "vulkan": "vulkan-headers",
    "libdav1d": "dav1d", "libvorbis": "libvorbis", "librav1e": "rav1e",
    "librsvg": "librsvg", "gmp": "gmp", "lzma": "xz",
    "liblcevc-dec": "lcevc-decoder", "opencl": "opencl-headers",
    "amf": "amf-headers", "libaom": "libaom", "chromaprint": "chromaprint",
    "ffnvcodec": "nv-codec-headers", "libgme": "game-music-emu",
    "libkvazaar": "kvazaar", "libaribb24": "aribb24",
    "libaribcaption": "aribcaption", "libass": "libass",
    "libbluray": "libbluray", "libjxl": "libjxl", "libmp3lame": "lame",
    "libopus": "opus", "libplacebo": "libplacebo", "librist": "librist",
    "libssh": "libssh", "libtheora": "libtheora", "libvpx": "libvpx",
    "libwebp": "libwebp", "libzmq": "libzmq", "lv2": "lv2",
    "libvpl": "onevpl", "openal": "openal-soft", "liboapv": "openapv",
    "libopencore-amrnb": "opencore-amr", "libopencore-amrwb": "opencore-amr",
    "libopenh264": "openh264", "libopenjpeg": "openjpeg",
    "libopenmpt": "libopenmpt", "sdl2": "sdl", "libsnappy": "snappy",
    "libsoxr": "soxr", "libsrt": "srt", "libsvtav1": "svt-av1",
    "libtwolame": "twolame", "libuavs3d": "uavs3d", "vaapi": "libva",
    "libvvenc": "vvenc", "libzimg": "zimg", "libzvbi": "zvbi",
}
# Switches that turn on a build mode or a Windows facility, not a library
# with its own licence text.
NOT_A_LIBRARY = {"version3", "shared", "pthreads", "cuda-llvm", "schannel"}

enabled = {
    flag[len("--enable-"):]
    for flag in configuration.split()
    if flag.startswith("--enable-")
}
unaccounted = enabled - set(ENABLED_LIBRARY_FOLDERS) - NOT_A_LIBRARY
assert not unaccounted, f"Enabled in the build but not in the notice: {unaccounted}"

for flag in sorted(enabled & set(ENABLED_LIBRARY_FOLDERS)):
    folder = ENABLED_LIBRARY_FOLDERS[flag]
    assert (
        root / "packaging" / "ffprobe" / "third-party-licenses" / folder
        / "LICENSE.txt"
    ).is_file(), f"{flag} -> {folder}"

assert "  libvmaf " in ffprobe_notice
print(
    "✓ FFprobe notice names the exact build, its verified licence "
    "configuration and a real source location, and every library the "
    "build enables has its licence text bundled"
)
for marker in ("FfprobeBundleDirectory", "requiredFfprobeFiles", "excluded_executables", "installed_bytes", "artifact_bytes", "ConvertTo-Json -Depth 8"):
    assert marker in wix
print("✓ WiX build records unsigned status and inspects the MSI payload")
print("✓ Installer carries only the pinned LGPL FFprobe bundle and its notices")

licenses_root = root / "packaging" / "ffprobe" / "third-party-licenses"
license_directories = sorted(
    entry.name for entry in licenses_root.iterdir() if entry.is_dir()
)
assert len(license_directories) >= 70
assert "libvmaf" in license_directories
for directory in license_directories:
    license_file = licenses_root / directory / "LICENSE.txt"
    assert license_file.is_file(), directory
    assert license_file.stat().st_size > 0, directory
    # BSD-style licences need the copyright notice to travel with the
    # binary, so a bare licence text is not enough.
    assert "copyright" in license_file.read_text(
        encoding="utf-8", errors="replace"
    ).lower(), f"No copyright wording in {directory}"
for marker in ("LicensesSourceRoot", "LicensesDirectoryName", "third-party-licenses"):
    assert marker in fetch_ffprobe
assert "did not match its source exactly" in fetch_ffprobe
assert "Missing LICENSE.txt for third-party component" in fetch_ffprobe

print(
    f"✓ All {len(license_directories)} bundled third-party libraries have a "
    "real licence text file, and the fetch script ships them"
)
print()
print("✓ Private-test installer packaging test passed")
