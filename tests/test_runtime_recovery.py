import io
from contextlib import redirect_stdout
from types import SimpleNamespace

from app.display.mode import DisplayMode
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
        self.release_calls = 0

    def save(self):

        return self.save_result

    def recover_pending(self):

        return self.recovery_result

    def release(self):

        self.release_calls += 1
        return True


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


class FakeKodiResumeRestore(FakeResumeRestore):

    def __init__(self):

        super().__init__()
        self.restore_calls = 0

    def release(self):

        self.release_calls += 1
        return False

    def restore(self):

        self.restore_calls += 1
        return True


class FakeResumeSpatialAudio:

    def has_pending_recovery(self):

        return True

    def transition(self, request, release_plain=False):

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

    kodi_runtime = OrionRuntime.__new__(
        OrionRuntime
    )
    kodi_runtime.restore = FakeRestore(
        save_result=True
    )
    kodi_runtime.engine = FakeEngine()
    kodi_runtime.history = FakeHistory()
    kodi_runtime.display_checkpoint_ready = False

    assert kodi_runtime.start_playback_session() is True

    kodi_request = SimpleNamespace(
        fps=23.976,
        source="Kodi",
        display_refresh_managed=True,
    )

    assert kodi_runtime.begin_cinema_session(
        kodi_request
    ) is True
    assert kodi_runtime.restore.release_calls == 1
    assert kodi_runtime.display_checkpoint_ready is False
    assert kodi_runtime.engine.cinema_calls == []
    assert kodi_runtime.history.attachments == [
        (kodi_request, None),
    ]
    assert kodi_runtime.history.display_skips == [
        "player_managed"
    ]

    print(
        "✓ Kodi-owned refresh switching releases the local checkpoint "
        "without a competing display change"
    )

    emby_runtime = OrionRuntime.__new__(OrionRuntime)
    emby_runtime.restore = FakeRestore(save_result=True)
    emby_runtime.engine = FakeEngine()
    emby_runtime.history = FakeHistory()
    emby_runtime.display_checkpoint_ready = False
    assert emby_runtime.start_playback_session() is True
    emby_request = SimpleNamespace(
        fps=23.976,
        source="Emby",
        display_refresh_managed=True,
    )
    assert emby_runtime.begin_cinema_session(emby_request) is True
    assert emby_runtime.restore.release_calls == 1
    assert emby_runtime.engine.cinema_calls == []
    assert emby_runtime.history.display_skips == ["emby_managed"]

    print("✓ Emby-owned playback leaves Windows display control to Emby")

    manages = OrionRuntime._player_manages_display_refresh

    # Kodi's own "Adjust display refresh rate" ON: Kodi switches, so
    # StreamGaffer stands aside whatever the passthrough state is.
    for passthrough in (True, False, None):
        assert manages(
            SimpleNamespace(
                source="Kodi",
                audio_passthrough=passthrough,
                display_refresh_managed=True,
            )
        ) is True

    # Kodi's setting OFF (its default), or unreadable: StreamGaffer keeps
    # switching automatically. Passthrough alone must never suppress it.
    for passthrough in (True, False, None):
        for managed in (False, None):
            assert manages(
                SimpleNamespace(
                    source="Kodi",
                    audio_passthrough=passthrough,
                    display_refresh_managed=managed,
                )
            ) is False

    # MPC-HC/madVR ownership is an explicit saved choice because its
    # local status feed cannot read that player setting directly.
    assert manages(
        SimpleNamespace(
            source="MPC-HC",
            display_refresh_managed=True,
        )
    ) is True
    assert manages(
        SimpleNamespace(
            source="MPC-HC",
            display_refresh_managed=False,
        )
    ) is False
    # PotPlayer uses the same explicit saved ownership choice; its
    # unofficial getter protocol cannot read the player setting.
    assert manages(
        SimpleNamespace(
            source="PotPlayer",
            display_refresh_managed=True,
        )
    ) is True
    assert manages(
        SimpleNamespace(
            source="PotPlayer",
            display_refresh_managed=False,
        )
    ) is False
    # Emby hands over only when the user explicitly selected its app.
    assert manages(
        SimpleNamespace(source="Emby", display_refresh_managed=True)
    ) is True
    for managed in (False, None):
        assert manages(
            SimpleNamespace(source="Emby", display_refresh_managed=managed)
        ) is False

    # Other players never hand the display over.
    assert manages(
        SimpleNamespace(
            source="Stremio",
            audio_passthrough=True,
            display_refresh_managed=True,
        )
    ) is False

    print(
        "✓ StreamGaffer stands aside only for confirmed Kodi, Emby, "
        "or configured MPC-HC/madVR or PotPlayer refresh switching"
    )

    kodi_switch_runtime = OrionRuntime.__new__(
        OrionRuntime
    )
    kodi_switch_runtime.restore = FakeRestore(
        save_result=True
    )
    kodi_switch_runtime.engine = FakeEngine()
    kodi_switch_runtime.history = FakeHistory()
    kodi_switch_runtime.display_checkpoint_ready = False

    assert kodi_switch_runtime.start_playback_session() is True

    kodi_switch_request = SimpleNamespace(
        fps=23.976,
        source="Kodi",
        audio_passthrough=True,
        display_refresh_managed=False,
    )

    assert kodi_switch_runtime.begin_cinema_session(
        kodi_switch_request
    ) is True
    assert kodi_switch_runtime.restore.release_calls == 0
    assert kodi_switch_runtime.engine.cinema_calls == [23.976]
    assert kodi_switch_runtime.history.display_skips == []

    print(
        "✓ Kodi passthrough with Kodi's refresh switching off still gets "
        "StreamGaffer's automatic display switch"
    )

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
    runtime.restore = FakeKodiResumeRestore()
    runtime.engine = FakeEngine()
    runtime.history = FakeHistory()
    runtime.spatial_audio = FakeResumeSpatialAudio()
    runtime.receiver_coordinator = FakeResumeReceiver()
    runtime.display_checkpoint_ready = False
    runtime.clear_playback_requests = lambda: None
    runtime.providers = SimpleNamespace(
        reset=lambda: None,
    )

    assert runtime.resume_playback_session(kodi_request) is True
    assert runtime.restore.release_calls == 1
    assert runtime.player_managed_display is True
    assert runtime.display_checkpoint_ready is False
    assert runtime.engine.cinema_calls == []

    runtime.stop_playback_session()

    assert runtime.restore.restore_calls == 0
    assert runtime.history.display_restorations == [
        (True, False)
    ]

    print(
        "✓ Restarted Kodi playback cannot trigger a competing "
        "display restore"
    )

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
    runtime.service_health_notifier = SimpleNamespace(
        start=lambda: None, stop=lambda: None
    )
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

    class FakeIdleDisplayAdapter:

        def __init__(self, modes=None, raises=False):

            self.modes = list(modes or [])
            self.raises = raises

        def current_mode(self):

            if self.raises:
                raise RuntimeError("no display")

            if self.modes:
                return self.modes.pop(0)

            return None

    desktop_mode = DisplayMode(
        width=3840, height=2160, refresh=120, bits=32
    )
    drifted_mode = DisplayMode(
        width=3840, height=2160, refresh=24, bits=32
    )

    idle_runtime = OrionRuntime.__new__(OrionRuntime)
    idle_runtime._idle_display_adapter = FakeIdleDisplayAdapter(
        modes=[desktop_mode, desktop_mode, drifted_mode, desktop_mode]
    )
    idle_runtime._idle_display_last_mode = None

    # The first idle observation only establishes a baseline - nothing
    # to compare against yet, so nothing is reported.
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        idle_runtime._watch_idle_display(session_active=False)
    assert buffer.getvalue() == ""
    assert idle_runtime._idle_display_last_mode == desktop_mode

    # An unchanged mode is silent too.
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        idle_runtime._watch_idle_display(session_active=False)
    assert buffer.getvalue() == ""

    # A genuine change with nothing playing is reported with both modes.
    buffer = io.StringIO()
    with redirect_stdout(buffer):
        idle_runtime._watch_idle_display(session_active=False)
    output = buffer.getvalue()
    assert "changed with no active cinema session" in output
    assert "3840x2160 at 120 Hz" in output
    assert "3840x2160 at 24 Hz" in output
    assert idle_runtime._idle_display_last_mode == drifted_mode

    print(
        "✓ An unexpected idle display change is logged with the "
        "before and after modes"
    )

    # A cinema session owns the display now - the baseline resets
    # silently instead of reporting the session's own (already logged
    # elsewhere) change, then rebuilds once idle again.
    idle_runtime._watch_idle_display(session_active=True)
    assert idle_runtime._idle_display_last_mode is None

    buffer = io.StringIO()
    with redirect_stdout(buffer):
        idle_runtime._watch_idle_display(session_active=False)
    assert buffer.getvalue() == ""
    assert idle_runtime._idle_display_last_mode == desktop_mode

    print(
        "✓ A playback session resets the idle baseline instead of "
        "reporting its own display change"
    )

    # A display read failure (nothing connected, a transient error) is
    # skipped safely rather than crashing the runtime loop or reporting
    # a change against stale data.
    idle_runtime._idle_display_adapter = FakeIdleDisplayAdapter(
        raises=True
    )
    idle_runtime._watch_idle_display(session_active=False)
    assert idle_runtime._idle_display_last_mode == desktop_mode

    print(
        "✓ A display read failure is skipped safely instead of "
        "raised or misreported"
    )

finally:

    display_recovery_status.set(
        original_status
    )

print()
print("✓ Runtime display recovery test passed")
