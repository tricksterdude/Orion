from pathlib import Path

from app.mpc_be_slave_client import (
    decode_params,
    MpcBeSlaveSession,
    parse_audio_tracks,
    selected_audio_track,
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

print()
print("✓ MPC-BE slave client protocol test passed")
