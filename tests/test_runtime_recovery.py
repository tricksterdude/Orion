from types import SimpleNamespace

from app.media_manager import MediaManager
from app.recovery_status import display_recovery_status
from app.runtime import OrionRuntime


print("=" * 60)
print("RUNTIME DISPLAY RECOVERY TEST")
print("=" * 60)
print()


desktop_refresh = (
    MediaManager().get_desktop_refresh_rate()
)

assert (
    isinstance(desktop_refresh, (int, float))
    and not isinstance(desktop_refresh, bool)
    and 20 <= desktop_refresh <= 360
)

print("✓ MediaProfile supplies a valid desktop baseline")


class FakeRestore:

    def __init__(
        self,
        save_result=True,
        recovery_result=None,
    ):

        self.save_result = save_result
        self.recovery_result = (
            recovery_result
            or {
                "status": "none",
                "message": None,
            }
        )

    def save(self):

        return self.save_result

    def recover_pending(self):

        return self.recovery_result


class FakeEngine:

    def __init__(self):

        self.started = 0
        self.stopped = 0
        self.cinema_calls = []

    def playback_started(self):

        self.started += 1

    def begin_cinema(self, fps):

        self.cinema_calls.append(fps)

        return {
            "switched": True,
        }

    def playback_stopped(self):

        self.stopped += 1


class FakeHistory:

    def __init__(self):

        self.started = 0
        self.attachments = []
        self.audio_controls = []
        self.receiver_controls = []
        self.audio_restorations = []
        self.receiver_restorations = []
        self.display_checkpoints = []
        self.display_skips = []
        self.startup_retries = []
        self.playback_stops = 0
        self.display_restorations = []
        self.finished = []

    def start(self):

        self.started += 1

    def attach_metadata(
        self,
        request,
        result=None,
    ):

        self.attachments.append(
            (request, result)
        )

    def attach_audio_control(self, result):

        self.audio_controls.append(result)

    def attach_receiver_control(self, result):

        self.receiver_controls.append(result)

    def attach_audio_restoration(self, result):

        self.audio_restorations.append(result)

    def attach_receiver_restoration(self, result):

        self.receiver_restorations.append(result)

    def record_display_checkpoint(self, saved):

        self.display_checkpoints.append(saved)

    def record_display_skipped(self, reason):

        self.display_skips.append(reason)

    def record_startup_retry(self, retained):

        self.startup_retries.append(retained)

    def record_playback_stopped(self, reason):

        self.playback_stops += 1

    def attach_display_restoration(
        self,
        restored,
        required,
    ):

        self.display_restorations.append(
            (restored, required)
        )

    def finish(self, restored):

        self.finished.append(restored)


class FakeResumeRestore(FakeRestore):

    def has_saved_mode(self):

        return True

    def retain_pending(self):

        return {
            "status": "retained",
            "message": "Desktop checkpoint retained.",
            "mode": {
                "width": 3840,
                "height": 2160,
                "refresh": 120,
                "bits": 32,
            },
        }


class FakeRejectedResumeRestore(FakeResumeRestore):

    def __init__(self):

        super().__init__()
        self.restore_calls = 0

    def retain_pending(self):

        return {
            "status": "failed",
            "message": "Desktop checkpoint is invalid.",
        }

    def restore(self):

        self.restore_calls += 1
        return False


class FakeResumeSpatialAudio:

    def has_pending_recovery(self):

        return True

    def transition(self, request):

        return {
            "status": "current",
            "changed": False,
            "message": "Spatial format retained.",
        }

    def restore(self):

        return True


class FakeResumeReceiver:

    def has_pending_recovery(self):

        return True

    def begin(self, request=None):

        return {
            "status": "prepared",
            "changed": True,
            "actions": ["input"],
            "message": "Receiver checkpoint retained.",
        }

    def restore(self):

        return True


original_status = display_recovery_status.get()

try:

    runtime = OrionRuntime.__new__(
        OrionRuntime
    )

    runtime.restore = FakeRestore(
        recovery_result={
            "status": "restored",
            "message": "Recovered safely.",
        }
    )
    runtime.display_checkpoint_ready = True

    result = runtime.recover_display_if_needed()

    assert result["status"] == "restored"
    assert (
        display_recovery_status.get()["status"]
        == "restored"
    )
    assert runtime.display_checkpoint_ready is False

    print("✓ Startup recovery status published")

    runtime.engine = FakeEngine()
    runtime.history = FakeHistory()
    runtime.restore = FakeRestore(
        save_result=False
    )

    assert runtime.start_playback_session() is False
    assert runtime.engine.started == 1
    assert runtime.history.started == 1
    assert runtime.history.display_checkpoints == [False]

    request = SimpleNamespace(
        fps=23.976,
        source="Test Provider",
    )

    assert runtime.begin_cinema_session(
        request
    ) is False
    assert runtime.engine.cinema_calls == []
    assert runtime.history.attachments == [
        (request, None)
    ]
    assert runtime.history.display_skips == [
        "no_checkpoint"
    ]

    print(
        "✓ Metadata retained when display switch "
        "is blocked"
    )

    runtime.restore = FakeRestore(
        save_result=True
    )

    assert runtime.start_playback_session() is True
    assert runtime.begin_cinema_session(
        request
    ) is True
    assert runtime.engine.cinema_calls == [
        23.976
    ]
    assert runtime.history.attachments[-1:] == [
        (request, {"switched": True}),
    ]
    assert runtime.history.display_checkpoints[-1:] == [
        True
    ]

    print("✓ Display switch allowed after safe checkpoint")

    runtime = OrionRuntime.__new__(
        OrionRuntime
    )
    runtime.restore = FakeResumeRestore()
    runtime.engine = FakeEngine()
    runtime.history = FakeHistory()
    runtime.spatial_audio = FakeResumeSpatialAudio()
    runtime.receiver_coordinator = FakeResumeReceiver()
    runtime.display_checkpoint_ready = False

    assert runtime.has_pending_playback_recovery() is True
    assert runtime.resume_playback_session(request) is True
    assert runtime.display_checkpoint_ready is True
    assert runtime.engine.started == 1
    assert runtime.engine.cinema_calls == [23.976]
    assert runtime.history.started == 1
    assert runtime.history.attachments == [
        (request, {"switched": True}),
    ]
    assert runtime.history.audio_controls[0][
        "status"
    ] == "current"
    assert runtime.history.receiver_controls[0][
        "status"
    ] == "prepared"
    assert runtime.history.startup_retries == [True]
    assert (
        display_recovery_status.get()["status"]
        == "retained"
    )

    print("✓ Active startup playback retains recovery checkpoints")

    runtime = OrionRuntime.__new__(
        OrionRuntime
    )
    runtime.restore = FakeRejectedResumeRestore()
    runtime.engine = FakeEngine()
    runtime.history = FakeHistory()
    runtime.spatial_audio = FakeResumeSpatialAudio()
    runtime.receiver_coordinator = FakeResumeReceiver()
    runtime.display_checkpoint_ready = False
    runtime.clear_playback_requests = lambda: None
    runtime.providers = SimpleNamespace(
        reset=lambda: None,
    )

    assert runtime.resume_playback_session(request) is False
    assert runtime.display_checkpoint_ready is False
    assert runtime.engine.cinema_calls == []
    assert runtime.history.startup_retries == [False]
    assert (
        display_recovery_status.get()["status"]
        == "failed"
    )

    runtime.stop_playback_session()

    assert runtime.restore.restore_calls == 1
    assert runtime.history.finished == [False]
    assert runtime.history.playback_stops == 1
    assert runtime.history.display_restorations == [
        (False, True)
    ]
    assert runtime.engine.stopped == 1

    print(
        "✓ Rejected active-playback checkpoints remain "
        "failed through cleanup"
    )

    startup_events = []

    class FakeStartupProviders:

        def start(self):

            startup_events.append("providers:start")

        def reset(self):

            startup_events.append("providers:reset")

        def stop(self):

            startup_events.append("providers:stop")

    class FakeStartupRecovery:

        def recover(self):

            assert "providers:start" in startup_events
            startup_events.append("recovery:inspect")

            return {
                "status": "active",
                "request": request,
            }

    runtime = OrionRuntime.__new__(OrionRuntime)
    runtime.api = SimpleNamespace(start=lambda: None)
    runtime.providers = FakeStartupProviders()
    runtime.playback_recovery = FakeStartupRecovery()
    runtime.stop_requested = lambda: True
    runtime.resume_playback_session = lambda recovered: (
        startup_events.append("playback:resume")
        or True
    )
    runtime.recover_display_if_needed = lambda: (
        startup_events.append("display:restore")
    )
    runtime.stop_playback_session = lambda reason="player": (
        startup_events.append("playback:stop")
    )
    runtime.clear_playback_requests = lambda: (
        startup_events.append("requests:clear")
    )

    runtime.run()

    assert startup_events == [
        "providers:start",
        "recovery:inspect",
        "playback:resume",
        "playback:stop",
        "requests:clear",
        "providers:reset",
        "providers:stop",
    ]

    print("✓ Providers report active media before startup restoration")

finally:

    display_recovery_status.set(
        original_status
    )

print()
print("✓ Runtime display recovery test passed")
