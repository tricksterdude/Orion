import re
from pathlib import Path

from app import tray
from app.tray import (
    frozen_desktop_window_executable,
    packaged_cinema_tray_script,
    run,
    run_packaged_cinema_tray,
    run_source_cinema_tray,
)


print("=" * 60)
print("TRAY TEST")
print("=" * 60)
print()

PROJECT = Path(__file__).resolve().parents[1]
PACKAGED_EXE = "C:/Programs/StreamGaffer/tray_app/tray_app.exe"


def is_tray_script(path):

    return str(path).replace("\\", "/").endswith("orion-tray.ps1")


# The installed layout: the tray script and the dashboard window sit beside
# the tray_app folder.
frozen_window = frozen_desktop_window_executable(
    argv0=PACKAGED_EXE,
    exists=lambda path: str(path).replace("\\", "/").endswith(
        "desktop_window/desktop_window.exe"
    ),
)
assert frozen_window == (
    Path("C:/Programs/StreamGaffer")
    / "desktop_window"
    / "desktop_window.exe"
)

assert packaged_cinema_tray_script(
    argv0=PACKAGED_EXE, exists=is_tray_script
) == Path("C:/Programs/StreamGaffer") / "orion-tray.ps1"
assert packaged_cinema_tray_script(
    argv0=PACKAGED_EXE, exists=lambda _path: False
) is None

print("✓ Frozen tray paths resolve the installed MSI layout")

# Both ways of starting the tray run the same PowerShell script.
captured = []


def fake_tray_run(command, **kwargs):

    captured.append((command, kwargs.get("cwd")))


assert run_packaged_cinema_tray(
    open_dashboard=True,
    runner=fake_tray_run,
    argv0=PACKAGED_EXE,
    exists=is_tray_script,
) is True
command, cwd = captured[-1]
assert command[0] == "powershell.exe" and command[1] == "-STA"
assert "-NoProfile" in command and "Hidden" in command
assert command[-1] == "-OpenDashboard"
assert is_tray_script(command[-2])
assert Path(cwd) == Path("C:/Programs/StreamGaffer")

assert run_packaged_cinema_tray(
    runner=fake_tray_run, argv0=PACKAGED_EXE, exists=lambda _path: False
) is False

assert run_source_cinema_tray(
    runner=fake_tray_run, exists=lambda _path: True
) is True
command, cwd = captured[-1]
assert is_tray_script(command[-1]) and "-OpenDashboard" not in command
assert Path(cwd) == PROJECT / "scripts"
assert run_source_cinema_tray(
    runner=fake_tray_run, exists=lambda _path: False
) is False

print("✓ The tray starts from the installed folder or from a source checkout")

# run() picks the right one, and a missing script still honours --open-dashboard.
original = {
    name: getattr(tray, name)
    for name in (
        "running_frozen",
        "run_packaged_cinema_tray",
        "run_source_cinema_tray",
        "open_dashboard_window",
    )
}
calls = []

try:
    tray.running_frozen = lambda: True
    tray.run_packaged_cinema_tray = lambda **kw: calls.append("packaged") or True
    tray.run_source_cinema_tray = lambda **kw: calls.append("source") or True
    tray.open_dashboard_window = lambda: calls.append("window")

    run()
    assert calls == ["packaged"]

    calls.clear()
    tray.running_frozen = lambda: False
    run()
    assert calls == ["source"]

    calls.clear()
    tray.run_source_cinema_tray = lambda **kw: calls.append("source") or False
    run(open_dashboard=True)
    assert calls == ["source", "window"]

    calls.clear()
    run()
    assert calls == ["source"]  # nothing to open, no window
finally:
    for name, value in original.items():
        setattr(tray, name, value)

print("✓ run() starts the right tray and still opens the dashboard when asked")

# No third-party tray library anywhere: not imported, not a dependency, not in
# the build lock. (The tray is Windows' own notification-area code.)
for name in ("app/tray.py", "requirements.txt", "pyproject.toml",
             "packaging/windows/nuitka-requirements.lock"):
    text = (PROJECT / name).read_text(encoding="utf-8")
    assert not re.search(r"(?i)\bpystray\b", text.replace("not pystray", "")), name

print("✓ No third-party tray library is imported or required")

# The tray script shows the audio-guidance pop-up the old fallback had: it
# asks the running app for the recommendation and shows each session's once.
script = (PROJECT / "scripts" / "orion-tray.ps1").read_text(encoding="utf-8")
assert "/audio-guidance/status" in script
assert "guided_recommendation" in script and "session_id" in script
assert "ShowBalloonTip" in script

print("✓ The tray script shows the audio-guidance pop-up once per session")

print()
print("✓ Tray test passed")
