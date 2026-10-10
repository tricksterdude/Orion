"""Closing Stremio (or its background service) must not start the stop
countdown for a film playing in Plex, Jellyfin, Emby or Kodi."""

from app.api.models import PlaybackRequest
from app.runtime import OrionRuntime


def fake_runtime():
    runtime = OrionRuntime.__new__(OrionRuntime)
    runtime.pending_stop_deadline = None
    runtime.current_content_type = None
    runtime.last_request_received_at = None
    events = []
    runtime.start_playback_session = lambda: events.append("start")
    runtime.begin_cinema_session = lambda request: True
    runtime.continue_cinema_session = lambda request: True
    runtime.stop_playback_session = lambda reason="player": events.append(
        ("stop", reason)
    )
    runtime._stop_grace_seconds = lambda: 10
    return runtime, events


def begin(runtime, source):
    runtime.last_request_received_at = 0
    return runtime._advance_playback(
        {"started": False, "stopped": False},
        False,
        PlaybackRequest(content_type="movie", source=source),
        False,
        False,
        0,
    )


def stremio_closed(runtime, state, now=1, provider_stopped=False):
    runtime.last_request_received_at = None
    return runtime._advance_playback(
        {"started": False, "stopped": True},
        provider_stopped,
        None,
        *state,
        now,
    )


for source in ("Plex", "Jellyfin", "Emby", "Kodi", " plex "):
    runtime, events = fake_runtime()
    state = begin(runtime, source)
    state = stremio_closed(runtime, state)
    assert runtime.pending_stop_deadline is None, source

print("✓ Closing Stremio does not start a stop countdown for Plex, "
      "Jellyfin, Emby or Kodi")

for source in (None, "AIOStreams", "mpv", "VLC", "Nuvio via AIOStreams"):
    runtime, events = fake_runtime()
    state = begin(runtime, source)
    state = stremio_closed(runtime, state)
    assert runtime.pending_stop_deadline == 11, source

print("✓ Stremio, its providers and its external players still stop when "
      "Stremio closes")

runtime, events = fake_runtime()
state = begin(runtime, "Plex")
state = stremio_closed(runtime, state, provider_stopped=True)
assert runtime.pending_stop_deadline == 11

print("✓ The Plex provider's own stop still counts")

print()
print("✓ Stremio close vs other players test passed")
