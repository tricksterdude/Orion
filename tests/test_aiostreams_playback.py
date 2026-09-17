import json
import os
import tempfile
from pathlib import Path

from app.providers.playback.aiostreams import (
    AIOStreamsPlaybackProvider,
)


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


class FakePlaybackProbe:

    def __init__(self, active):

        self.active = active

    def playback_active(self):

        return self.active


with tempfile.TemporaryDirectory() as folder:

    provider = AIOStreamsPlaybackProvider(
        session=object(),
        services_path=(
            Path(folder) / "services.json"
        ),
    )
    provider.probe = FakePlaybackProbe(False)

    assert not provider._ready_for_initial_analysis()

    provider.probe.active = True

    assert provider._ready_for_initial_analysis()

    provider._playing = True
    provider.probe.active = False

    assert provider._ready_for_initial_analysis()

    class BrokenPlaybackProbe:

        def playback_active(self):

            raise ConnectionError()

    provider._playing = False
    provider.probe = BrokenPlaybackProbe()

    assert not provider._ready_for_initial_analysis()

print("✓ FFprobe waits for active Stremio playback")

original_local_app_data = os.environ.get(
    "LOCALAPPDATA"
)

try:

    os.environ.pop("LOCALAPPDATA", None)

    missing_path = (
        AIOStreamsPlaybackProvider.stremio_path()
    )

    assert missing_path.name == ""

    with tempfile.TemporaryDirectory() as folder:

        provider = AIOStreamsPlaybackProvider(
            session=object(),
            services_path=(
                Path(folder) / "services.json"
            ),
        )

        assert provider.is_available() is False

    os.environ["LOCALAPPDATA"] = os.path.join(
        "C:\\",
        "Users",
        "streamgaffer",
        "AppData",
        "Local",
    )

    present_path = (
        AIOStreamsPlaybackProvider.stremio_path()
    )

    assert present_path.name == (
        "stremio-shell-ng.exe"
    )
    assert present_path.parts[-3:] == (
        "Programs",
        "Stremio",
        "stremio-shell-ng.exe",
    )

finally:

    if original_local_app_data is None:

        os.environ.pop("LOCALAPPDATA", None)

    else:

        os.environ["LOCALAPPDATA"] = (
            original_local_app_data
        )

print("✓ Missing LOCALAPPDATA does not crash Stremio detection")
print()
print("✓ AIOStreams local playback test passed")
