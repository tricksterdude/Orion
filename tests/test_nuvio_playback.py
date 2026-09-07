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

    @staticmethod
    def is_installed():
        return True

    @staticmethod
    def playback_detection_supported():
        return True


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
assert request.fps == 23.976
assert request.resolution == "3840x2160"
assert request.immersive_audio == "Dolby Atmos"

print("✓ Exact bridged selection is converted into cinema metadata")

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
    "Debug: (StreamsRepo) Found 4 addons for stream "
    "type=series id=tt7654321:1:2"
)
telemetry.consume(
    "Debug: (NativePlayerControls) attach requested "
    f"source=scheme=https length={len(next_url)} "
    f"hash={java_string_hash(next_url)} headers=0"
)
telemetry.consume(
    "Debug: (NativePlayerControls) updateControls "
    "title=Cinema Test Two pos=1 duration=7200"
)

assert wait_for(lambda: len(requests) == 2)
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

print("✓ Next episode continues without a false playback stop")

now[0] += telemetry.HANDOVER_GRACE_SECONDS + 0.1
telemetry.consume(
    "Debug: (NativePlayerControls) pre-navigation "
    "dispose completed handle=2"
)
now[0] += telemetry.HANDOVER_GRACE_SECONDS + 0.1
assert wait_for(lambda: stops == [True])
provider.stop()

print("✓ Nuvio stop restores Orion's cinema session")
print()
print("✓ Nuvio playback provider test passed")
