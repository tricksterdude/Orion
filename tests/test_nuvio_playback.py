import time

from app.nuvio_bridge import (
    NuvioPlaybackTelemetry,
    NuvioStreamRegistry,
    java_string_hash,
)
from app.providers.playback.nuvio import NuvioPlaybackProvider


print("=" * 60)
print("NUVIO PLAYBACK PROVIDER TEST")
print("=" * 60)
print()


class Controller:

    def __init__(self, running=False):
        self.running = running

    @staticmethod
    def is_installed():
        return True

    @staticmethod
    def playback_detection_supported():
        return True

    def is_running(self):
        return self.running


class Probe:

    def __init__(self, expected_urls):
        self.expected_urls = set(expected_urls)

    def analyse(self, selected):
        assert selected["url"] in self.expected_urls
        return {
            "filename": "Cinema.Test.mkv",
            "source_host": "media.invalid",
            "fps": 23.976,
            "width": 3840,
            "height": 2160,
            "codec": "hevc",
            "hdr": True,
            "dolby_vision": True,
            "dynamic_range": "Dolby Vision",
            "audio_codec": "Dolby TrueHD",
            "audio_profile": "Dolby TrueHD + Dolby Atmos",
            "immersive_audio": "Dolby Atmos",
            "audio_channels": "7.1",
        }


class AnalysisStatus:

    def __init__(self):
        self.events = []

    def analysing(self, player):
        self.events.append(("analysing", player))

    def succeeded(self, player):
        self.events.append(("succeeded", player))

    def failed(self, player):
        self.events.append(("failed", player))


class FailingProbe:

    @staticmethod
    def analyse(selected):
        raise RuntimeError(
            "private signed URL must not reach the dashboard"
        )


def wait_for(predicate, timeout=2):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)

    return False


registry = NuvioStreamRegistry()
now = [100.0]
telemetry = NuvioPlaybackTelemetry(
    registry=registry,
    clock=lambda: now[0],
)
requests = []
stops = []
stream_url = "https://media.invalid/temporary/signed/url"
next_url = "https://media.invalid/temporary/signed/next"
registry.remember(
    "movie",
    "tt7654321",
    [
        {
            "url": stream_url,
            "behaviorHints": {
                "filename": "Cinema.Test.mkv"
            },
        }
    ],
)

provider = NuvioPlaybackProvider(
    object(),
    requests.append,
    lambda: stops.append(True),
    telemetry=telemetry,
    controller=Controller(),
    probe=Probe([stream_url, next_url]),
)
assert provider.is_available() is True
provider.start()

telemetry.consume(
    "Debug: (StreamsRepo) Found 4 addons for stream "
    "type=movie id=tt7654321"
)
telemetry.consume(
    "Debug: (NativePlayerControls) attach requested "
    f"source=scheme=https length={len(stream_url)} "
    f"hash={java_string_hash(stream_url)} headers=0"
)
time.sleep(0.1)
assert requests == []

telemetry.consume(
    "Debug: (NativePlayerControls) updateControls "
    "title=Cinema Test pos=1 duration=7200"
)

assert wait_for(lambda: len(requests) == 1)
request = requests[0]
assert request.source == "Nuvio via AIOStreams"
assert request.content_type == "movie"
assert request.fps == 23.976
assert request.resolution == "3840x2160"
assert request.immersive_audio == "Dolby Atmos"
assert request.title == "Cinema.Test.mkv"
assert request.filename == "Cinema.Test.mkv"

print("✓ Exact bridged selection is converted into cinema metadata")

failure_registry = NuvioStreamRegistry()
failure_telemetry = NuvioPlaybackTelemetry(
    registry=failure_registry,
)
failure_status = AnalysisStatus()
failure_url = "https://private.invalid/signed/secret"
failure_registry.remember(
    "movie",
    "tt0000001",
    [{"url": failure_url}],
)
failing_provider = NuvioPlaybackProvider(
    object(),
    lambda request: None,
    lambda: None,
    telemetry=failure_telemetry,
    controller=Controller(),
    probe=FailingProbe(),
    analysis_status=failure_status,
)
failing_provider.start()
failure_telemetry.consume(
    "Debug: (StreamsRepo) Found 1 addons for stream "
    "type=movie id=tt0000001"
)
failure_telemetry.consume(
    "Debug: (NativePlayerControls) attach requested "
    f"source=scheme=https length={len(failure_url)} "
    f"hash={java_string_hash(failure_url)} headers=0"
)
failure_telemetry.consume(
    "Debug: (NativePlayerControls) updateControls "
    "title=Failure Test pos=1 duration=7200"
)

assert wait_for(
    lambda: failure_status.events[-1:] == [("failed", "Nuvio")]
)
assert failure_status.events == [
    ("analysing", "Nuvio"),
    ("failed", "Nuvio"),
]
failing_provider.stop()

print("✓ Failed Nuvio analysis is published for the dashboard")

now[0] += telemetry.HANDOVER_GRACE_SECONDS + 0.1
telemetry.consume(
    "Debug: (NativePlayerControls) pre-navigation "
    "dispose completed handle=1"
)

now[0] += 8.0
registry.remember(
    "series",
    "tt7654321:1:2",
    [{"url": next_url}],
)
telemetry.consume(
    "Debug: (NativePlayerControls) attach requested "
    f"source=scheme=https length={len(next_url)} "
    f"hash={java_string_hash(next_url)} headers=0"
)

assert wait_for(lambda: len(requests) == 2)
assert requests[1].content_type == "episode"
assert stops == []

# Nuvio can report completion for the old player after the new episode
# is already playing.  It must be ignored.
telemetry.consume(
    "Debug: (NativePlayerControls) pre-navigation "
    "dispose completed handle=1"
)
time.sleep(0.1)
assert len(requests) == 2
assert stops == []

print("✓ Native next episode continues without optional console events")

now[0] += telemetry.HANDOVER_GRACE_SECONDS + 0.1
telemetry.consume(
    "Debug: (NativePlayerControls) pre-navigation "
    "dispose completed handle=2"
)
now[0] += telemetry.HANDOVER_GRACE_SECONDS + 0.1
assert wait_for(lambda: stops == [True])
provider.stop()

print("✓ Nuvio stop restores Orion's cinema session")

# A restart mid-playback has nothing live to poll the way Jellyfin or
# AIOStreams do, so it must rejoin from a saved checkpoint instead -
# but only while Nuvio itself is confirmed still running.
import json
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as tmp:
    checkpoint_path = Path(tmp) / "nuvio_playback_recovery.json"
    checkpoint_path.write_text(
        json.dumps(
            {
                "version": 1,
                "saved_at": time.time(),
                "selected": {
                    "url": stream_url,
                    "filename": "Cinema.Test.mkv",
                    "content_type": "movie",
                    "content_id": "tt7654321",
                },
            }
        ),
        encoding="utf-8",
    )

    fresh_telemetry = NuvioPlaybackTelemetry(
        registry=NuvioStreamRegistry(),
        checkpoint_path=checkpoint_path,
    )
    recovered_requests = []

    not_running_provider = NuvioPlaybackProvider(
        object(),
        recovered_requests.append,
        lambda: None,
        telemetry=fresh_telemetry,
        controller=Controller(running=False),
        probe=Probe([stream_url, next_url]),
    )
    not_running_provider.start()
    time.sleep(0.2)
    assert recovered_requests == []
    not_running_provider.stop()

    print(
        "✓ A saved checkpoint is ignored while Nuvio itself "
        "isn't confirmed running"
    )

    recovering_provider = NuvioPlaybackProvider(
        object(),
        recovered_requests.append,
        lambda: None,
        telemetry=fresh_telemetry,
        controller=Controller(running=True),
        probe=Probe([stream_url, next_url]),
    )
    recovering_provider.start()

    assert wait_for(lambda: len(recovered_requests) == 1)
    recovered_request = recovered_requests[0]
    assert recovered_request.filename == "Cinema.Test.mkv"
    assert recovered_request.title == "Cinema.Test.mkv"
    assert recovered_request.immersive_audio == "Dolby Atmos"
    recovering_provider.stop()

    print(
        "✓ Nuvio's own detection never has a real title, only "
        "technical file metadata - the filename is set as the title "
        "too, so Now Playing (title == filename triggers "
        "attach_metadata()'s existing filename cleanup) shows "
        "something instead of nothing"
    )

    print(
        "✓ An already-playing Nuvio session is rejoined from a "
        "saved checkpoint after Orion restarts"
    )

# Resume can attach to a remembered stream before the bridge's own
# refetch of that title's streams has completed - unlike a fresh manual
# selection, which necessarily waits for that response before the user
# can pick anything. Without a retry, that attach would never be
# matched, since nothing had been recorded for its fingerprint yet.
resume_registry = NuvioStreamRegistry()
resume_now = [200.0]
resume_telemetry = NuvioPlaybackTelemetry(
    registry=resume_registry,
    clock=lambda: resume_now[0],
)
resume_requests = []
resume_url = "https://media.invalid/resumed/signed/url"

resume_provider = NuvioPlaybackProvider(
    object(),
    resume_requests.append,
    lambda: None,
    telemetry=resume_telemetry,
    controller=Controller(),
    probe=Probe([resume_url]),
)
resume_provider.start()

resume_telemetry.consume(
    "Debug: (StreamsRepo) Found 2 addons for stream "
    "type=movie id=tt9999999"
)
resume_telemetry.consume(
    "Debug: (NativePlayerControls) attach requested "
    f"source=scheme=https length={len(resume_url)} "
    f"hash={java_string_hash(resume_url)} headers=0"
)

time.sleep(0.1)
assert resume_requests == []

# The bridge's refetch of this title's streams only completes now,
# after Nuvio already attached to the resumed stream.
resume_registry.remember(
    "movie",
    "tt9999999",
    [
        {
            "url": resume_url,
            "behaviorHints": {
                "filename": "Resumed.Cinema.Test.mkv"
            },
        }
    ],
)

resume_telemetry.consume(
    "Debug: (NativePlayerControls) updateControls "
    "title=Cinema Test pos=1 duration=7200"
)

assert wait_for(lambda: len(resume_requests) == 1)
resume_provider.stop()

print(
    "✓ Resume is matched once the bridge catches up, even though "
    "it attached before the fingerprint was recorded"
)

print()
print("✓ Nuvio playback provider test passed")
