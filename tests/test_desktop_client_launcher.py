from pathlib import Path
from tempfile import TemporaryDirectory

from app import desktop_client_launcher as launcher_module
from app.desktop_client_launcher import (
    DesktopClientLauncher,
    emby_theater_candidate_paths,
    emby_theater_launcher,
    jellyfin_media_player_candidate_paths,
    jellyfin_media_player_launcher,
)


print("=" * 60)
print("DESKTOP CLIENT LAUNCHER TEST")
print("=" * 60)
print()


class FakeActivator:

    def __init__(self, foreground_result=True, close_result=True):
        self.calls = []
        self.close_calls = []
        self.foreground_result = foreground_result
        self.close_result = close_result

    def activate(self, **options):
        self.calls.append(options)
        return self.foreground_result

    def close(self, **options):
        self.close_calls.append(options)
        return self.close_result


class FakeProcess:

    def __init__(self, pid):
        self.pid = pid
        self._exited = False

    def poll(self):
        return None if not self._exited else 0


# --- candidate path resolution for both real apps ----------------------

jellyfin_paths = jellyfin_media_player_candidate_paths(
    {
        "ProgramFiles": r"C:\Program Files",
        "ProgramFiles(x86)": r"C:\Program Files (x86)",
        "LOCALAPPDATA": r"C:\Users\test\AppData\Local",
    }
)
# Confirmed live 1 October 2026 - the real path, nested one folder
# deeper than first guessed, with no spaces in the exe name.
assert (
    Path(
        r"C:\Program Files\Jellyfin\Jellyfin Media Player"
        r"\JellyfinMediaPlayer.exe"
    )
    in jellyfin_paths
)
# The originally-guessed shallower path is kept as a fallback, in case
# a different install layout is ever seen on another machine.
assert (
    Path(r"C:\Program Files\Jellyfin Media Player\Jellyfin Media Player.exe")
    in jellyfin_paths
)
assert (
    Path(
        r"C:\Users\test\AppData\Local\Jellyfin Media Player"
        r"\Jellyfin Media Player.exe"
    )
    in jellyfin_paths
)

print(
    "✓ Jellyfin Media Player's real install path (confirmed live) is "
    "offered first, with the original guesses kept as fallbacks for "
    "a different install layout"
)

emby_paths = emby_theater_candidate_paths(
    {
        "ProgramFiles": r"C:\Program Files",
        "ProgramFiles(x86)": r"C:\Program Files (x86)",
        "LOCALAPPDATA": r"C:\Users\test\AppData\Local",
    }
)
# Confirmed live 1 October 2026 - on a real machine, Emby Theater
# turned out to be a Microsoft Store (UWP/MSIX) app, not a
# traditional Program Files install at all. Its app execution alias
# (the stub Windows provides specifically so a packaged app can be
# launched like an ordinary exe) is what's offered, not the
# package-internal path, whose folder name includes a random
# per-install suffix that can't be guessed.
assert (
    Path(
        r"C:\Users\test\AppData\Local\Microsoft\WindowsApps"
        r"\EmbyClientWinUI.exe"
    )
    in emby_paths
)
# The originally-guessed traditional install paths are kept as
# fallbacks, in case a non-Store install is ever found on another
# machine.
assert (
    Path(r"C:\Program Files\Emby\Emby Theater\EmbyTheater.exe")
    in emby_paths
)
assert (
    Path(r"C:\Program Files (x86)\Emby\Emby Theater\EmbyTheater.exe")
    in emby_paths
)

print(
    "✓ Emby Theater's real install - a Microsoft Store app, confirmed "
    "live - is found via its app execution alias, with the original "
    "traditional-install guesses kept as fallbacks"
)

# --- generic DesktopClientLauncher behaviour ----------------------------

with TemporaryDirectory() as directory:

    executable = Path(directory) / "example-client.exe"

    unavailable = DesktopClientLauncher(
        name="Example Client",
        process_names={"example-client.exe"},
        candidate_paths=lambda environment: [executable],
        process_iter=lambda _fields: [],
    )
    status = unavailable.status()
    assert status == {
        "state": "unavailable",
        "installed": False,
        "running": False,
        "ready": False,
        "can_launch": False,
        "message": "StreamGaffer could not find Example Client.",
    }

    print(
        "✓ status() reports unavailable, with a clear message, when "
        "the exe isn't at any candidate path"
    )

    failed_launch = unavailable.launch()
    assert failed_launch == {
        "ok": False,
        "message": "StreamGaffer could not find Example Client.",
    }

    print("✓ launch() refuses cleanly rather than guessing a path")

    executable.write_bytes(b"test")

    fake_clock = [1000.0]
    original_monotonic = launcher_module.time.monotonic
    launcher_module.time.monotonic = lambda: fake_clock[0]

    try:
        spawned = []
        activator = FakeActivator(foreground_result=False)
        controller = DesktopClientLauncher(
            name="Example Client",
            process_names={"example-client.exe"},
            candidate_paths=lambda environment: [executable],
            process_iter=lambda _fields: [],
            process_launcher=lambda *a, **k: spawned.append(
                FakeProcess(pid=4242)
            ) or spawned[-1],
            executable=executable,
            window_activator=activator,
        )

        ready_status = controller.status()
        assert ready_status["installed"] is True
        assert ready_status["can_launch"] is True
        assert ready_status["state"] == "stopped"

        first = controller.launch()
        assert first["ok"] is True
        assert len(spawned) == 1

        second = controller.launch()
        assert second["ok"] is True
        assert len(spawned) == 1
        assert "still starting up" in second["message"]
        assert 4242 in activator.calls[-1]["process_ids"]

        print(
            "✓ A second launch while the first is still settling "
            "activates the process just spawned instead of launching "
            "a duplicate - same guard MPC-HC/Nuvio/Stremio already use"
        )

        fake_clock[0] += (
            DesktopClientLauncher.LAUNCH_SETTLE_SECONDS + 1
        )

        third = controller.launch()
        assert third["ok"] is True
        assert len(spawned) == 2

        print(
            "✓ Once the settle window passes, launch() genuinely "
            "starts a fresh process again"
        )
    finally:
        launcher_module.time.monotonic = original_monotonic

running_activator = FakeActivator(foreground_result=True)
running_controller = DesktopClientLauncher(
    name="Example Client",
    process_names={"example-client.exe"},
    candidate_paths=lambda environment: [],
    process_iter=lambda _fields: [
        type(
            "P", (), {"info": {"name": "example-client.exe", "pid": 99}}
        )()
    ],
    window_activator=running_activator,
)

assert running_controller.is_running() is True
assert running_controller.status()["state"] == "running"

running_launch = running_controller.launch()
assert running_launch["ok"] is True
assert running_launch["foregrounded"] is True
assert "brought to the foreground" in running_launch["message"]

print(
    "✓ An already-running instance is brought to the foreground "
    "instead of launching a second copy, even with no installed path "
    "resolved at all (running is still detected by process name alone)"
)

# --- close(): the GUI app itself, not just the stream ------------------
# Built 2026-10-01 for Jellyfin Media Player/Emby Theater - neither had
# any way to be closed at all before this (JellyfinController/
# EmbyController's own close() only stops the session's playback over
# the server's API, the app itself stays open). Same WM_CLOSE mechanism
# MPC-HC/MPC-BE's own close() use, via the shared WindowsWindowActivator.

not_running_close = DesktopClientLauncher(
    name="Example Client",
    process_names={"example-client.exe"},
    candidate_paths=lambda environment: [],
    process_iter=lambda _fields: [],
).close()

assert not_running_close == {
    "ok": False,
    "message": "Example Client is not running.",
}

print("✓ Closing an app that isn't running is refused plainly")

close_activator = FakeActivator(close_result=True)
closeable_running_process = type(
    "P", (), {"info": {"name": "example-client.exe", "pid": 555}}
)()
closeable_controller = DesktopClientLauncher(
    name="Example Client",
    process_names={"example-client.exe"},
    candidate_paths=lambda environment: [],
    process_iter=lambda _fields: [closeable_running_process],
    window_activator=close_activator,
)

close_result = closeable_controller.close()

assert close_result == {
    "ok": True,
    "message": "Example Client was closed.",
}
assert close_activator.close_calls == [
    {
        "process_ids": {555},
        "title_hint": "Example Client",
        "timeout": 10.0,
    }
]

print(
    "✓ Closing a running app sends it the same WM_CLOSE message its "
    "own titlebar X button does, the same mechanism MPC-HC/MPC-BE's "
    "own close() use"
)

failed_close = DesktopClientLauncher(
    name="Example Client",
    process_names={"example-client.exe"},
    candidate_paths=lambda environment: [],
    process_iter=lambda _fields: [closeable_running_process],
    window_activator=FakeActivator(close_result=False),
).close()

assert failed_close == {
    "ok": False,
    "message": "StreamGaffer could not close Example Client.",
}

print(
    "✓ A failed close is reported plainly, not a false success"
)

# --- factory functions wire the right name/process names/title hint ----

jellyfin_launcher = jellyfin_media_player_launcher(
    environment={}, process_iter=lambda _fields: []
)
assert jellyfin_launcher.name == "Jellyfin Media Player"
assert "jellyfin media player.exe" in jellyfin_launcher.process_names
assert jellyfin_launcher.window_title_hint == "Jellyfin"

emby_launcher = emby_theater_launcher(
    environment={}, process_iter=lambda _fields: []
)
assert emby_launcher.name == "Emby Theater"
# Confirmed live 1 October 2026 with the real app running - the
# package's own reported process Name is "Emby.Client.WinUI.exe" WITH
# dots, not the alias filename used to launch it. Richard hit this
# live: launched fine, never detected as running because only the
# no-dots guess was matched before this.
assert "emby.client.winui.exe" in emby_launcher.process_names
assert "embytheater.exe" in emby_launcher.process_names
assert emby_launcher.window_title_hint == "Emby"

print(
    "✓ jellyfin_media_player_launcher()/emby_theater_launcher() wire "
    "the right name, process name and window-title hint for each app"
)

# Plex's and VLC's desktop apps (8 October 2026: neither had a Launch button)
from app.desktop_client_launcher import (
    plex_candidate_paths,
    plex_desktop_launcher,
    vlc_candidate_paths,
    vlc_launcher,
)

plex_launcher = plex_desktop_launcher(
    environment={}, process_iter=lambda _fields: []
)
assert plex_launcher.name == "Plex"
assert {"plex.exe", "plex htpc.exe"} <= plex_launcher.process_names
assert plex_launcher.window_title_hint == "Plex"

vlc_app = vlc_launcher(environment={}, process_iter=lambda _fields: [])
assert vlc_app.name == "VLC"
assert vlc_app.process_names == {"vlc.exe"}

paths = [
    str(path).replace("\\", "/")
    for path in plex_candidate_paths(
        {"ProgramFiles": r"C:\Program Files", "LOCALAPPDATA": r"C:\Users\x\AppData\Local"}
    )
]
assert "C:/Program Files/Plex/Plex/Plex.exe" in paths
assert "C:/Program Files/Plex/Plex HTPC/Plex HTPC.exe" in paths
assert [
    str(path).replace("\\", "/")
    for path in vlc_candidate_paths({"ProgramFiles": r"C:\Program Files"})
] == ["C:/Program Files/VideoLAN/VLC/vlc.exe"]

# An install somewhere else (Plex for Windows was at D:\Program Files\Plex\Plex)
# is handed over by player detection and then launches from there.
from pathlib import Path
from app.player_detection import apply_to_controllers

apply_to_controllers(
    [{"id": "plex", "installed": True, "path": r"D:\Program Files\Plex\Plex\Plex.exe"}],
    {"plex": plex_launcher},
)
assert plex_launcher.executable == Path(r"D:\Program Files\Plex\Plex\Plex.exe")

print(
    "✓ Plex and VLC have launchers with the right names, process names and "
    "install paths, and take a different install folder from player detection"
)

print()
print("✓ Desktop client launcher test passed")
