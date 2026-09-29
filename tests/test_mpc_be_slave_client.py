from pathlib import Path

import ctypes
import threading
import time

from app.mpc_be_slave_client import (
    _CopyDataStruct,
    CMD_GETAUDIOTRACKS,
    CMD_LISTAUDIOTRACKS,
    CMD_SETAUDIOTRACK,
    CMD_SETSUBTITLETRACK,
    CMD_TOGGLEFULLSCREEN,
    decode_params,
    MpcBeSlaveSession,
    parse_audio_tracks,
    selected_audio_track,
    start_shared_slave_session,
    stop_shared_slave_session,
    get_shared_slave_session,
)


print("=" * 60)
print("MPC-BE SLAVE CLIENT (WM_COPYDATA) TEST")
print("=" * 60)
print()
print(
    "This covers only the protocol/parsing logic, read directly from "
    "MPC-BE's own mpcapi.h. The live Win32 message-only-window mechanics "
    "cannot be exercised without a real Windows message loop and a real "
    "MPC-BE process - see docs/mpc-be.md for the required live-test "
    "procedure."
)
print()


assert decode_params("Stereo|5.1 Surround|1") == [
    "Stereo",
    "5.1 Surround",
    "1",
]
assert decode_params("") == [""]
assert decode_params(None) == [""]

print("✓ Pipe-delimited payloads split the way mpcapi.h documents")


names, active = parse_audio_tracks("Stereo (AAC)|5.1 Surround (DTS)|1")
assert names == ["Stereo (AAC)", "5.1 Surround (DTS)"]
assert active == 1

print("✓ A normal track list reports the active index MPC-BE sent")


names, active = parse_audio_tracks("Only Track|0")
assert names == ["Only Track"]
assert active == 0

print("✓ A single-track file with index 0 is not mistaken for 'no tracks'")


for sentinel in ("-1", "-2"):
    names, active = parse_audio_tracks(sentinel)
    assert names == []
    assert active is None

print(
    "✓ MPC-BE's no-tracks/no-file-loaded sentinels (-1/-2) report no "
    "active track, the same convention MPC-HC's JSON status already uses"
)


names, active = parse_audio_tracks("Stereo|5.1 Surround|9")
assert names == ["Stereo", "5.1 Surround"]
assert active is None

print(
    "✓ An out-of-range active index is treated as unknown rather than "
    "crashing or guessing a track"
)


names, active = parse_audio_tracks("Stereo|5.1 Surround|not-a-number")
assert names == ["Stereo", "5.1 Surround"]
assert active is None

print("✓ A malformed active-index field is treated as unknown, not fatal")


index, name = selected_audio_track("Stereo (AAC)|TrueHD Atmos 7.1|1")
assert index == 1
assert name == "TrueHD Atmos 7.1"

index, name = selected_audio_track("-1")
assert index is None
assert name is None

print(
    "✓ selected_audio_track() reduces a raw CMD_LISTAUDIOTRACKS payload "
    "to the (index, name) pair MpcBeController needs"
)


class FakeEnvironment(dict):
    pass


environment = FakeEnvironment(
    {"ProgramFiles": r"C:\DoesNotExist", "ProgramFiles(x86)": r"C:\AlsoNot"}
)
paths = MpcBeSlaveSession.candidate_paths(environment)
assert len(paths) == 3
assert paths[0] == Path(r"C:\DoesNotExist\MPC-BE\mpc-be64.exe")
assert paths[1] == Path(r"C:\DoesNotExist\MPC-BE x64\mpc-be64.exe")
assert paths[2] == Path(r"C:\AlsoNot\MPC-BE\mpc-be.exe")
assert MpcBeSlaveSession.installed_path(environment) is None

print(
    "✓ candidate_paths() checks the real plain \"MPC-BE\" 64-bit folder "
    "(confirmed on Richard's PC), the \"MPC-BE x64\" folder some installer "
    "versions/download sites use, and the 32-bit location; "
    "installed_path() returns None when none exist"
)

class FakeProcess:

    def __init__(self, exit_code=None):

        self.exit_code = exit_code

    def poll(self):

        return self.exit_code


connected = MpcBeSlaveSession()
connected._hwnd = 111
connected._mpc_hwnd = 222
connected._process = FakeProcess(exit_code=None)
assert connected.is_connected() is True

exited = MpcBeSlaveSession()
exited._hwnd = 111
exited._mpc_hwnd = 222
exited._process = FakeProcess(exit_code=0)
assert exited.is_connected() is False

no_handshake = MpcBeSlaveSession()
no_handshake._hwnd = 111
assert no_handshake.is_connected() is False

print(
    "✓ is_connected() also checks the slave-launched MPC-BE process is "
    "still alive, not just that the handshake once completed - a stale "
    "session (MPC-BE closed) is no longer reported as connected"
)


class FakeUser32:

    def __init__(self, sent=True):

        self.sent = sent
        self.calls = []

    def SendMessageTimeoutW(
        self, hwnd, message, wparam, lparam, flags, timeout_ms, result
    ):

        data = ctypes.cast(
            lparam, ctypes.POINTER(_CopyDataStruct)
        ).contents
        param = ""

        if data.lpData and data.cbData:
            raw = ctypes.string_at(data.lpData, data.cbData)
            param = raw.decode("utf-16-le").rstrip("\x00")

        self.calls.append(
            {
                "hwnd": hwnd,
                "message": message,
                "command_id": data.dwData,
                "param": param,
            }
        )
        return 1 if self.sent else 0


not_connected = MpcBeSlaveSession.__new__(MpcBeSlaveSession)
not_connected._hwnd = None
not_connected._mpc_hwnd = None
assert not_connected.toggle_fullscreen() is False

print(
    "✓ toggle_fullscreen() is refused before the handshake has a live "
    "MPC-BE window to send to, not sent into the void"
)

fake_user32 = FakeUser32()
sender = MpcBeSlaveSession.__new__(MpcBeSlaveSession)
sender._hwnd = 111
sender._mpc_hwnd = 222
sender._user32 = fake_user32
assert sender.toggle_fullscreen() is True
assert len(fake_user32.calls) == 1
assert fake_user32.calls[0]["message"] == 0x004A  # WM_COPYDATA
assert fake_user32.calls[0]["command_id"] == CMD_TOGGLEFULLSCREEN

print(
    "✓ toggle_fullscreen() sends CMD_TOGGLEFULLSCREEN via WM_COPYDATA "
    "once connected, fire-and-forget - MPC-BE sends no reply to this "
    "command, unlike the CMD_GET* commands above"
)

failed_send_user32 = FakeUser32(sent=False)
failed_sender = MpcBeSlaveSession.__new__(MpcBeSlaveSession)
failed_sender._hwnd = 111
failed_sender._mpc_hwnd = 222
failed_sender._user32 = failed_send_user32
assert failed_sender.toggle_fullscreen() is False

print(
    "✓ A SendMessageTimeoutW failure (e.g. MPC-BE hung) is reported as "
    "false, not claimed as success"
)

track_user32 = FakeUser32()
track_sender = MpcBeSlaveSession.__new__(MpcBeSlaveSession)
track_sender._hwnd = 111
track_sender._mpc_hwnd = 222
track_sender._user32 = track_user32

assert track_sender.set_audio_track(2) is True
assert track_user32.calls[-1]["command_id"] == CMD_SETAUDIOTRACK
assert track_user32.calls[-1]["param"] == "2"

assert track_sender.set_subtitle_track(-1) is True
assert track_user32.calls[-1]["command_id"] == CMD_SETSUBTITLETRACK
assert track_user32.calls[-1]["param"] == "-1"

print(
    "✓ set_audio_track()/set_subtitle_track() send MPC-BE's own real "
    "CMD_SETAUDIOTRACK/CMD_SETSUBTITLETRACK commands with the track "
    "index as the payload, -1 disabling subtitles per mpcapi.h"
)


class FakeSlaveSession:

    instances = []

    def __init__(self):

        self.connected = False
        self.closed = False
        FakeSlaveSession.instances.append(self)

    def connect(self, timeout=None):

        self.connected = True

    def is_connected(self):

        return self.connected and not self.closed

    def close(self):

        self.closed = True
        self.connected = False


stop_shared_slave_session()
FakeSlaveSession.instances = []

first = start_shared_slave_session(session_factory=FakeSlaveSession)
assert first is FakeSlaveSession.instances[0]
assert first.connected is True
assert get_shared_slave_session() is first

second = start_shared_slave_session(session_factory=FakeSlaveSession)
assert second is first
assert len(FakeSlaveSession.instances) == 1

print(
    "✓ start_shared_slave_session() reuses an already-connected shared "
    "session instead of launching a second MPC-BE instance"
)

first.connected = False

third = start_shared_slave_session(session_factory=FakeSlaveSession)
assert third is not first
assert third is FakeSlaveSession.instances[1]
assert first.closed is True

print(
    "✓ A stale shared session (no longer connected) is closed and "
    "replaced, not silently reused"
)

stop_shared_slave_session()
assert get_shared_slave_session() is None
assert third.closed is True

print(
    "✓ stop_shared_slave_session() closes the live session and clears it"
)


# Real threading.Lock/Event/Thread objects below, same as production -
# only _send() itself is faked (no real Win32 SendMessageTimeoutW), so
# this genuinely exercises _request_lock's serialization, not just the
# parsing logic the rest of this file sticks to.
concurrent_session = MpcBeSlaveSession.__new__(MpcBeSlaveSession)
concurrent_session._hwnd = 111
concurrent_session._mpc_hwnd = 222
concurrent_session._lock = threading.Lock()
concurrent_session._request_lock = threading.Lock()
concurrent_session._events = {}
concurrent_session._responses = {}


def _deliver_reply(session, response_command_id, text, delay):

    def worker():
        time.sleep(delay)
        with session._lock:
            session._responses[response_command_id] = text
            event = session._events.get(response_command_id)
        if event is not None:
            event.set()

    threading.Thread(target=worker, daemon=True).start()
    return True


concurrent_session._send = lambda command_id, param="": _deliver_reply(
    concurrent_session, CMD_LISTAUDIOTRACKS, f"reply-for-{param}", 0.05
)

concurrent_results = {}


def _call_request(name):

    concurrent_results[name] = concurrent_session._request(
        CMD_GETAUDIOTRACKS, CMD_LISTAUDIOTRACKS, param=name, timeout=2.0
    )


caller_a = threading.Thread(target=_call_request, args=("A",))
caller_b = threading.Thread(target=_call_request, args=("B",))
caller_a.start()
caller_b.start()
caller_a.join(timeout=5)
caller_b.join(timeout=5)

assert concurrent_results["A"] == "reply-for-A"
assert concurrent_results["B"] == "reply-for-B"

print(
    "✓ _request_lock serializes two overlapping requests for the same "
    "response_command_id (e.g. the background playback poller and a "
    "mobile-triggered call both listing audio tracks at once) so each "
    "caller gets its own reply, not the other's or a timeout - confirmed "
    "live (2026-09-29) that without this, one caller could silently "
    "clobber the other's entry in self._events and never be woken"
)

print()
print("✓ MPC-BE slave client protocol test passed")
