import time

from app.providers.playback.emby import EmbyPlaybackProvider


print("=" * 60)
print("EMBY PLAYBACK PROVIDER TEST")
print("=" * 60)
print()


# Field names below are the ones in Emby Server 4.10's own published
# API description (MediaStream, PlayerStateInfo, TranscodingInfo). Emby
# has no AudioSpatialFormat or VideoRangeType: Dolby Vision is named by
# ExtendedVideoType / ExtendedVideoSubType, and Atmos/DTS:X can only be
# read from the track's own text (Profile, DisplayTitle).


class FakeController:

    def __init__(self, configured=True, reachable=True):

        self.configured = configured
        self.reachable = reachable
        self.session = None
        self.item = None
        self.lookups = []

    def is_configured(self):

        return self.configured

    def is_reachable(self):

        return self.reachable

    def now_playing(self):

        return self.session

    def item_streams(self, session):

        self.lookups.append(session)

        return self.item


def wait_for(predicate, timeout=2):

    deadline = time.monotonic() + timeout

    while time.monotonic() < deadline:
        if predicate():
            return True
        time.sleep(0.01)

    return False


def video(**overrides):

    stream = {
        "Type": "Video",
        "Index": 0,
        "Codec": "hevc",
        "Width": 3840,
        "Height": 2160,
        "RealFrameRate": 23.976,
        "AverageFrameRate": 23.976,
        "PixelFormat": "yuv420p10le",
        "BitDepth": 10,
        "ColorSpace": "bt2020nc",
        "ColorTransfer": "smpte2084",
        "ColorPrimaries": "bt2020",
        "VideoRange": "HDR",
        "ExtendedVideoType": "None",
        "ExtendedVideoSubType": "None",
        "BitRate": 25000000,
    }
    stream.update(overrides)

    return stream


def audio(index=1, **overrides):

    stream = {
        "Type": "Audio",
        "Index": index,
        "Codec": "truehd",
        "ChannelLayout": "7.1",
        "Channels": 8,
        "SampleRate": 48000,
        "BitRate": 4000000,
        "DisplayTitle": "English (TRUEHD 7.1)",
    }
    stream.update(overrides)

    return stream


def session_of(streams, item_id="item-1", **extra):

    session = {
        "Client": "Emby Theater",
        "DeviceName": "HTPC",
        "NowPlayingItem": {
            "Id": item_id,
            "Name": "A Movie",
            "Type": "Movie",
            "Path": "/media/movies/a-movie.mkv",
            "MediaStreams": streams,
        },
    }
    session.update(extra)

    return session


def request_of(session, lookup=None):

    return EmbyPlaybackProvider._request_from_session(
        session,
        lookup,
    )


# ---- Lifecycle: detect, do not repeat, stop ------------------------

controller = FakeController()
requests = []
stops = []

provider = EmbyPlaybackProvider(
    object(),
    requests.append,
    lambda: stops.append(True),
    controller=controller,
    poll_seconds=0.01,
)

assert provider.name == "Emby"
assert provider.is_available() is True
assert (
    EmbyPlaybackProvider(
        object(),
        controller=FakeController(configured=False),
    ).is_available()
    is False
)
assert (
    EmbyPlaybackProvider(
        object(),
        controller=FakeController(reachable=False),
    ).is_available()
    is False
)

provider.start()
time.sleep(0.05)
assert requests == []

controller.session = session_of(
    [
        video(
            ExtendedVideoType="DolbyVision",
            ExtendedVideoSubType="DoviProfile81",
        ),
        audio(
            Profile="Dolby TrueHD + Dolby Atmos",
            DisplayTitle="English Dolby TrueHD Atmos 7.1",
        ),
    ]
)

assert wait_for(lambda: len(requests) == 1)
request = requests[0]

assert request.source == "Emby"
assert request.playback_client == "Emby Theater"
assert request.title == "A Movie"
assert request.content_type == "movie"
episode_session = session_of([video(), audio()])
episode_session["NowPlayingItem"]["Type"] = "Episode"
assert request_of(episode_session).content_type == "episode"
assert request.filename == "/media/movies/a-movie.mkv"
assert request.resolution == "3840x2160"
assert request.fps == 23.976
assert request.hdr is True
assert request.dolby_vision is True
assert request.dynamic_range == "Dolby Vision"
assert request.video_codec == "hevc"
assert request.video_bit_depth == 10
assert request.color_transfer == "smpte2084"
assert request.audio_codec == "truehd"
assert request.audio_channels == "7.1"
assert request.audio_profile == "Dolby TrueHD + Dolby Atmos"
assert request.immersive_audio == "Dolby Atmos"

print("✓ A direct-play Emby session becomes cinema metadata, source Emby")

time.sleep(0.05)
assert len(requests) == 1

print("✓ An unchanged now-playing item does not repeat")

# Confirmed live (2026-09-29): switching Emby's audio track over the
# mobile API changed the AVR's real reported format, but the same item
# id meant this was previously invisible here - the watch loop must
# also notice the selected audio stream itself changing, mid-file.
controller.session = session_of(
    [
        video(
            ExtendedVideoType="DolbyVision",
            ExtendedVideoSubType="DoviProfile81",
        ),
        audio(
            index=1,
            Profile="Dolby TrueHD + Dolby Atmos",
            DisplayTitle="English Dolby TrueHD Atmos 7.1",
        ),
        audio(
            index=2,
            Codec="dts",
            Profile="DTS-HD MA",
            DisplayTitle="English (DTS-HD MA 7.1)",
        ),
    ],
    PlayState={"AudioStreamIndex": 2},
)

assert wait_for(lambda: len(requests) == 2)
assert requests[1].audio_codec == "dts"
assert requests[1].immersive_audio is None

print(
    "✓ A mid-file audio-track switch is detected even though the item "
    "id stayed the same - the same gap already fixed for Plex"
)

controller.session = None

assert wait_for(lambda: stops == [True])
assert len(requests) == 2

print("✓ Playback ending restores StreamGaffer's cinema session")

provider.stop()

class FakeConfiguration:

    def __init__(self, owner):
        self.owner = owner

    def read(self, kind):
        assert kind == "media"
        return {"playback": {"emby_display_control": self.owner}}


for owner, expected in (("emby", True), ("streamgaffer", False)):
    ownership_controller = FakeController()
    ownership_controller.session = session_of([video(), audio()])
    ownership_requests = []
    ownership_provider = EmbyPlaybackProvider(
        object(),
        ownership_requests.append,
        controller=ownership_controller,
        configuration=FakeConfiguration(owner),
        poll_seconds=0.01,
    )
    ownership_provider.start()
    assert wait_for(lambda: len(ownership_requests) == 1)
    assert ownership_requests[0].display_refresh_managed is expected
    ownership_provider.stop()

print("✓ Emby playback carries the saved display ownership choice")

for client, expected in (
    ("Emby Windows", True),
    ("Emby Web", False),
    ("Unknown client", False),
):
    client_controller = FakeController()
    client_controller.session = session_of(
        [video(), audio()], Client=client
    )
    client_requests = []
    client_provider = EmbyPlaybackProvider(
        object(),
        client_requests.append,
        controller=client_controller,
        configuration=FakeConfiguration("emby"),
        poll_seconds=0.01,
    )
    client_provider.start()
    assert wait_for(lambda: len(client_requests) == 1)
    assert client_requests[0].display_refresh_managed is expected
    client_provider.stop()

print("✓ Emby refresh ownership applies only to recognised desktop clients")

# ---- Picture: Dolby Vision, HDR10, HDR10+, HLG, SDR -----------------

hdr10 = request_of(
    session_of(
        [
            video(ExtendedVideoType="Hdr10", ExtendedVideoSubType="Hdr10"),
            audio(),
        ]
    )
)
assert hdr10.hdr is True
assert hdr10.dolby_vision is False
assert hdr10.hdr10_plus is False
assert hdr10.dynamic_range == "HDR"

hdr10_plus = request_of(
    session_of(
        [
            video(
                ExtendedVideoType="Hdr10Plus",
                ExtendedVideoSubType="Hdr10Plus0",
            ),
            audio(),
        ]
    )
)
assert hdr10_plus.hdr is True
assert hdr10_plus.hdr10_plus is True
assert hdr10_plus.dolby_vision is False

hlg = request_of(
    session_of(
        [
            video(
                ExtendedVideoType="HyperLogGamma",
                ColorTransfer="arib-std-b67",
                VideoRange="HDR",
            ),
            audio(),
        ]
    )
)
assert hlg.hdr is True
assert hlg.dynamic_range == "HDR"

# Dolby Vision profile 5 has no HDR10 layer, so Emby may call the range
# plain SDR/None - the Dolby Vision type alone must still be enough.
dv_five = request_of(
    session_of(
        [
            video(
                ExtendedVideoType="DolbyVision",
                ExtendedVideoSubType="DoviProfile50",
                VideoRange="SDR",
                ColorTransfer="",
            ),
            audio(),
        ]
    )
)
assert dv_five.dolby_vision is True
assert dv_five.hdr is True
assert dv_five.dynamic_range == "Dolby Vision"

# A transfer function alone (older servers without the extended
# type) is still recognised as HDR10.
transfer_only = request_of(
    session_of(
        [
            video(VideoRange="SDR", ColorTransfer="smpte2084"),
            audio(),
        ]
    )
)
assert transfer_only.hdr is True

sdr = request_of(
    session_of(
        [
            video(
                Width=1920,
                Height=1080,
                Codec="h264",
                VideoRange="SDR",
                ColorTransfer="bt709",
                ColorPrimaries="bt709",
                ColorSpace="bt709",
                BitDepth=8,
                PixelFormat="yuv420p",
            ),
            audio(Codec="aac", ChannelLayout="stereo", Channels=2),
        ]
    )
)
assert sdr.hdr is False
assert sdr.dolby_vision is False
assert sdr.hdr10_plus is False
assert sdr.dynamic_range == "SDR"
assert sdr.resolution == "1920x1080"
assert sdr.video_codec == "h264"

print("✓ Dolby Vision, HDR10, HDR10+, HLG and SDR are told apart from "
      "Emby's own fields")

# ---- Frame rate ----------------------------------------------------

average_only = request_of(
    session_of(
        [
            video(RealFrameRate=None, AverageFrameRate=25.0),
            audio(),
        ]
    )
)
assert average_only.fps == 25.0

print("✓ Frame rate falls back to the average rate when no real rate")

# ---- Immersive audio: only ever from the track's own text ----------

atmos_profile = request_of(
    session_of(
        [
            video(),
            audio(
                Profile="Dolby TrueHD + Dolby Atmos",
                DisplayTitle="English (TRUEHD 7.1)",
            ),
        ]
    )
)
assert atmos_profile.immersive_audio == "Dolby Atmos"

atmos_title = request_of(
    session_of(
        [
            video(),
            audio(
                Codec="eac3",
                Channels=6,
                ChannelLayout="5.1",
                DisplayTitle="English Dolby Digital+ Atmos 5.1",
            ),
        ]
    )
)
assert atmos_title.immersive_audio == "Dolby Atmos"

dtsx_profile = request_of(
    session_of(
        [
            video(),
            audio(
                Codec="dts",
                Profile="DTS-HD MA + DTS:X",
                DisplayTitle="English (DTS-HD MA 7.1)",
            ),
        ]
    )
)
assert dtsx_profile.immersive_audio == "DTS:X"

dtsx_title = request_of(
    session_of(
        [
            video(),
            audio(
                Codec="dts",
                DisplayTitle="English DTS-X 7.1",
            ),
        ]
    )
)
assert dtsx_title.immersive_audio == "DTS:X"

print("✓ Atmos and DTS:X are reported when the track's own text says so")

# Never claim it from a codec alone: TrueHD and E-AC-3 are as often
# plain 5.1/7.1, and DTS-HD MA is not DTS:X.
for plain in (
    audio(Codec="truehd", Profile=None, DisplayTitle="English (TRUEHD 7.1)"),
    audio(Codec="eac3", Channels=6, DisplayTitle="English (EAC3 5.1)"),
    audio(Codec="dts", Profile="DTS-HD MA", DisplayTitle="English (DTS-HD MA 7.1)"),
    audio(Codec="ac3", Channels=6, DisplayTitle="English (AC3 5.1)"),
    audio(Codec="aac", Channels=2, ChannelLayout="stereo"),
):
    plain_request = request_of(session_of([video(), plain]))
    assert plain_request.immersive_audio is None, plain

# The real case (21 September 2026, a real TrueHD Atmos remux in a real
# Emby 4.10 library): Emby left Profile EMPTY, and the only place the
# word Atmos appeared was the track's own name. Reading only Profile and
# DisplayTitle missed it, so Windows spatial audio was never switched and
# the receiver showed DTS. The track name counts, when the codec fits.
REAL_ATMOS_STREAMS = [
    video(),
    audio(
        index=1,
        Codec="truehd",
        Profile=None,
        Title="TrueHD Atmos 7.1 / 2781 kbps / Lossless",
        DisplayTitle="English (TRUEHD 7.1)",
    ),
    audio(
        index=2,
        Codec="eac3",
        Profile=None,
        Channels=6,
        ChannelLayout="5.1",
        Title="Dolby Atmos 5.1 / 1024 kbps / Compatibility",
    ),
    audio(
        index=3,
        Codec="ac3",
        Profile=None,
        Channels=2,
        ChannelLayout="stereo",
        Title="Commentary by co-directors Phil Lord and Christopher Miller",
    ),
]

real_atmos = request_of(
    session_of(REAL_ATMOS_STREAMS, PlayState={"AudioStreamIndex": 1})
)
assert real_atmos.immersive_audio == "Dolby Atmos"
assert real_atmos.audio_codec == "truehd"

compat_track = request_of(
    session_of(REAL_ATMOS_STREAMS, PlayState={"AudioStreamIndex": 2})
)
assert compat_track.immersive_audio == "Dolby Atmos"
assert compat_track.audio_codec == "eac3"

commentary = request_of(
    session_of(REAL_ATMOS_STREAMS, PlayState={"AudioStreamIndex": 3})
)
# The stereo commentary track playing is not Atmos, even though the
# film's other tracks are.
assert commentary.immersive_audio is None
assert commentary.audio_codec == "ac3"

print(
    "✓ A real Atmos remux (empty Profile, Atmos only in the track name) "
    "is recognised, per track"
)

# The label only counts when the codec can carry it: Atmos rides on
# TrueHD or E-AC-3 only, DTS:X on DTS only.
for wrong_codec in ("ac3", "aac", "pcm_s24le", "flac", "dts", "opus", ""):
    mislabeled = request_of(
        session_of(
            [video(), audio(Codec=wrong_codec, Title="Dolby Atmos 7.1")]
        )
    )
    assert mislabeled.immersive_audio is None, wrong_codec

for wrong_codec in ("truehd", "eac3", "ac3", "aac"):
    mislabeled = request_of(
        session_of(
            [video(), audio(Codec=wrong_codec, Title="DTS:X 7.1")]
        )
    )
    assert mislabeled.immersive_audio is None, wrong_codec

# Codec spellings that mean the same thing.
for spelling in ("EAC3", "eac3", "E-AC-3", "ec3", "TrueHD"):
    spelled = request_of(
        session_of(
            [video(), audio(Codec=spelling, Title="Atmos 7.1")]
        )
    )
    assert spelled.immersive_audio == "Dolby Atmos", spelling

for spelling in ("dts", "DTS", "dca"):
    spelled = request_of(
        session_of(
            [video(), audio(Codec=spelling, Title="DTS-X 7.1")]
        )
    )
    assert spelled.immersive_audio == "DTS:X", spelling

print("✓ A label only counts when the codec can really carry that format")

# A word that merely contains the letters, or a denial, is not the format.
for text in (
    "English (TRUEHD 7.1) Atmosphere Mix",
    "TrueHD 7.1 (non-Atmos)",
    "TrueHD 7.1 non Atmos",
    "TrueHD 7.1 - no Atmos",
    "TrueHD 7.1 without Atmos",
):
    denied = request_of(
        session_of([video(), audio(Codec="truehd", Title=text)])
    )
    assert denied.immersive_audio is None, text

    denied_display = request_of(
        session_of(
            [video(), audio(Codec="truehd", DisplayTitle=text)]
        )
    )
    assert denied_display.immersive_audio is None, text

print(
    "✓ Look-alike words and 'no Atmos' / 'non-Atmos' are never "
    "mistaken for Atmos"
)

# ---- Transcoding is judged separately for video and audio ----------

transcoded_audio = request_of(
    session_of(
        [
            video(
                ExtendedVideoType="DolbyVision",
                ExtendedVideoSubType="DoviProfile81",
            ),
            audio(
                Profile="Dolby TrueHD + Dolby Atmos",
                DisplayTitle="English Dolby TrueHD Atmos 7.1",
            ),
        ],
        TranscodingInfo={
            "IsVideoDirect": True,
            "IsAudioDirect": False,
            "AudioCodec": "aac",
            "AudioChannels": 6,
        },
    )
)

# Video came straight from the source, so its Dolby Vision stands.
assert transcoded_audio.dolby_vision is True
assert transcoded_audio.resolution == "3840x2160"
assert transcoded_audio.video_codec == "hevc"
# Audio did not: the real output is plain AAC, not TrueHD + Atmos, even
# though the source track's own text says so.
assert transcoded_audio.audio_codec == "aac"
assert transcoded_audio.audio_channels == "6"
assert transcoded_audio.audio_profile is None
assert transcoded_audio.immersive_audio is None

transcoded_video = request_of(
    session_of(
        [
            video(
                ExtendedVideoType="DolbyVision",
                ExtendedVideoSubType="DoviProfile81",
            ),
            audio(
                Profile="Dolby TrueHD + Dolby Atmos",
            ),
        ],
        TranscodingInfo={
            "IsVideoDirect": False,
            "IsAudioDirect": True,
            "Width": 1920,
            "Height": 1080,
            "VideoCodec": "h264",
        },
    )
)

assert transcoded_video.resolution == "1920x1080"
assert transcoded_video.video_codec == "h264"
# A transcode target does not carry the HDR/Dolby Vision metadata.
assert transcoded_video.hdr is False
assert transcoded_video.dolby_vision is False
assert transcoded_video.dynamic_range == "SDR"
# Frame rate is never trusted from a transcode - only the source.
assert transcoded_video.fps == 23.976
# Audio stayed direct, so it is still reported as it really is.
assert transcoded_video.immersive_audio == "Dolby Atmos"

both_direct = request_of(
    session_of(
        [
            video(),
            audio(Profile="Dolby TrueHD + Dolby Atmos"),
        ],
        TranscodingInfo={
            "IsVideoDirect": True,
            "IsAudioDirect": True,
        },
    )
)
assert both_direct.immersive_audio == "Dolby Atmos"

print(
    "✓ Video and audio direct-play are judged independently - "
    "transcoded audio is never reported as Atmos"
)

# ---- Which audio track is playing ---------------------------------

two_tracks = [
    video(),
    audio(
        index=1,
        Codec="truehd",
        Profile="Dolby TrueHD + Dolby Atmos",
        DisplayTitle="English Dolby TrueHD Atmos 7.1",
    ),
    audio(
        index=2,
        Codec="dts",
        ChannelLayout="5.1",
        Channels=6,
        Profile="DTS-HD MA",
        DisplayTitle="English (DTS-HD MA 5.1)",
    ),
]

second = request_of(
    session_of(
        two_tracks,
        PlayState={"AudioStreamIndex": 2},
    )
)
assert second.audio_codec == "dts"
assert second.audio_channels == "5.1"
assert second.immersive_audio is None

first = request_of(
    session_of(
        two_tracks,
        PlayState={"AudioStreamIndex": 1},
    )
)
assert first.audio_codec == "truehd"
assert first.immersive_audio == "Dolby Atmos"

# No PlayState index: the source's own default track, then the first.
default_second = request_of(
    session_of(
        two_tracks,
        PlayState={
            "MediaSource": {
                "MediaStreams": two_tracks,
                "DefaultAudioStreamIndex": 2,
            }
        },
    )
)
assert default_second.audio_codec == "dts"

nothing_selected = request_of(session_of(two_tracks))
assert nothing_selected.audio_codec == "truehd"

print("✓ The audio track actually playing is used, not the first listed")

# ---- Where Emby puts the stream list -------------------------------

in_play_state = request_of(
    {
        "Client": "Emby Web",
        "NowPlayingItem": {"Id": "item-2", "Name": "Another Movie"},
        "PlayState": {
            "MediaSource": {
                "Id": "source-a",
                "MediaStreams": [
                    video(Width=1920, Height=1080, Codec="h264"),
                    audio(Codec="ac3", Channels=6, ChannelLayout="5.1"),
                ],
            }
        },
    }
)
assert in_play_state.resolution == "1920x1080"
assert in_play_state.audio_codec == "ac3"

two_versions = request_of(
    {
        "Client": "Emby Theater",
        "NowPlayingItem": {
            "Id": "item-3",
            "Name": "Two Versions",
            "MediaSources": [
                {
                    "Id": "uhd",
                    "Path": "/media/movies/two-2160p.mkv",
                    "MediaStreams": [
                        video(),
                        audio(),
                    ],
                },
                {
                    "Id": "hd",
                    "Path": "/media/movies/two-1080p.mkv",
                    "MediaStreams": [
                        video(
                            Width=1920,
                            Height=1080,
                            Codec="h264",
                            VideoRange="SDR",
                            ColorTransfer="bt709",
                        ),
                        audio(Codec="ac3", Channels=6),
                    ],
                },
            ],
        },
        "PlayState": {"MediaSourceId": "hd"},
    }
)
# The version actually playing, not the first listed.
assert two_versions.resolution == "1920x1080"
assert two_versions.video_codec == "h264"
assert two_versions.filename == "/media/movies/two-1080p.mkv"

print("✓ The stream list is found wherever Emby reports it, and the "
      "version actually playing is chosen")

# ---- Missing stream list: ask the server once ----------------------

lookup_controller = FakeController()
lookup_controller.item = {
    "Id": "item-4",
    "MediaSources": [
        {
            "Id": "only",
            "MediaStreams": [
                video(Width=1920, Height=1080, Codec="h264"),
                audio(Codec="ac3", Channels=6, ChannelLayout="5.1"),
            ],
        }
    ],
}
lookup_requests = []

lookup_provider = EmbyPlaybackProvider(
    object(),
    lookup_requests.append,
    lambda: None,
    controller=lookup_controller,
    poll_seconds=0.01,
)
lookup_provider.start()
lookup_controller.session = {
    "Client": "Emby Theater",
    "UserId": "user-1",
    "NowPlayingItem": {"Id": "item-4", "Name": "Bare Item"},
}

assert wait_for(lambda: len(lookup_requests) == 1)
assert lookup_requests[0].resolution == "1920x1080"
assert lookup_requests[0].audio_codec == "ac3"
assert len(lookup_controller.lookups) == 1

lookup_provider.stop()

# A failed lookup still produces a request (title only), never a crash
# and never an invented format.
empty_controller = FakeController()
empty_requests = []
empty_provider = EmbyPlaybackProvider(
    object(),
    empty_requests.append,
    lambda: None,
    controller=empty_controller,
    poll_seconds=0.01,
)
empty_provider.start()
empty_controller.session = {
    "Client": "Emby Theater",
    "NowPlayingItem": {"Id": "item-5", "Name": "Unknown Streams"},
}

assert wait_for(lambda: len(empty_requests) == 1)
assert empty_requests[0].title == "Unknown Streams"
assert empty_requests[0].resolution is None
assert empty_requests[0].immersive_audio is None
assert empty_requests[0].hdr is False

empty_provider.stop()

print("✓ Missing stream details are fetched once; if none exist "
      "nothing is invented")

# ---- A new title starts a new request; the client is reported ------

client_controller = FakeController()
client_requests = []
client_provider = EmbyPlaybackProvider(
    object(),
    client_requests.append,
    lambda: None,
    controller=client_controller,
    poll_seconds=0.01,
)
client_provider.start()

client_controller.session = session_of(
    [video(), audio()],
    item_id="a",
    Client="Emby Theater",
)
assert wait_for(lambda: len(client_requests) == 1)
assert client_requests[0].playback_client == "Emby Theater"

client_controller.session = session_of(
    [video(), audio()],
    item_id="b",
    Client="Emby Web",
)
assert wait_for(lambda: len(client_requests) == 2)
assert client_requests[1].playback_client == "Emby Web"

client_provider.reset()
assert wait_for(lambda: len(client_requests) == 3)

client_provider.stop()

print("✓ A different title or client is reported accurately")

print()
print("✓ Emby playback provider test passed")
