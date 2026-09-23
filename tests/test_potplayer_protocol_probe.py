import ctypes
import os
import tempfile
from pathlib import Path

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
    WindowsPotPlayerTransport,
    decode_filename_reply,
    observe_protocol,
    path_evidence,
    signed_pointer_value,
)


print("POTPLAYER PROTOCOL PROBE TEST")
print("==============================")


class FakeTransport:

    def __init__(self, values, reply):
        self.values = {
            command: list(results)
            for command, results in values.items()
        }
        self.reply = reply
        self.queries = []

    def query(self, hwnd, command):
        self.queries.append((hwnd, command))
        return self.values[command].pop(0)

    def query_filename(self, hwnd):
        self.queries.append((hwnd, POT_GET_PLAYFILE_NAME))
        return self.reply


target = PlayerWindow(
    hwnd=123,
    process_id=456,
    process_name="PotPlayerMini64.exe",
    executable=r"C:\Program Files\DAUM\PotPlayer\PotPlayerMini64.exe",
    file_version="1.7.23122.0",
    window_class="PotPlayer64",
)

pointer_bits = 8 * ctypes.sizeof(ctypes.c_void_p)
assert signed_pointer_value((1 << pointer_bits) - 1) == -1

with tempfile.TemporaryDirectory() as directory:
    media = Path(directory) / "known-video.mkv"
    media.write_bytes(b"safe fixture")
    reply = CopyDataReply(
        sender_hwnd=target.hwnd,
        data_type=POT_GET_PLAYFILE_NAME,
        payload=(str(media) + "\0").encode("utf-8"),
    )
    transport = FakeTransport(
        {
            POT_GET_PLAY_STATUS: [2, 2],
            POT_GET_TOTAL_TIME: [120_000],
            POT_GET_PROGRESS_TIME: [15_000],
            POT_GET_CURRENT_TIME: [15_000],
            POT_GET_VIDEO_WIDTH: [1920],
            POT_GET_VIDEO_HEIGHT: [1080],
            POT_GET_VIDEO_FPS: [23_976],
        },
        reply,
    )
    report = observe_protocol(
        transport,
        target,
        expected_file=media,
    )

assert report["observation_only"] is True
assert report["active_candidate"] is True
assert report["trustworthy_candidate"] is True
assert report["path"] == {
    "present": True,
    "absolute": True,
    "normal_file_path": True,
    "exists": True,
    "is_file": True,
    "name": "known-video.mkv",
    "matches_expected": True,
}
assert "executable" not in report["target"]
assert transport.queries == [
    (123, POT_GET_PLAY_STATUS),
    (123, POT_GET_TOTAL_TIME),
    (123, POT_GET_PROGRESS_TIME),
    (123, POT_GET_CURRENT_TIME),
    (123, POT_GET_VIDEO_WIDTH),
    (123, POT_GET_VIDEO_HEIGHT),
    (123, POT_GET_VIDEO_FPS),
    (123, POT_GET_PLAYFILE_NAME),
    (123, POT_GET_PLAY_STATUS),
]
print("✓ A consistent running file produces privacy-safe candidate evidence")

paused_transport = FakeTransport(
    {
        POT_GET_PLAY_STATUS: [1, 1],
        POT_GET_TOTAL_TIME: [0],
        POT_GET_PROGRESS_TIME: [0],
        POT_GET_CURRENT_TIME: [0],
        POT_GET_VIDEO_WIDTH: [0],
        POT_GET_VIDEO_HEIGHT: [0],
        POT_GET_VIDEO_FPS: [0],
    },
    CopyDataReply(
        sender_hwnd=0,
        data_type=POT_GET_PLAYFILE_NAME,
        payload=b"C:\\Media\\missing.mkv",
    ),
)
paused_report = observe_protocol(paused_transport, target)
assert paused_report["active_candidate"] is True
assert paused_report["trustworthy_candidate"] is False
assert paused_report["path"]["exists"] is False
print("✓ A missing file fails closed even when Paused is reported")

changing_transport = FakeTransport(
    {
        POT_GET_PLAY_STATUS: [2, 0],
        POT_GET_TOTAL_TIME: [120_000],
        POT_GET_PROGRESS_TIME: [15_000],
        POT_GET_CURRENT_TIME: [15_000],
        POT_GET_VIDEO_WIDTH: [1920],
        POT_GET_VIDEO_HEIGHT: [1080],
        POT_GET_VIDEO_FPS: [23_976],
    },
    CopyDataReply(
        sender_hwnd=123,
        data_type=POT_GET_PLAYFILE_NAME,
        payload=b"C:\\Media\\movie.mkv",
    ),
)
changing_report = observe_protocol(changing_transport, target)
assert changing_report["active_candidate"] is False
assert changing_report["trustworthy_candidate"] is False
print("✓ A state change during the callback fails closed")

idle_transport = FakeTransport(
    {
        POT_GET_PLAY_STATUS: [-1, -1],
        POT_GET_TOTAL_TIME: [0],
        POT_GET_PROGRESS_TIME: [0],
        POT_GET_CURRENT_TIME: [0],
        POT_GET_VIDEO_WIDTH: [0],
        POT_GET_VIDEO_HEIGHT: [0],
        POT_GET_VIDEO_FPS: [0],
    },
    CopyDataReply(
        sender_hwnd=123,
        data_type=POT_GET_PLAYFILE_NAME,
        payload=b"",
    ),
)
idle_report = observe_protocol(idle_transport, target)
assert idle_report["active_candidate"] is False
assert idle_report["trustworthy_candidate"] is False
assert idle_report["path"]["present"] is False
print("✓ An inactive empty filename callback is recorded without becoming playback")

for reply in (
    None,
    CopyDataReply(123, 0x9999, b"C:\\Media\\movie.mkv"),
    CopyDataReply(999, POT_GET_PLAYFILE_NAME, b"C:\\Media\\movie.mkv"),
    CopyDataReply(123, POT_GET_PLAYFILE_NAME, b""),
    CopyDataReply(123, POT_GET_PLAYFILE_NAME, b"bad\0path"),
    CopyDataReply(123, POT_GET_PLAYFILE_NAME, b"\xff"),
):
    try:
        decode_filename_reply(reply, 123)
    except ProbeError:
        pass
    else:
        raise AssertionError(f"Invalid callback was accepted: {reply!r}")

print("✓ Missing, foreign, malformed and non-UTF-8 callbacks fail closed")


class AlwaysExistingPath:

    def __init__(self, value):
        self.value = value

    def exists(self):
        return True

    def is_file(self):
        return True


for invalid in (
    "movie.mkv",
    "https://example.invalid/movie.mkv",
    r"\\.\PhysicalDrive0",
    r"\\?\GLOBALROOT\Device\HarddiskVolume1\movie.mkv",
):
    evidence = path_evidence(invalid, path_api=AlwaysExistingPath)
    assert evidence.normal_file_path is False

assert path_evidence(
    r"C:\Media\movie.mkv",
    path_api=AlwaysExistingPath,
).normal_file_path is True
assert path_evidence(
    r"\\server\share\movie.mkv",
    path_api=AlwaysExistingPath,
).normal_file_path is True
print("✓ Relative, URL and device paths are rejected; drive/UNC paths remain valid")

receiver = WindowsPotPlayerTransport()
try:
    assert receiver._receiver_hwnd
finally:
    receiver.close()
receiver = WindowsPotPlayerTransport()
try:
    assert receiver._receiver_hwnd
finally:
    receiver.close()
print("✓ Private 64-bit callback windows can be opened repeatedly")


assert os.name == "nt", "The authoritative safe suite runs on Windows."
print("✓ PotPlayer protocol probe test passed")
