import json
import os
import struct
import subprocess
from pathlib import Path


print("=" * 60)
print("WINDOWS INSTALLER FOUNDATION TEST")
print("=" * 60)
print()

root = Path(__file__).resolve().parents[1]
script = root / "scripts" / "orion-setup.ps1"
launcher = root / "scripts" / "orion-launch.vbs"
install = root / "install-orion.cmd"
repair = root / "repair-orion.cmd"
uninstall = root / "uninstall-orion.cmd"
icon = root / "assets" / "orion.ico"
icon_master = root / "assets" / "orion-icon.png"

assert script.is_file()
assert launcher.is_file()
assert install.is_file()
assert repair.is_file()
assert uninstall.is_file()
assert icon.is_file()
assert icon_master.is_file()

header = icon.read_bytes()[:6]
reserved, image_type, image_count = struct.unpack("<HHH", header)
assert reserved == 0
assert image_type == 1
assert image_count >= 8
assert icon_master.read_bytes().startswith(b"\x89PNG\r\n\x1a\n")

before = {
    path: path.stat().st_mtime_ns
    for path in (script, launcher, install, repair, uninstall)
}
result = subprocess.run(
    [
        "powershell.exe",
        "-NoProfile",
        "-ExecutionPolicy",
        "Bypass",
        "-File",
        str(script),
        "-Action",
        "Check",
        "-Json",
    ],
    cwd=root,
    check=True,
    capture_output=True,
    text=True,
    encoding="utf-8-sig",
    env={**os.environ, "PYTHONUTF8": "1"},
)
status = json.loads(result.stdout)
assert status["action"] == "check"
assert status["orion_version"] == "0.7.1"
assert status["windows"] is True
assert status["source_ready"] is True
assert Path(status["project_root"]).resolve() == root.resolve()
assert set(status["optional"]) == {
    "docker",
    "ffprobe",
    "sound_volume_view",
    "sound_volume_command_line",
}
assert not any(
    word in result.stdout.casefold()
    for word in ("password", "api_key", "uuid", "token")
)
assert before == {
    path: path.stat().st_mtime_ns
    for path in (script, launcher, install, repair, uninstall)
}

print("✓ Read-only installation check reports safe dependency facts")

source = script.read_text(encoding="utf-8-sig")
assert 'ValidateSet("Install", "Repair", "Check", "Uninstall")' in source
assert "requirements.txt" in source
assert "WScript.Shell" in source
assert "wscript.exe" in source
assert "orion-launch.vbs" in source
assert "Test-LegacyStartupEnabled" in source
assert "elseif ($legacyStartupEnabled)" in source
launcher_source = launcher.read_text(encoding="utf-8-sig")
assert 'shell.Run command, 0, False' in launcher_source
assert 'orion-tray.ps1' in launcher_source
assert 'WScript.Arguments(0)' in launcher_source
assert '" -OpenDashboard"' in launcher_source
assert '"{0}" open' in source
assert "OrionHomeCinema" in source
assert 'Join-Path $env:LOCALAPPDATA "StreamGaffer"' in source
assert "Test-SoundVolumeHelper" in source
assert "LegacyToolsDirectory" in source
assert "data\\profile" not in source
assert "secure-settings" not in source.casefold()
assert "Remove-Item -LiteralPath $script:VenvDirectory" not in source
assert "source, local profile and private settings were preserved" in source

for wrapper, action in (
    (install, "Install"),
    (repair, "Repair"),
    (uninstall, "Uninstall"),
):
    text = wrapper.read_text(encoding="utf-8-sig")
    assert "-ExecutionPolicy Bypass" in text
    assert f"-Action {action}" in text

print("✓ Install, repair and safe removal entry points are present")
print("✓ Multi-resolution Orion application icon is packaged")
print("✓ Removal preserves Orion profiles, settings and source files")
print()
print("✓ Windows installer foundation test passed")
