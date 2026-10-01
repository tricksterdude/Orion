from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app.display.mode import DisplayMode
from app.display.restore import DisplayRestore
from app.runtime import OrionRuntime


print("=" * 60)
print("DISPLAY HANDOVER TO A PLAYER-MANAGED PLAYER TEST")
print("=" * 60)
print()


DESKTOP = DisplayMode(width=3840, height=2160, refresh=120, bits=32)
CINEMA = DisplayMode(width=3840, height=2160, refresh=24, bits=32)


class Display:

    # One fake monitor shared by the checkpoint logic and the engine, so
    # the test can see what mode the screen is actually left in.

    def __init__(self):

        self.mode = DESKTOP

    def current_mode(self):

        return self.mode

    def can_switch(self, target):

        return True

    def switch(self, target):

        self.mode = target

        return True


class Engine:

    def __init__(self, display):

        self.display = display
        self.cinema_calls = 0

    def playback_started(self):

        pass

    def playback_stopped(self):

        pass

    def begin_cinema(self, fps):

        self.cinema_calls += 1
        self.display.mode = CINEMA

        return {
            "switched": True,
            "current": DESKTOP,
            "target": CINEMA,
        }


class History:

    def __getattr__(self, name):

        return lambda *args, **kwargs: None


class Monitor:

    def __getattr__(self, name):

        return lambda *args, **kwargs: None


def build(directory, display, keep_display=None):

    runtime = OrionRuntime.__new__(OrionRuntime)
    runtime.restore = DisplayRestore(
        checkpoint_path=Path(directory) / "display_recovery.json",
        adapter=display,
        switcher=display,
    )
    runtime.engine = Engine(display)
    runtime.history = History()
    runtime.state_monitor = Monitor()
    runtime.spatial_audio = None
    runtime.receiver_coordinator = None
    runtime.providers = SimpleNamespace(reset=lambda: None)
    runtime.clear_playback_requests = lambda: None
    runtime.display_checkpoint_ready = False

    if keep_display is not None:

        runtime.media_manager = SimpleNamespace(
            restore_desktop_enabled=lambda: not keep_display
        )

    return runtime


def stremio():

    return SimpleNamespace(source="Stremio", fps=23.976)


def kodi():

    return SimpleNamespace(
        source="Kodi", fps=23.976, display_refresh_managed=True
    )


def emby():

    return SimpleNamespace(
        source="Emby", fps=23.976, display_refresh_managed=True
    )


# The reported gap: StreamGaffer switches the screen for a Stremio title,
# then the next title plays in Kodi, which handles its own refresh rate.
# Stopping must still put the real desktop mode back.
with TemporaryDirectory() as directory:

    display = Display()
    runtime = build(directory, display)

    assert runtime.start_playback_session() is True
    assert runtime.begin_cinema_session(stremio()) is True
    assert display.mode == CINEMA

    assert runtime.continue_cinema_session(kodi()) is True
    assert runtime.restore.has_saved_mode()
    assert runtime.engine.cinema_calls == 1

    runtime.stop_playback_session()

    assert display.mode == DESKTOP
    assert not runtime.restore.has_saved_mode()

    print("✓ Handover to a player-managed title still restores the desktop")

with TemporaryDirectory() as directory:

    # The player may have put the screen back itself already, or left it
    # wherever it found it. Either way the desktop mode wins at the stop.
    display = Display()
    runtime = build(directory, display)
    runtime.start_playback_session()
    runtime.begin_cinema_session(stremio())
    runtime.continue_cinema_session(kodi())
    display.mode = DESKTOP
    runtime.stop_playback_session()

    assert display.mode == DESKTOP
    assert not runtime.restore.has_saved_mode()

    print("✓ A display the player already restored is left alone")

with TemporaryDirectory() as directory:

    # Player-managed to player-managed keeps the one checkpoint.
    display = Display()
    runtime = build(directory, display)
    runtime.start_playback_session()
    runtime.begin_cinema_session(stremio())
    runtime.continue_cinema_session(kodi())
    runtime.continue_cinema_session(emby())
    runtime.stop_playback_session()

    assert display.mode == DESKTOP
    assert not runtime.restore.has_saved_mode()

    print("✓ Several player-managed titles in a row restore once at the end")

with TemporaryDirectory() as directory:

    # Back to a title StreamGaffer manages: it takes the screen over again.
    display = Display()
    runtime = build(directory, display)
    runtime.start_playback_session()
    runtime.begin_cinema_session(stremio())
    runtime.continue_cinema_session(kodi())
    runtime.continue_cinema_session(stremio())

    assert runtime.player_managed_display is False
    assert runtime.engine.cinema_calls == 2

    runtime.stop_playback_session()

    assert display.mode == DESKTOP
    assert not runtime.restore.has_saved_mode()

    print("✓ Returning to a StreamGaffer-managed title takes the screen back")

with TemporaryDirectory() as directory:

    # The Setup choice to keep the cinema mode after playback still wins.
    display = Display()
    runtime = build(directory, display, keep_display=True)
    runtime.start_playback_session()
    runtime.begin_cinema_session(stremio())
    runtime.continue_cinema_session(kodi())
    runtime.stop_playback_session()

    assert display.mode == CINEMA
    assert not runtime.restore.has_saved_mode()

    print("✓ The keep-the-playback-mode preference still applies")

with TemporaryDirectory() as directory:

    # Unchanged behaviour: a player-managed FIRST title never had its
    # screen switched by StreamGaffer, so the checkpoint is released and
    # the stop leaves the screen to the player.
    display = Display()
    runtime = build(directory, display)
    runtime.start_playback_session()
    runtime.begin_cinema_session(kodi())

    assert not runtime.restore.has_saved_mode()
    assert runtime.engine.cinema_calls == 0

    display.mode = CINEMA
    runtime.stop_playback_session()

    assert display.mode == CINEMA

    print("✓ A player-managed first title still leaves the screen alone")

    # A stop must clear the handover state for the next session.
    assert runtime.restore_after_player_handover is False
    assert runtime.player_managed_display is False

    print("✓ The handover state is cleared when the session ends")

print()
print("✓ Display handover to a player-managed player test passed")
