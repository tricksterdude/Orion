from pathlib import Path


# "Turn on Stremio/mpv detection" starts mpv_elevation_helper.exe. The 0.7.3
# installer did not contain it, so the button failed on every installed copy
# (found on the test PC, 7 October 2026). Nothing ran the packaged layout in
# a test, so this checks the build and installer definitions name it.

print("=" * 60)
print("INSTALLER INCLUDES THE MPV HELPER TEST")
print("=" * 60)
print()

root = Path(__file__).resolve().parents[1]


def text(relative):
    return (root / relative).read_text(encoding="utf-8-sig")


nuitka = text("scripts/build-nuitka-standalone.ps1")
assert 'EntryPoint "scripts/mpv_elevation_helper.py"' in nuitka
assert "mpv_elevation_helper.dist" in nuitka
assert "StreamGaffer Playback Detection Helper" in nuitka

print("✓ The Nuitka build compiles the helper under the name Windows will show")

wix_script = text("scripts/build-wix-installer.ps1")
assert '"mpv_elevation_helper.dist"' in wix_script
assert "MpvHelperDistDir" in wix_script
assert 'msiFiles -notcontains "mpv_elevation_helper.exe"' in wix_script

print("✓ The installer build refuses to finish if the helper is missing from the MSI")

assert "MpvHelperDistDir" in text("packaging/wix/StreamGaffer.wixproj")
package = text("packaging/wix/Package.wxs")
assert 'Name="mpv_elevation_helper"' in package
assert 'ComponentGroupRef Id="MpvHelperFiles"' in package
assert "$(var.MpvHelperDistDir)" in package

print("✓ The package definition installs the helper folder")

# The folder the code looks in is the folder the installer creates.
from app.mpv_privilege_bridge import HELPER_EXECUTABLE_NAME, HELPER_FOLDER_NAME

assert HELPER_FOLDER_NAME == "mpv_elevation_helper"
assert HELPER_EXECUTABLE_NAME == "mpv_elevation_helper.exe"

print("✓ The folder and file name the app looks for match what is installed")
print()
print("✓ Installer includes the mpv helper test passed")
