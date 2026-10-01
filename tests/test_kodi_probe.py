import json

import app.technical.kodi_probe as kodi_probe_module
from app.technical.kodi_probe import KodiProbe


print("=" * 60)
print("KODI PROBE TEST")
print("=" * 60)
print()


class FakeCompletedProcess:

    def __init__(self, returncode=0, stdout="", stderr=""):

        self.returncode = returncode
        self.stdout = stdout
        self.stderr = stderr


ATMOS_DOCUMENT = {
    "streams": [
        {
            "codec_type": "video",
            "codec_name": "hevc",
            "width": 3840,
            "height": 2160,
            "avg_frame_rate": "24000/1001",
            "color_transfer": "smpte2084",
            "color_primaries": "bt2020",
            "pix_fmt": "yuv420p10le",
        },
        {
            "codec_type": "audio",
            "codec_name": "truehd",
            "profile": "Dolby TrueHD + Dolby Atmos",
            "channel_layout": "7.1",
            "sample_rate": "48000",
            "disposition": {"default": 1},
        },
    ],
    "format": {"bit_rate": "44278403"},
}


original_run = kodi_probe_module.subprocess.run
original_ffprobe = kodi_probe_module.ffprobe_executable


def fake_subprocess_run(args, **kwargs):

    fake_subprocess_run.calls.append(args)

    return FakeCompletedProcess(
        returncode=fake_subprocess_run.returncode,
        stdout=json.dumps(fake_subprocess_run.document),
        stderr=fake_subprocess_run.stderr,
    )


fake_subprocess_run.calls = []
fake_subprocess_run.returncode = 0
fake_subprocess_run.stderr = ""
fake_subprocess_run.document = ATMOS_DOCUMENT

kodi_probe_module.subprocess.run = fake_subprocess_run
# The tests count every subprocess call, so they must not depend on which
# FFprobe happens to be installed on the machine running them.
kodi_probe_module.ffprobe_executable = lambda: "ffprobe.exe"

try:
    probe = KodiProbe()
    result = probe.analyse("C:\\Media\\Movies\\a-movie.mkv")

    assert fake_subprocess_run.calls[0][-1] == (
        "C:\\Media\\Movies\\a-movie.mkv"
    )
    assert result["fps"] == 23.976
    assert result["hdr"] is True
    assert result["audio_codec"] == "Dolby TrueHD"
    assert result["immersive_audio"] == "Dolby Atmos"
    assert result["audio_channels"] == "7.1"

    print(
        "✓ A real Atmos REMUX's ffprobe document is converted into "
        "confirmed cinema metadata, mirroring Nuvio's own analysis"
    )

    fake_subprocess_run.returncode = 1
    fake_subprocess_run.stderr = "No such file or directory"

    try:
        probe.analyse("C:\\Media\\Movies\\missing.mkv")
        raise AssertionError("A failed ffprobe run was accepted")
    except RuntimeError as error:
        assert "No such file" in str(error)

    print(
        "✓ A failed ffprobe run raises, letting the caller fall back "
        "to Kodi's own reported stream properties"
    )

finally:
    kodi_probe_module.subprocess.run = original_run
    kodi_probe_module.ffprobe_executable = original_ffprobe

MULTI_TRACK_DOCUMENT = {
    "streams": [
        {"codec_type": "video", "codec_name": "h264"},
        {"codec_type": "audio", "codec_name": "truehd"},
        {"codec_type": "audio", "codec_name": "ac3"},
        {"codec_type": "audio", "codec_name": "dts"},
    ],
}

pick = KodiProbe._matching_audio_index

# Kodi's index is used when its reported codec agrees with that track
# (Kodi calls DTS-HD MA "dtshd_ma"; ffprobe calls every DTS flavour "dts").
assert pick(MULTI_TRACK_DOCUMENT, 2, "dtshd_ma") == 2
assert pick(MULTI_TRACK_DOCUMENT, 1, "ac3") == 1
assert pick(MULTI_TRACK_DOCUMENT, 0, None) == 0

# Anything doubtful falls back to the file's default track (None).
assert pick(MULTI_TRACK_DOCUMENT, 2, "ac3") is None
assert pick(MULTI_TRACK_DOCUMENT, 9, "dts") is None
assert pick(MULTI_TRACK_DOCUMENT, -1, "dts") is None
assert pick(MULTI_TRACK_DOCUMENT, True, "truehd") is None
assert pick(MULTI_TRACK_DOCUMENT, None, "dts") is None
assert pick(MULTI_TRACK_DOCUMENT, "1", "ac3") is None

print(
    "✓ Kodi's playing audio track is trusted only when its index and "
    "codec agree with the file's tracks"
)

print()
print("✓ Kodi probe test passed")
