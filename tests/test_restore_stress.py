import itertools
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app.display.mode import DisplayMode
from app.display.restore import DisplayRestore
from app import lifecycle
from app import runtime as runtime_module
from app.runtime import OrionRuntime


print("=" * 60)
print("RESTORE-STATE STRESS TEST")
print("=" * 60)
print()


COMPONENTS = ("display", "audio", "receiver")


class Component:

    # Stands in for the display, spatial-audio or receiver controller.
    # "raise", "fail" (returns False) or "ok" decides how it behaves.

    def __init__(self, behaviour="ok", release="ok"):

        self.behaviour = behaviour
        self.release_behaviour = release
        self.restore_calls = 0
        self.recover_calls = 0
        self.release_calls = 0

    def _act(self, behaviour):

        if behaviour == "raise":

            raise OSError("simulated hardware failure")

        return behaviour == "ok"

    def restore(self):

        self.restore_calls += 1

        return self._act(self.behaviour)

    def release(self):

        self.release_calls += 1

        return self._act(self.release_behaviour)

    def has_saved_mode(self):

        return True

    def recover_pending(self):

        self.recover_calls += 1

        if self.behaviour == "raise":

            raise OSError("simulated hardware failure")

        return {
            "status": (
                "restored" if self.behaviour == "ok" else "failed"
            ),
            "message": "simulated",
        }


class History:

    def __init__(self):

        self.audio = None
        self.receiver = None
        self.finished = []
        self.recorded = []

    def attach_audio_restoration(self, value):

        self.audio = value

    def attach_receiver_restoration(self, value):

        self.receiver = value

    def finish(self, value):

        self.finished.append(value)


def build_runtime(display="ok", audio="ok", receiver="ok", **kwargs):

    runtime = OrionRuntime.__new__(OrionRuntime)
    runtime.restore = Component(display, **kwargs)
    runtime.spatial_audio = Component(audio)
    runtime.receiver_coordinator = Component(receiver)
    runtime.history = History()
    runtime.engine = SimpleNamespace(playback_stopped=lambda: None)
    runtime.providers = SimpleNamespace(reset=lambda: None)
    runtime.clear_playback_requests = lambda: None
    runtime.display_checkpoint_ready = True
    runtime.player_managed_display = False

    return runtime


original_status = runtime_module.display_recovery_status.get()

try:

    # Every combination of "fine", "reports failure" and "throws" for the
    # three components: each must still be attempted, the session must
    # still be recorded, and nothing may escape the stop.
    outcomes = ("ok", "fail", "raise")
    combinations = 0

    for display, audio, receiver in itertools.product(outcomes, repeat=3):

        runtime = build_runtime(display, audio, receiver)
        runtime.stop_playback_session("player")

        assert runtime.restore.restore_calls == 1
        assert runtime.spatial_audio.restore_calls == 1
        assert runtime.receiver_coordinator.restore_calls == 1
        assert runtime.history.audio is (audio == "ok")
        assert runtime.history.receiver is (receiver == "ok")
        assert runtime.history.finished == [display == "ok"]

        combinations += 1

    assert combinations == 27

    print("✓ All 27 restore-outcome combinations finish the session")
    print("✓ One component failing never stops the others restoring")
    print("✓ A component that raises is recorded as not restored")

    # Shutdown uses the same path and must behave the same.
    runtime = build_runtime("ok", "raise", "raise")
    runtime.stop_playback_session("shutdown")

    assert runtime.restore.restore_calls == 1
    assert runtime.history.finished == [True]

    print("✓ A failing restore during shutdown still completes it")

    # A player that keeps the chosen display mode releases instead of
    # restoring. If that release throws, the mode must still be put back.
    runtime = build_runtime("ok", "ok", "ok", release="raise")
    runtime.media_manager = SimpleNamespace(
        restore_desktop_enabled=lambda: False
    )
    runtime.stop_playback_session("player")

    assert runtime.restore.release_calls == 1
    assert runtime.restore.restore_calls == 1
    assert runtime.history.finished == [True]

    print("✓ A failed release falls back to restoring the desktop mode")

    # A failed display restore is surfaced to the user, not hidden.
    runtime = build_runtime("raise", "ok", "ok")
    runtime.stop_playback_session("player")

    assert runtime_module.display_recovery_status.get()["status"] == "failed"

    print("✓ A display that could not be restored is reported as failed")

    # Startup recovery: each component may fail without the others being
    # skipped, and the startup must never be stopped by one of them.
    for display, audio, receiver in itertools.product(outcomes, repeat=3):

        runtime = build_runtime(display, audio, receiver)
        result = runtime.recover_display_if_needed()

        assert runtime.restore.recover_calls == 1
        assert runtime.spatial_audio.recover_calls == 1
        assert runtime.receiver_coordinator.recover_calls == 1
        assert result["status"] == (
            "restored" if display == "ok" else "failed"
        )
        assert runtime_module.display_recovery_status.get() == result

    print("✓ Startup recovery attempts all three whatever fails")
    print("✓ Startup recovery reports a raising component as failed")

    # Real display checkpoint logic with a fake monitor, for the stories
    # that cross more than one playback.
    class Adapter:

        def __init__(self, mode):

            self.mode = mode

        def current_mode(self):

            return self.mode

    class Switcher:

        def __init__(self, adapter, succeed=True):

            self.adapter = adapter
            self.succeed = succeed

        def can_switch(self, target):

            return True

        def switch(self, target):

            if self.succeed:

                self.adapter.mode = target

            return self.succeed

    desktop = DisplayMode(width=3840, height=2160, refresh=120, bits=32)
    cinema = DisplayMode(width=3840, height=2160, refresh=23, bits=32)

    def real_restore(directory, adapter, succeed=True):

        return DisplayRestore(
            checkpoint_path=Path(directory) / "display_recovery.json",
            adapter=adapter,
            switcher=Switcher(adapter, succeed),
        )

    with TemporaryDirectory() as directory:

        # Crash story: StreamGaffer dies while in the cinema mode. The next
        # start, a brand new object, finds the checkpoint and restores.
        adapter = Adapter(desktop)
        first = real_restore(directory, adapter)
        assert first.save() is True
        adapter.mode = cinema

        second = real_restore(directory, adapter)
        result = second.recover_pending()

        assert result["status"] == "restored"
        assert adapter.mode == desktop
        assert not second.has_saved_mode()

        print("✓ A crash in cinema mode is undone on the next start")

        # Failure story: the restore fails once. The checkpoint survives,
        # the next playback does not overwrite it, and its stop retries
        # and finally puts the desktop back.
        adapter = Adapter(desktop)
        failing = real_restore(directory, adapter, succeed=False)
        assert failing.save() is True
        adapter.mode = cinema
        assert failing.restore() is False
        assert failing.has_saved_mode()
        assert adapter.mode == cinema

        working = real_restore(directory, adapter)
        assert working.save() is False

        runtime = build_runtime()
        runtime.restore = working
        runtime.display_checkpoint_ready = False
        runtime.stop_playback_session("player")

        assert adapter.mode == desktop
        assert not working.has_saved_mode()

        print("✓ A failed restore is retried and never overwritten")

        # Fail-closed story: a damaged checkpoint must not be guessed at.
        adapter = Adapter(cinema)
        damaged = Path(directory) / "display_recovery.json"
        damaged.write_text("{not valid json", encoding="utf-8")
        recovery = real_restore(directory, adapter)
        result = recovery.recover_pending()

        assert result["status"] == "failed"
        assert adapter.mode == cinema
        assert damaged.is_file()

        print("✓ A damaged checkpoint is kept and never guessed at")

    # The on-screen window must close whenever StreamGaffer stops,
    # restarts or exits, and before the slow restore work so the user is
    # not left looking at a dead dashboard.
    events = []

    def shutdown_runtime(closer, stop):

        runtime = OrionRuntime.__new__(OrionRuntime)
        runtime.dashboard_window_closer = closer
        runtime.api = SimpleNamespace(start=lambda: None)
        runtime.providers = SimpleNamespace(
            start=lambda: None,
            reset=lambda: None,
            stop=lambda: None,
        )
        runtime.service_health_notifier = SimpleNamespace(
            start=lambda: None, stop=lambda: None
        )
        runtime.playback_recovery = SimpleNamespace(
            recover=lambda: {
                "status": "active",
                "request": SimpleNamespace(),
            }
        )
        runtime.resume_playback_session = lambda recovered: True
        runtime.recover_display_if_needed = lambda: None
        runtime.stop_requested = lambda: True
        runtime.stop_playback_session = stop
        runtime.clear_playback_requests = lambda: None
        runtime._stop_nuvio_keepalive = lambda: None

        return runtime

    runtime = shutdown_runtime(
        lambda: events.append("window") or True,
        lambda reason="player": events.append("restore"),
    )
    runtime.run()

    assert events == ["window", "restore"]

    print("✓ Stopping StreamGaffer closes the window before restoring")

    # Even a window that cannot be closed must not block shutdown.
    events.clear()

    def closer_raises():

        events.append("window")
        raise OSError("window already gone")

    runtime = shutdown_runtime(
        closer_raises,
        lambda reason="player": events.append("restore"),
    )
    runtime.run()

    assert events == ["window", "restore"]

    print("✓ A window that cannot be closed never blocks shutdown")

    # A restart pressed inside the window keeps that window, which
    # reloads itself when StreamGaffer is back.
    events.clear()
    lifecycle.keep_window_through_restart()

    try:

        runtime = shutdown_runtime(
            lambda: events.append("window") or True,
            lambda reason="player": events.append("restore"),
        )
        runtime.run()

        assert events == ["restore"]

    finally:

        lifecycle._window_kept_through_restart.clear()

    print("✓ Restart from inside the window keeps that window open")

    # A runtime built without a closer (every test double) must never
    # reach a real window on this PC.
    assert OrionRuntime.__new__(OrionRuntime)._close_dashboard_window() is False

    print("✓ A bare runtime can never close a real window")

finally:

    runtime_module.display_recovery_status.set(original_status)

print()
print("✓ Restore-state stress test passed")
