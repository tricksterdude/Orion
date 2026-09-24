import tempfile
from pathlib import Path

from app.potplayer_controller import PotPlayerController
from app.potplayer_protocol import (
    CopyDataReply,
    POT_GET_CURRENT_TIME,
    POT_GET_PLAYFILE_NAME,
    POT_GET_PLAY_STATUS,
    POT_GET_PROGRESS_TIME,
    POT_GET_TOTAL_TIME,
    POT_GET_VIDEO_FPS,
    POT_GET_VIDEO_HEIGHT,
    POT_GET_VIDEO_WIDTH,
    PlayerWindow,
    ProbeError,
)


print("POTPLAYER CONTROLLER TEST")
print("=========================")


class Configuration:
    def read(self, _kind):
        return {
            "playback": {
                "potplayer_display_refresh_managed": True,
                "potplayer_audio_passthrough": True,
            }
        }


class Transport:
    def __init__(self, path, states=(2, 2)):
        self.path = path
        self.values = {
            POT_GET_PLAY_STATUS: list(states),
            POT_GET_TOTAL_TIME: [30_000],
            POT_GET_PROGRESS_TIME: [4_000],
            POT_GET_CURRENT_TIME: [4_000],
            POT_GET_VIDEO_WIDTH: [1920],
            POT_GET_VIDEO_HEIGHT: [1080],
            POT_GET_VIDEO_FPS: [24_000],
        }
        self.closed = False

    def query(self, _hwnd, command):
        return self.values[command].pop(0)

    def query_filename(self, hwnd):
        return CopyDataReply(
            hwnd,
            POT_GET_PLAYFILE_NAME,
            str(self.path).encode("utf-8"),
        )

    def close(self):
        self.closed = True


def target(version="1.7.23122.0"):
    return PlayerWindow(
        hwnd=12,
        process_id=34,
        process_name="PotPlayerMini64.exe",
        executable=r"C:\Program Files\DAUM\PotPlayer\PotPlayerMini64.exe",
        file_version=version,
        window_class="PotPlayer64",
    )


with tempfile.TemporaryDirectory() as directory:
    media = Path(directory) / "movie.mkv"
    media.write_bytes(b"fixture")
    transport = Transport(media)
    controller = PotPlayerController(
        configuration=Configuration(),
        discoverer=target,
        transport_factory=lambda: transport,
        platform_name="nt",
    )
    payload = controller.now_playing()

assert payload is not None, controller._last_reason
assert payload["path"] == str(media)
assert payload["file"] == "movie.mkv"
assert payload["state"] == 2
assert payload["display_refresh_managed"] is True
assert payload["audio_passthrough"] is True
assert payload["selected_audio_index"] is None
assert transport.closed is True
print("✓ A verified single active instance returns one real local file")

with tempfile.TemporaryDirectory() as directory:
    media = Path(directory) / "movie.mkv"
    media.write_bytes(b"fixture")
    transport = Transport(media, states=(2, 1))
    controller = PotPlayerController(
        discoverer=target,
        transport_factory=lambda: transport,
        platform_name="nt",
    )
    assert controller.now_playing() is None
    assert "changed state" in controller._last_reason

print("✓ A play-state race fails closed")

controller = PotPlayerController(
    discoverer=lambda: target("9.9.9.9"),
    transport_factory=lambda: (_ for _ in ()).throw(
        AssertionError("transport must not start")
    ),
    platform_name="nt",
)
assert controller.is_reachable() is False
assert "not been verified" in controller._last_reason
print("✓ An unverified PotPlayer build fails before protocol access")

controller = PotPlayerController(
    discoverer=lambda: (_ for _ in ()).throw(
        ProbeError("Multiple PotPlayer processes are running; refusing ambiguity.")
    ),
    platform_name="nt",
)
assert controller.now_playing() is None
assert "Multiple PotPlayer processes" in controller._last_reason
print("✓ Multiple instances fail closed")

assert PotPlayerController(platform_name="posix").is_configured() is False
print("✓ The provider is Windows-only")
