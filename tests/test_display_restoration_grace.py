from types import SimpleNamespace

from app.api.models import PlaybackRequest
from app.media_manager import MediaManager
from app.runtime import OrionRuntime


def cycle(runtime, now, request=None, stopped=False, started=False, state=(False, False), received_at=None):
    runtime.last_request_received_at = received_at
    return runtime._advance_playback(
        {"started": started, "stopped": stopped},
        False,
        request,
        *state,
        now,
    )


def fake_runtime():
    runtime = OrionRuntime.__new__(OrionRuntime)
    runtime.pending_stop_deadline = None
    runtime.current_content_type = None
    runtime.last_request_received_at = None
    events = []
    runtime.start_playback_session = lambda: events.append("start")
    runtime.begin_cinema_session = lambda request: events.append(
        ("begin", request.content_type)
    ) or True
    runtime.continue_cinema_session = lambda request: events.append(
        ("continue", request.content_type)
    ) or True
    runtime.stop_playback_session = lambda reason="player": events.append(
        ("stop", reason)
    )
    return runtime, events


manager = MediaManager.__new__(MediaManager)
manager.profile = SimpleNamespace(playback={
    "episode_stop_grace_seconds": 75,
    "movie_stop_grace_seconds": 7,
    "unknown_stop_grace_seconds": 20,
})
assert manager.stop_grace_seconds("episode") == 75
assert manager.stop_grace_seconds("movie") == 7
assert manager.stop_grace_seconds(None) == 20
manager.profile.playback = {}
assert manager.stop_grace_seconds("episode") == 30
assert manager.stop_grace_seconds("movie") == 10
assert manager.stop_grace_seconds(None) == 8

runtime, events = fake_runtime()
state = cycle(runtime, 0, PlaybackRequest(content_type="episode"), received_at=0)
state = cycle(runtime, 1, stopped=True, state=state)
assert runtime.pending_stop_deadline == 31
state = cycle(runtime, 20, stopped=True, state=state)
assert runtime.pending_stop_deadline == 31
state = cycle(
    runtime, 32, PlaybackRequest(content_type="episode"),
    state=state, received_at=30.5,
)
assert events == ["start", ("begin", "episode"), ("continue", "episode")]
assert runtime.pending_stop_deadline is None
state = cycle(runtime, 40, stopped=True, state=state)
assert runtime.pending_stop_deadline == 70
state = cycle(runtime, 69.9, state=state)
assert ("stop", "player") not in events
state = cycle(runtime, 70, state=state)
assert events[-1] == ("stop", "player")
assert state == (False, False)

runtime, events = fake_runtime()
runtime.media_manager = manager
manager.profile.playback = {
    "episode_stop_grace_seconds": 75,
    "movie_stop_grace_seconds": 7,
    "unknown_stop_grace_seconds": 20,
}
state = cycle(runtime, 0, PlaybackRequest(content_type="episode"), received_at=0)
state = cycle(runtime, 1, stopped=True, state=state)
assert runtime.pending_stop_deadline == 76
state = cycle(runtime, 75, state=state)
assert events.count(("stop", "player")) == 0
state = cycle(runtime, 76, state=state)
assert events.count(("stop", "player")) == 1

runtime, events = fake_runtime()
state = cycle(runtime, 0, PlaybackRequest(content_type="movie"), received_at=0)
state = cycle(runtime, 1, stopped=True, state=state)
state = cycle(runtime, 11, started=True, state=state)
assert events == [
    "start", ("begin", "movie"), ("stop", "player"), "start",
]
assert runtime.pending_stop_deadline is None
state = cycle(runtime, 12, state=state)
assert events.count(("stop", "player")) == 1

runtime, events = fake_runtime()
state = cycle(runtime, 0, PlaybackRequest(content_type="movie"), received_at=0)
state = cycle(runtime, 1, stopped=True, state=state)
assert runtime.pending_stop_deadline == 11
state = cycle(runtime, 4, started=True, state=state)
assert runtime.pending_stop_deadline is None
state = cycle(runtime, 8, stopped=True, state=state)
assert runtime.pending_stop_deadline == 18
state = cycle(runtime, 18, state=state)
assert events.count(("stop", "player")) == 1

runtime, events = fake_runtime()
state = cycle(runtime, 0, PlaybackRequest(), received_at=0)
state = cycle(runtime, 1, stopped=True, state=state)
assert runtime.pending_stop_deadline == 9
state = cycle(runtime, 9, state=state)
assert events[-1] == ("stop", "player")

runtime, events = fake_runtime()
state = cycle(runtime, 0, PlaybackRequest(content_type="episode"), received_at=0)
state = cycle(runtime, 1, stopped=True, state=state)
state = cycle(runtime, 32, PlaybackRequest(content_type="movie"), state=state, received_at=31.5)
assert events == [
    "start", ("begin", "episode"),
    ("stop", "player"), "start", ("begin", "movie"),
]

runtime, events = fake_runtime()
state = cycle(runtime, 0, PlaybackRequest(content_type="movie"), received_at=0)
state = cycle(runtime, 1, PlaybackRequest(content_type="episode"), state=state, received_at=1)
assert events == ["start", ("begin", "movie"), ("continue", "episode")]


class Restore:
    def __init__(self, release_succeeds=True):
        self.release_succeeds = release_succeeds
        self.restores = 0
        self.releases = 0

    def has_saved_mode(self):
        return True

    def restore(self):
        self.restores += 1
        return True

    def release(self):
        self.releases += 1
        return self.release_succeeds


class Component:
    def __init__(self):
        self.restores = 0

    def restore(self):
        self.restores += 1
        return True


class History:
    def __init__(self):
        self.finished = []
        self.retained = 0

    def attach_display_retained(self):
        self.retained += 1

    def finish(self, result):
        self.finished.append(result)


def stop_runtime(reason, release_succeeds=True):
    runtime = OrionRuntime.__new__(OrionRuntime)
    runtime.restore = Restore(release_succeeds)
    runtime.spatial_audio = Component()
    runtime.receiver_coordinator = Component()
    runtime.history = History()
    runtime.engine = SimpleNamespace(playback_stopped=lambda: None)
    runtime.providers = SimpleNamespace(reset=lambda: None)
    runtime.clear_playback_requests = lambda: None
    runtime.display_checkpoint_ready = True
    runtime.player_managed_display = False
    runtime.media_manager = SimpleNamespace(
        restore_desktop_enabled=lambda: False
    )
    runtime.stop_playback_session(reason)
    return runtime


runtime = stop_runtime("player")
assert runtime.restore.releases == 1
assert runtime.restore.restores == 0
assert runtime.history.retained == 1
assert runtime.history.finished == [None]
assert runtime.spatial_audio.restores == 1
assert runtime.receiver_coordinator.restores == 1

runtime = stop_runtime("shutdown")
assert runtime.restore.releases == 0
assert runtime.restore.restores == 1
assert runtime.history.finished == [True]

runtime = stop_runtime("player", release_succeeds=False)
assert runtime.restore.releases == 1
assert runtime.restore.restores == 1
assert runtime.history.retained == 0

print("✓ Display restoration grace, metadata handover, and stop safety passed")
