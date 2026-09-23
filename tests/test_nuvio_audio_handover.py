from types import SimpleNamespace

from app.runtime import OrionRuntime


print("=" * 60)
print("NUVIO AUDIO HANDOVER TEST")
print("=" * 60)
print()


class FakeManager:

    def __init__(self, enabled=True):
        self.enabled = enabled

    def nuvio_audio_keepalive_enabled(self):
        return self.enabled


class FakeKeepalive:

    def __init__(self, active=False, start_result=True):
        self.active = active
        self.start_result = start_result
        self.starts = 0
        self.restarts = 0
        self.stops = 0

    def start(self):
        self.starts += 1
        self.active = self.start_result
        return self.start_result

    def restart(self):
        self.restarts += 1
        self.active = self.start_result
        return self.start_result

    def stop(self):
        self.stops += 1
        self.active = False
        return True


class FakeRestore:

    def __init__(self):
        self.reconnects = 0

    def reconnect(self):
        self.reconnects += 1
        return True


class FakeEngine:

    def begin_cinema(self, fps):
        mode = SimpleNamespace(
            width=3840,
            height=2160,
            bits=32,
            refresh=23,
        )
        return {
            "current_refresh": 23,
            "target_refresh": 23,
            "switched": False,
            "current": mode,
            "target": mode,
        }


class FakeSpatialAudio:

    def __init__(self, transition=None):
        self.transition_result = transition or {
            "status": "current",
            "changed": False,
        }
        self.keepalive = None
        self.active_during_transition = None

    def begin(self, request):
        return {
            "status": "current",
            "changed": False,
        }

    def transition(self, request, release_plain=False):
        self.active_during_transition = self.keepalive.active
        return dict(self.transition_result)


class FakeHistory:

    def __init__(self):
        self.results = []

    def start(self):
        pass

    def finish(self, restored, continued=False):
        pass

    def attach_receiver_control(self, result):
        pass

    def attach_metadata(self, request, result=None):
        self.results.append(result)

    def attach_audio_control(self, result):
        pass


class FakeStateMonitor:

    def update_intent(self, **intent):
        pass


def runtime(enabled=True, active=False, transition=None):
    instance = OrionRuntime.__new__(OrionRuntime)
    instance.media_manager = FakeManager(enabled)
    instance.nuvio_audio_keepalive = FakeKeepalive(active)
    instance.restore = FakeRestore()
    instance.engine = FakeEngine()
    instance.spatial_audio = FakeSpatialAudio(transition)
    instance.spatial_audio.keepalive = instance.nuvio_audio_keepalive
    instance._nuvio_keepalive_audio_format = (
        "Dolby Atmos" if active else None
    )
    instance.history = FakeHistory()
    instance.state_monitor = FakeStateMonitor()
    instance.display_checkpoint_ready = True
    return instance


nuvio = SimpleNamespace(
    source="Nuvio via AIOStreams",
    fps=23.976,
    immersive_audio="Dolby Atmos",
)

managed = runtime()
assert managed.begin_cinema_session(nuvio) is False
assert managed.nuvio_audio_keepalive.starts == 1
assert managed.nuvio_audio_keepalive.active is True

assert managed.continue_cinema_session(nuvio) is True
assert managed.restore.reconnects == 0
assert managed.history.results[-1]["audio_keepalive"] is True

print("✓ A ready Nuvio sound keeper avoids the same-rate screen refresh")

unavailable = runtime(active=False)
assert unavailable.continue_cinema_session(nuvio) is True
assert unavailable.restore.reconnects == 1
assert unavailable.nuvio_audio_keepalive.starts == 1
assert unavailable.nuvio_audio_keepalive.active is True

disabled = runtime(enabled=False, active=False)
assert disabled.continue_cinema_session(nuvio) is True
assert disabled.restore.reconnects == 1
assert disabled.nuvio_audio_keepalive.starts == 0

print("✓ Disabled or unready sound keeping uses the reliable screen refresh")

changed = runtime(
    active=True,
    transition={
        "status": "switched",
        "changed": True,
    },
)
assert changed.continue_cinema_session(nuvio) is True
assert changed.restore.reconnects == 1
assert changed.nuvio_audio_keepalive.restarts == 1

failed = runtime(
    active=True,
    transition={
        "status": "failed",
        "changed": False,
    },
)
assert failed.continue_cinema_session(nuvio) is True
assert failed.restore.reconnects == 1

print("✓ Spatial-audio changes and failures keep the sound-safe fallback")

different_format = runtime(active=True)
dts_nuvio = SimpleNamespace(
    source="Nuvio via AIOStreams",
    fps=23.976,
    immersive_audio="DTS:X",
)
assert different_format.continue_cinema_session(dts_nuvio) is True
assert different_format.spatial_audio.active_during_transition is False
assert different_format.nuvio_audio_keepalive.stops == 1
assert different_format.restore.reconnects == 1
assert different_format.nuvio_audio_keepalive.starts == 1
assert different_format.nuvio_audio_keepalive.active is True

print("✓ A format change closes silent output before switching audio")

other = runtime(active=True)
stremio = SimpleNamespace(
    source="AIOStreams",
    fps=23.976,
    immersive_audio=None,
)
assert other.continue_cinema_session(stremio) is True
assert other.nuvio_audio_keepalive.stops == 1
assert other.restore.reconnects == 0

print("✓ The managed silent output stops when playback is not Nuvio")

mpc_hc = runtime(
    active=False,
    transition={
        "status": "switched",
        "changed": True,
    },
)
mpc_hc_request = SimpleNamespace(
    source="MPC-HC",
    fps=23.976,
    immersive_audio="DTS:X",
)
assert mpc_hc.continue_cinema_session(mpc_hc_request) is True
assert mpc_hc.restore.reconnects == 1
assert mpc_hc.history.results[-1]["audio_reconnected"] is True

print(
    "✓ MPC-HC refreshes the HDMI link after a same-rate Windows "
    "spatial-audio change"
)
print()
print("✓ Nuvio audio handover test passed")
