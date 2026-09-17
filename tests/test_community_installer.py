from pathlib import Path


print("=" * 60)
print("COMMUNITY INSTALLER PACKAGING TEST")
print("=" * 60)
print()

root = Path(__file__).resolve().parents[1]
nuitka = (root / "scripts" / "build-nuitka-standalone.ps1").read_text(
    encoding="utf-8-sig"
)
wix = (root / "scripts" / "build-wix-installer.ps1").read_text(
    encoding="utf-8-sig"
)
package = (root / "packaging" / "wix" / "Package.wxs").read_text(
    encoding="utf-8"
)
project = (root / "packaging" / "wix" / "StreamGaffer.wixproj").read_text(
    encoding="utf-8"
)

assert "--msvc=latest" in nuitka
assert "--mingw64" not in nuitka
assert "--file-reference-choice=runtime" in nuitka
assert "--include-package=app" in nuitka
assert "--include-data-dir=app/api/templates=app/api/templates" in nuitka
assert "Initialize-MsvcEnvironment" in nuitka
assert "vcvars64.bat" in nuitka
assert "Remove-FirstPartyPythonSource" in nuitka
assert "config/settings.py" not in nuitka
assert "config/version.py" not in nuitka
assert "config/__init__.py" not in nuitka
assert "LICENSE" in nuitka

print("✓ Nuitka standalone compile uses MSVC and strips first-party .py")

assert 'Scope="perUser"' in package
assert "MainIcon.ico" in package
assert "assets\\orion.ico" in package or "assets/orion.ico" in package
assert "tray_app.exe" in package
assert "--open-dashboard" in package
assert "AllowSameVersionUpgrades" in package
assert "deliberately unsigned" in package
assert "ARPPRODUCTICON" in package
assert "LocalAppDataFolder" in package
assert "Privileged" not in package
assert 'InstallScope="perMachine"' not in package

print("✓ WiX package is per-user, unsigned, and uses the StreamGaffer icon")

assert "signed = $false" in wix
assert "community-unsigned" in wix
assert "SmartScreen warnings expected" in wix
assert "Get-MsiLongFileNames" in wix
assert "Assert-NoFirstPartyPythonInDist" in wix
assert "WixToolset.Sdk/7.0.0" in project
assert "ICE38;ICE64" in project

print("✓ WiX build records unsigned status and inspects the MSI payload")
print()
print("✓ Community installer packaging test passed")
