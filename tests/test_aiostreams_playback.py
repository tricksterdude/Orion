import json
import tempfile
import time
from pathlib import Path

from app.providers.playback.aiostreams import (
    AIOStreamsPlaybackProvider,
)
from app.stremio_bridge import StremioPlaybackTelemetry


def wait_for(predicate, timeout=2):
    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.02)

    return False


print("=" * 60)
print("AIOSTREAMS LOCAL PLAYBACK TEST")
print("=" * 60)
print()

with tempfile.TemporaryDirectory() as folder:

    services_path = (
        Path(folder) / "services.json"
    )
    services_path.write_text(
        json.dumps(
            {
                "services": [
                    {
                        "name": "AIOStreams",
                        "container": "aiostreams",
                        "port": 3500,
                        "url": (
                            "http://localhost:3500"
                        ),
                    },
                    {
                        "name": "UsenetStreamer",
                        "container": (
                            "usenetstreamer"
                        ),
                        "port": 7001,
                        "url": (
                            "http://localhost:7001"
                        ),
                    },
                ]
            }
        ),
        encoding="utf-8",
    )

    provider = AIOStreamsPlaybackProvider(
        session=object(),
        services_path=services_path,
    )

    assert provider._supports_stream_url(
        "https://stream.example/video.mkv"
    )
    assert provider._supports_stream_url(
        "http://localhost:3500/playback/video"
    )
    assert provider._supports_stream_url(
        "http://127.0.0.1:3500/playback/video"
    )
    assert not provider._supports_stream_url(
        "http://localhost:7001/playback/video"
    )
    assert not provider._supports_stream_url(
        "http://127.0.0.1:12460/video"
    )

print("✓ Configured local AIOStreams URLs accepted")
print("✓ Other local service URLs remain ignored")

with tempfile.TemporaryDirectory() as folder:

    provider = AIOStreamsPlaybackProvider(
        session=object(),
        services_path=(
            Path(folder) / "missing.json"
        ),
    )

    assert not provider._supports_stream_url(
        "http://localhost:3500/playback/video"
    )

print("✓ Missing service configuration fails closed")


class FakeProbe:

    def __init__(self, expected_url):

        self.expected_url = expected_url

    def analyse(self, selected):

        assert selected["url"] == self.expected_url

        return {
            "filename": "Cinema.Test.mkv",
            "source_host": "media.invalid",
            "fps": 23.976,
            "width": 1920,
            "height": 1080,
            "codec": "hevc",
            "hdr": False,
            "dolby_vision": False,
        }


# Stremio's shell has no live signal Orion can verify, unlike Jellyfin
# or Nuvio - a single, unambiguous AIOStreams response that stays the
# most recent request past the debounce window is the best available
# approximation, not a confirmed fact.
with tempfile.TemporaryDirectory() as folder:

    services_path = Path(folder) / "services.json"
    services_path.write_text(
        json.dumps(
            {
                "services": [
                    {
                        "name": "AIOStreams",
                        "container": "aiostreams",
                        "port": 3500,
                        "url": "http://localhost:3500",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    now = [100.0]
    telemetry = StremioPlaybackTelemetry(
        clock=lambda: now[0]
    )
    stream_url = "https://stream.example/movie.mkv"
    telemetry.record_request(
        "movie",
        "tt1234567",
        [{"url": stream_url}],
    )

    playback_requests = []
    provider = AIOStreamsPlaybackProvider(
        session=object(),
        on_playback=playback_requests.append,
        services_path=services_path,
        telemetry=telemetry,
    )
    provider.probe = FakeProbe(stream_url)
    provider.start()

    time.sleep(0.2)
    assert playback_requests == []

    now[0] += (
        StremioPlaybackTelemetry.DEBOUNCE_SECONDS
        + 0.1
    )

    assert wait_for(
        lambda: len(playback_requests) == 1
    )
    assert playback_requests[0].source == "AIOStreams"
    assert (
        playback_requests[0].filename
        == "Cinema.Test.mkv"
    )

    provider.stop()

print(
    "✓ A single unambiguous stream is confirmed only "
    "after the debounce window"
)

# AIOStreams offering more than one option leaves no way to know which
# one was actually picked without a real attach signal, so it must
# fail closed rather than guess.
now = [100.0]
ambiguous_telemetry = StremioPlaybackTelemetry(
    clock=lambda: now[0]
)
ambiguous_telemetry.record_request(
    "movie",
    "tt7654321",
    [
        {"url": "https://stream.example/a.mkv"},
        {"url": "https://stream.example/b.mkv"},
    ],
)
now[0] += (
    StremioPlaybackTelemetry.DEBOUNCE_SECONDS + 1
)

assert ambiguous_telemetry.confirmed_selection() is None

print("✓ Multiple stream options are never guessed at")
print()
print("✓ AIOStreams local playback test passed")
