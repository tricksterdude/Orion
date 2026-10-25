from app.technical.ffprobe_metadata import (
    analyse_ffprobe_document,
    parse_frame_rate,
)


print("=" * 60)
print("FFPROBE AUDIO METADATA TEST")
print("=" * 60)
print()


document = {
    "streams": [
        {
            "codec_type": "video",
            "codec_name": "hevc",
            "profile": "Main 10",
            "width": 3840,
            "height": 2160,
            "avg_frame_rate": "24000/1001",
            "r_frame_rate": "24000/1001",
            "pix_fmt": "yuv420p10le",
            "color_range": "tv",
            "color_space": "bt2020nc",
            "color_transfer": "smpte2084",
            "color_primaries": "bt2020",
            "side_data_list": [
                {
                    "side_data_type": "DOVI configuration record",
                    "dv_profile": 8,
                    "dv_level": 6,
                }
            ],
        },
        {
            "codec_type": "audio",
            "codec_name": "truehd",
            "codec_long_name": "TrueHD",
            "profile": "Dolby TrueHD + Dolby Atmos",
            "channels": 8,
            "channel_layout": "7.1",
            "sample_rate": "48000",
            "bit_rate": "4800000",
            "tags": {
                "title": "Dolby Atmos 7.1",
            },
        },
    ],
    "format": {
        "bit_rate": "61500000",
    },
}

metadata = analyse_ffprobe_document(
    document,
    filename="Film.2160p.DV.TrueHD.Atmos.mkv",
    source_host="localhost",
)

assert metadata["fps"] == 23.976
assert metadata["codec"] == "hevc"
assert metadata["hdr"] is True
assert metadata["dolby_vision"] is True
assert metadata["dynamic_range"] == "Dolby Vision"
assert metadata["video_signal_source"] == "stream_metadata"
assert metadata["video_profile"] == "Main 10"
assert metadata["pixel_format"] == "yuv420p10le"
assert metadata["video_bit_depth"] == 10
assert metadata["chroma_subsampling"] == "4:2:0"
assert metadata["color_primaries"] == "BT.2020"
assert metadata["hdr10_plus"] is False
assert metadata["audio_codec"] == "Dolby TrueHD"
assert metadata["audio_profile"] == (
    "Dolby TrueHD + Dolby Atmos"
)
assert metadata["immersive_audio"] == "Dolby Atmos"
assert metadata["audio_channels"] == "7.1"
assert metadata["audio_sample_rate"] == 48000
assert metadata["audio_bitrate"] == 4800000
assert metadata["bitrate"] == 61500000

print("✓ Dolby Vision, colour and lossless Atmos metadata extracted")


hdr10_plus = analyse_ffprobe_document(
    {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "hevc",
                "profile": "Main 10",
                "pix_fmt": "p010le",
                "avg_frame_rate": "24/1",
                "color_transfer": "smpte2084",
                "color_primaries": "bt2020",
                "side_data_list": [
                    {
                        "side_data_type": (
                            "HDR Dynamic Metadata SMPTE2094-40 (HDR10+)"
                        )
                    }
                ],
            }
        ]
    }
)

assert hdr10_plus["dynamic_range"] == "HDR10+"
assert hdr10_plus["hdr10_plus"] is True
assert hdr10_plus["video_bit_depth"] == 10
assert hdr10_plus["chroma_subsampling"] == "4:2:0"

hlg = analyse_ffprobe_document(
    {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "hevc",
                "avg_frame_rate": "50/1",
                "pix_fmt": "yuv420p10le",
                "color_transfer": "arib-std-b67",
                "color_primaries": "bt2020",
            }
        ]
    }
)

assert hlg["dynamic_range"] == "HLG"
assert hlg["hdr"] is True

print("✓ HDR10+ and HLG are distinguished from generic HDR")


filename_hint = analyse_ffprobe_document(
    {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "hevc",
                "avg_frame_rate": "24/1",
            }
        ]
    },
    filename="Film.2160p.DV.mkv",
)

assert filename_hint["dynamic_range"] == "Dolby Vision"
assert filename_hint["video_signal_source"] == "filename_hint"

print("✓ Filename fallback is retained but explicitly marked as a hint")


dtsx = analyse_ffprobe_document(
    {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1920,
                "height": 1080,
                "avg_frame_rate": "25/1",
            },
            {
                "codec_type": "audio",
                "codec_name": "dts",
                "channels": 6,
                "sample_rate": "48000",
                "tags": {
                    "title": "DTS:X Master Audio",
                },
            },
        ]
    },
    filename="Film.DTS-HD.MA.DTS-X.mkv",
)

assert dtsx["audio_codec"] == "DTS-HD Master Audio"
assert dtsx["immersive_audio"] == "DTS:X"
assert dtsx["audio_channels"] == "6 channels"

print("✓ DTS-HD and DTS:X markers recognised")


default_audio = analyse_ffprobe_document(
    {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "hevc",
                "avg_frame_rate": "24/1",
            },
            {
                "codec_type": "audio",
                "codec_name": "aac",
                "disposition": {"default": 0},
            },
            {
                "codec_type": "audio",
                "codec_name": "eac3",
                "profile": "Dolby Digital Plus + Dolby Atmos",
                "disposition": {"default": 1},
            },
        ]
    }
)

assert default_audio["audio_codec"] == "Dolby Digital Plus"
assert default_audio["immersive_audio"] == "Dolby Atmos"

print("✓ Default audio track preferred when multiple tracks exist")


without_audio = analyse_ffprobe_document(
    {
        "streams": [
            {
                "codec_type": "video",
                "codec_name": "h264",
                "width": 1280,
                "height": 720,
                "avg_frame_rate": "0/0",
                "pix_fmt": "yuv420p",
                "color_transfer": "bt709",
                "color_primaries": "bt709",
            }
        ]
    }
)

assert without_audio["audio_codec"] is None
assert without_audio["audio_channels"] is None
assert without_audio["fps"] is None
assert without_audio["dynamic_range"] == "SDR"
assert without_audio["video_bit_depth"] == 8
assert without_audio["color_primaries"] == "BT.709"
assert parse_frame_rate("invalid") is None

print("✓ Missing or invalid metadata fails safely")

MULTI_AUDIO = {
    "streams": [
        {"codec_type": "video", "codec_name": "hevc", "avg_frame_rate": "24000/1001"},
        {
            "codec_type": "audio",
            "codec_name": "truehd",
            "profile": "Dolby TrueHD + Dolby Atmos",
            "channels": 8,
            "channel_layout": "7.1",
            "disposition": {"default": 1},
        },
        {
            "codec_type": "audio",
            "codec_name": "ac3",
            "channels": 6,
            "channel_layout": "5.1(side)",
            "disposition": {"default": 0},
        },
        {
            "codec_type": "audio",
            "codec_name": "dts",
            "profile": "DTS-HD MA",
            "channels": 8,
            "channel_layout": "7.1",
            "disposition": {"default": 0},
        },
    ],
    "format": {},
}

default_track = analyse_ffprobe_document(MULTI_AUDIO, filename="film.mkv")
assert default_track["audio_codec"] == "Dolby TrueHD"

# Without audio_index the result is identical to the default-track result,
# which is what Stremio, Nuvio and NZBDav rely on.
for unset in (None, True, False, -1, 3, 99, "2"):
    assert analyse_ffprobe_document(
        MULTI_AUDIO, filename="film.mkv", audio_index=unset
    ) == default_track

playing_ac3 = analyse_ffprobe_document(
    MULTI_AUDIO, filename="film.mkv", audio_index=1
)
assert playing_ac3["audio_codec"] != default_track["audio_codec"]
assert playing_ac3["audio_codec"] == "Dolby Digital"
assert playing_ac3["audio_channels"] == "5.1(side)"

playing_dts = analyse_ffprobe_document(
    MULTI_AUDIO, filename="film.mkv", audio_index=2
)
assert playing_dts["audio_profile"] == "DTS-HD MA"
assert playing_dts["audio_codec"] != default_track["audio_codec"]

print("✓ A caller that names the playing audio track gets that track; every other caller is unchanged")

# The filename of a multi-track release often says "Atmos" or "DTS-HD MA",
# describing its best track. It may only label the default track; a
# different named track is described by its own stream details.
ATMOS_NAME = "Film.2025.BluRay.1080p.REMUX.AVC.Atmos.DTS-HD.MA.7.1-GRP.mkv"

named_default = analyse_ffprobe_document(
    MULTI_AUDIO, filename=ATMOS_NAME
)
assert named_default["immersive_audio"] == "Dolby Atmos"

# Naming the default track itself keeps the filename hints (no change).
assert analyse_ffprobe_document(
    MULTI_AUDIO, filename=ATMOS_NAME, audio_index=0
) == named_default

# Every caller that does not name a track is untouched by the filename rule.
for unset in (None, True, -1, 99):
    assert analyse_ffprobe_document(
        MULTI_AUDIO, filename=ATMOS_NAME, audio_index=unset
    ) == named_default

named_dts = analyse_ffprobe_document(
    MULTI_AUDIO, filename=ATMOS_NAME, audio_index=2
)
assert named_dts["audio_codec"] == "DTS-HD Master Audio"
assert named_dts["audio_profile"] == "DTS-HD MA"
assert named_dts["immersive_audio"] is None

named_ac3 = analyse_ffprobe_document(
    MULTI_AUDIO, filename=ATMOS_NAME, audio_index=1
)
assert named_ac3["audio_codec"] == "Dolby Digital"
assert named_ac3["immersive_audio"] is None

print("✓ The release filename only labels the default track, never a different playing track")


# A DTS stream is never announced as Dolby Atmos because the release name
# says "Atmos" (and a Dolby stream is never announced as DTS:X).
DTS_FIRST = {
    "streams": [
        {"codec_type": "video", "codec_name": "hevc",
         "avg_frame_rate": "24000/1001"},
        {
            "codec_type": "audio",
            "codec_name": "dts",
            "profile": "DTS-HD MA",
            "channels": 8,
            "disposition": {"default": 1},
        },
    ]
}

dts_in_atmos_name = analyse_ffprobe_document(
    DTS_FIRST, filename=ATMOS_NAME
)
assert dts_in_atmos_name["audio_codec"] == "DTS-HD Master Audio"
assert dts_in_atmos_name["immersive_audio"] is None

dts_x_name = analyse_ffprobe_document(
    DTS_FIRST, filename="Film.2025.UHD.BluRay.DTS-X.7.1-GRP.mkv"
)
assert dts_x_name["immersive_audio"] == "DTS:X"

dolby_in_dtsx_name = analyse_ffprobe_document(
    MULTI_AUDIO, filename="Film.2025.UHD.BluRay.DTS-X.TrueHD-GRP.mkv"
)
assert dolby_in_dtsx_name["immersive_audio"] != "DTS:X"

print("✓ A DTS stream is not labelled Dolby Atmos from the filename, and the other way round")
print()
print("✓ FFprobe audio metadata test passed")
