import json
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

fetch_ffprobe = (root / "scripts" / "fetch-ffprobe.ps1").read_text(encoding="utf-8-sig")
ffprobe_definition = json.loads(
    (root / "packaging" / "ffprobe" / "bundle.json").read_text(encoding="utf-8")
)
ffprobe_notice = (
    root / "packaging" / "ffprobe" / "THIRD-PARTY-NOTICES.txt"
).read_text(encoding="utf-8")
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
assert "ScriptFullName" in (
    root / "packaging" / "wix" / "stop-packaged-runtime.vbs"
).read_text(encoding="utf-8")
assert r"\Programs\StreamGaffer" not in (
    root / "packaging" / "wix" / "stop-packaged-runtime.vbs"
).read_text(encoding="utf-8")
assert "CinemaTrayScript" in package
assert "orion-tray.ps1" in package
assert "ORIONAPPDATAFOLDER" in package
assert 'Name="InstallFolder"' in package
assert 'Name="UserDataFolder"' in package
assert "RemoveAppFolder" in package
assert "RemoveOrionAppDataFolder" in package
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
assert "community-unsigned" in wix
assert "SmartScreen warnings expected" in wix
assert "Get-MsiLongFileNames" in wix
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
for marker in ("Assert-FileMatches", "Get-FileHash", "Definition.bytes", "Definition.sha256", "exact file allowlist", "excluded_executables", "THIRD-PARTY-NOTICES.txt", "FFPROBE-BUNDLE.json"):
    assert marker in fetch_ffprobe
assert "GNU Lesser General Public License, version 3 or later" in ffprobe_notice
assert "must accompany a distributed StreamGaffer release" in ffprobe_notice
for marker in ("FfprobeBundleDirectory", "requiredFfprobeFiles", "excluded_executables", "installed_bytes", "artifact_bytes", "ConvertTo-Json -Depth 8"):
    assert marker in wix
print("✓ WiX build records unsigned status and inspects the MSI payload")
print("✓ Installer carries only the pinned LGPL FFprobe bundle and its notices")
print()
print("✓ Community installer packaging test passed")
