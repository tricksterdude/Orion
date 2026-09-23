from types import SimpleNamespace

from app.runtime import OrionRuntime


print("=" * 60)
print("ORION SIMULATED PLAYBACK CYCLE TEST")
print("=" * 60)
print()


events = []


class FakeRestore:

    def save(self):

        events.append("checkpoint:120")
        return True

    def restore(self):

        events.append("display:120")
        return True

    def reconnect(self):

        events.append("display:reconnect")
        return True


class FakeEngine:

    def playback_started(self):

        events.append("playback:started")

    def begin_cinema(self, fps):

        events.append(f"display:{fps}")

        mode = SimpleNamespace(
            width=3840,
            height=2160,
            bits=32,
            refresh=23,
        )

        return {
            "current_refresh": 120,
            "target_refresh": 23,
            "switched": True,
            "current": mode,
            "target": mode,
        }

    def playback_stopped(self):

        events.append("playback:stopped")


class FakeHistory:

    def start(self):

        events.append("history:started")

    def record_display_checkpoint(self, saved):

        events.append(
            f"timeline:display-checkpoint:{saved}"
        )

    def attach_metadata(self, request, result=None):

        events.append(
            f"metadata:{request.source}:{request.fps}"
        )

        assert result["target_refresh"] == 23

    def finish(self, restored, continued=False):

        events.append(
            f"history:restored:{restored}:continued:{continued}"
        )

    def attach_audio_control(self, result):

        events.append(
            f"audio-control:{result['status']}"
        )

    def attach_audio_restoration(self, restored):

        events.append(
            f"audio-restored:{restored}"
        )

    def attach_receiver_control(self, result):

        events.append(
            f"receiver-control:{result['status']}"
        )

    def attach_receiver_restoration(self, restored):

        events.append(
            f"receiver-restored:{restored}"
        )

    def record_playback_stopped(self, reason):

        events.append(
            f"timeline:playback-stopped:{reason}"
        )

    def attach_display_restoration(
        self,
        restored,
        required,
    ):

        events.append(
            "timeline:display-restored:"
            f"{restored}:required:{required}"
        )


class FakeSpatialAudio:

    def begin(self, request):

        events.append(
            f"audio:{request.immersive_audio}"
        )

        return {
            "status": "switched",
            "changed": True,
        }

    def restore(self):

        events.append("audio:previous")

        return True

    def transition(self, request, release_plain=False):

        events.append(
            f"audio-transition:{request.immersive_audio}"
        )

        return {
            "status": "current",
            "changed": False,
        }


class FakeReceiverCoordinator:

    def begin(self, request=None):

        events.append("receiver:prepared")

        return {
            "status": "prepared",
            "changed": True,
            "actions": ["input"],
        }

    def restore(self):

        events.append("receiver:previous")
        return True

    def intended_state(self):

        return {"selected_input": "GAME"}


class FakeStateMonitor:

    def begin(self, receiver=None):

        events.append(
            f"state:begin:{receiver['selected_input']}"
        )

    def update_intent(
        self,
        cinema=None,
        audio=None,
        handover=False,
        display_player_managed=None,
    ):

        target = cinema.get("target") if cinema else None
        events.append(
            "state:update:"
            f"{getattr(target, 'refresh', None)}:"
            f"{audio['status']}"
        )

    def end(self):

        events.append("state:end")


class FakeProviders:

    def reset(self):

        events.append("providers:reset")


runtime = OrionRuntime.__new__(OrionRuntime)
runtime.restore = FakeRestore()
runtime.engine = FakeEngine()
runtime.history = FakeHistory()
runtime.spatial_audio = FakeSpatialAudio()
runtime.receiver_coordinator = FakeReceiverCoordinator()
runtime.state_monitor = FakeStateMonitor()
runtime.providers = FakeProviders()
runtime.display_checkpoint_ready = False
runtime.clear_playback_requests = (
    lambda: events.append("requests:cleared")
)

request = SimpleNamespace(
    source="AIOStreams",
    fps=23.976,
    immersive_audio="Dolby Atmos",
)

assert runtime.start_playback_session() is True
assert runtime.begin_cinema_session(request) is True

next_request = SimpleNamespace(
    source="Nuvio via AIOStreams",
    fps=23.976,
    immersive_audio="Dolby Atmos",
)

assert runtime.continue_cinema_session(next_request) is True
runtime.stop_playback_session()

assert events == [
    "playback:started",
    "checkpoint:120",
    "history:started",
    "timeline:display-checkpoint:True",
    "receiver:prepared",
    "receiver-control:prepared",
    "state:begin:GAME",
    "audio:Dolby Atmos",
    "display:23.976",
    "metadata:AIOStreams:23.976",
    "audio-control:switched",
    "state:update:23:switched",
    "history:restored:None:continued:True",
    "history:started",
    "receiver-control:retained",
    "audio-transition:Dolby Atmos",
    "display:23.976",
    "display:reconnect",
    "metadata:Nuvio via AIOStreams:23.976",
    "audio-control:current",
    "state:update:23:current",
    "state:end",
    "timeline:playback-stopped:player",
    "display:120",
    "timeline:display-restored:True:required:True",
    "audio:previous",
    "receiver:previous",
    "audio-restored:True",
    "receiver-restored:True",
    "history:restored:True:continued:False",
    "playback:stopped",
    "requests:cleared",
    "providers:reset",
]

assert runtime.display_checkpoint_ready is False

print("✓ 120 Hz desktop checkpoint is saved before switching")
print("✓ AIOStreams 23.976 FPS metadata drives cinema mode")
print("✓ Next-title handover retains display, audio and AVR checkpoints")
print("✓ Playback stop restores 120 Hz and records restoration")
print("✓ Spatial audio switches per stream and restores afterwards")
print("✓ AVR preparation is recorded before stream analysis")
print("✓ Provider and playback state are reset cleanly")
print()
print("✓ Orion simulated playback cycle test passed")
