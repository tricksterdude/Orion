import json
import re
from fractions import Fraction


FFPROBE_ENTRIES = (
    "stream=codec_type,codec_name,codec_long_name,profile,"
    "width,height,r_frame_rate,avg_frame_rate,pix_fmt,"
    "bits_per_raw_sample,bits_per_coded_sample,color_range,"
    "color_space,color_transfer,color_primaries,channels,"
    "channel_layout,sample_rate,bit_rate:"
    "stream_tags=title,handler_name:"
    "stream_disposition=default:"
    "stream_side_data=side_data_type:format=bit_rate"
)


SDR_TRANSFERS = {
    "bt709",
    "bt470m",
    "bt470bg",
    "gamma22",
    "gamma28",
    "smpte170m",
    "smpte240m",
    "iec61966-2-1",
}


def _positive_integer(value):

    try:

        number = int(value)

    except (TypeError, ValueError):

        return None

    return number if number > 0 else None


def parse_frame_rate(value):

    if not value or value == "0/0":

        return None

    try:

        return round(float(Fraction(value)), 3)

    except (TypeError, ValueError, ZeroDivisionError):

        return None


def _audio_markers(stream, filename):

    return (
        json.dumps(
            stream or {},
            ensure_ascii=False,
            sort_keys=True,
        )
        + " "
        + str(filename or "")
    ).casefold()


def _audio_label(stream, filename):

    if not stream:

        return None, None

    codec = str(stream.get("codec_name") or "").casefold()
    profile = str(stream.get("profile") or "").strip()
    markers = _audio_markers(stream, filename)

    if codec == "truehd":

        label = "Dolby TrueHD"

    elif codec == "eac3":

        label = "Dolby Digital Plus"

    elif codec == "ac3":

        label = "Dolby Digital"

    elif codec in {"dts", "dca"}:

        if any(
            marker in markers
            for marker in (
                "dts-hd ma",
                "dts-hd.ma",
                "dts hd ma",
                "master audio",
            )
        ):

            label = "DTS-HD Master Audio"

        elif "dts-hd" in markers or "dts hd" in markers:

            label = "DTS-HD"

        else:

            label = "DTS"

    elif codec.startswith("pcm_"):

        label = "PCM"

    elif codec:

        labels = {
            "aac": "AAC",
            "flac": "FLAC",
            "opus": "Opus",
            "vorbis": "Vorbis",
            "mp3": "MP3",
        }
        label = labels.get(codec, codec.upper())

    else:

        label = None

    immersive = None

    # A release name often lists both ("Atmos.DTS-HD.MA"), so the stream's
    # own codec decides which family it can belong to: Atmos only rides on
    # Dolby codecs and DTS:X only on DTS. Otherwise a DTS track in an
    # "Atmos" named file was announced as Dolby Atmos. An unknown codec
    # keeps the old filename-only reading.
    dolby_family = codec in {"truehd", "eac3", "ac3", ""}
    dts_family = codec in {"dts", "dca", ""}

    if dolby_family and (
        "atmos" in markers
        or re.search(r"\bjoc\b", markers)
    ):

        immersive = "Dolby Atmos"

    elif dts_family and any(
        marker in markers
        for marker in (
            "dts:x",
            "dts-x",
            "dtsx",
        )
    ):

        immersive = "DTS:X"

    return label, immersive


def _video_markers(video, filename):

    return (
        json.dumps(
            video or {},
            ensure_ascii=False,
            sort_keys=True,
        )
        + " "
        + str(filename or "")
    ).casefold()


def _filename_marker(filename, pattern):

    return bool(
        re.search(
            pattern,
            str(filename or ""),
            flags=re.IGNORECASE,
        )
    )


def _dynamic_range(video, filename):

    markers = _video_markers(video, None)
    transfer = str(
        video.get("color_transfer") or ""
    ).casefold()
    primaries = str(
        video.get("color_primaries") or ""
    ).casefold()
    dovi_stream = (
        "dovi configuration record" in markers
        or "dolby vision" in markers
        or '"dv_profile"' in markers
    )
    hdr10_plus_stream = (
        "hdr10+" in markers
        or "smpte2094-40" in markers
    )
    dovi_filename = _filename_marker(
        filename,
        r"(?:^|[. _-])(?:dv|dovi)(?:[. _-]|$)|dolby[. _-]?vision",
    )
    hdr10_plus_filename = _filename_marker(
        filename,
        r"(?:^|[. _-])hdr10(?:\+|plus)(?:[. _-]|$)",
    )

    if dovi_stream or dovi_filename:
        return (
            "Dolby Vision",
            True,
            "stream_metadata" if dovi_stream else "filename_hint",
        )

    if hdr10_plus_stream or hdr10_plus_filename:
        return (
            "HDR10+",
            True,
            (
                "stream_metadata"
                if hdr10_plus_stream
                else "filename_hint"
            ),
        )

    if transfer == "arib-std-b67":
        return "HLG", True, "stream_metadata"

    if transfer == "smpte2084":
        return "HDR10", True, "stream_metadata"

    if _filename_marker(
        filename,
        r"(?:^|[. _-])hdr(?:[. _-]|$)",
    ):
        return "HDR", True, "filename_hint"

    if transfer in SDR_TRANSFERS or primaries == "bt709":
        return "SDR", False, "stream_metadata"

    return "Unknown", False, "unknown"


def _video_bit_depth(video):

    for field in (
        "bits_per_raw_sample",
        "bits_per_coded_sample",
    ):
        depth = _positive_integer(video.get(field))

        if depth:
            return depth

    pixel_format = str(
        video.get("pix_fmt") or ""
    ).casefold()
    match = re.search(
        r"(?:p|p0)(10|12|14|16)(?:le|be)?$",
        pixel_format,
    )

    if match:
        return int(match.group(1))

    profile = str(video.get("profile") or "")
    match = re.search(r"\b(10|12|14|16)\b", profile)

    if match:
        return int(match.group(1))

    if pixel_format in {
        "nv12",
        "nv21",
        "yuv420p",
        "yuv422p",
        "yuv444p",
        "gbrp",
    }:
        return 8

    return None


def _chroma_subsampling(pixel_format):

    value = str(pixel_format or "").casefold()

    if (
        "420" in value
        or value in {"nv12", "nv21"}
        or value.startswith(("p010", "p012"))
    ):
        return "4:2:0"

    if "422" in value:
        return "4:2:2"

    if "444" in value or value.startswith("gbr"):
        return "4:4:4"

    return None


def _colour_label(value):

    normalised = str(value or "").casefold()

    return {
        "bt2020": "BT.2020",
        "bt709": "BT.709",
        "smpte170m": "BT.601",
    }.get(normalised, str(value or "").strip() or None)


def analyse_ffprobe_document(
    data,
    filename=None,
    source_host=None,
    url=None,
    audio_index=None,
):

    streams = data.get("streams", [])

    video = next(
        (
            stream
            for stream in streams
            if stream.get("codec_type") == "video"
        ),
        None,
    )

    if video is None:

        raise RuntimeError("FFprobe found no video stream")

    audio_streams = [
        stream
        for stream in streams
        if stream.get("codec_type") == "audio"
    ]
    audio = next(
        (
            stream
            for stream in audio_streams
            if (stream.get("disposition") or {}).get("default")
        ),
        audio_streams[0] if audio_streams else None,
    )

    # A player that reports which audio track it is actually playing (Kodi)
    # can pick it here. Every other caller leaves audio_index unset and gets
    # exactly the default-track behaviour above.
    # The filename describes the release's best track (for example "Atmos"),
    # so it may only label the default track. A different named track is
    # described by its own stream details alone.
    audio_filename = filename

    if (
        isinstance(audio_index, int)
        and not isinstance(audio_index, bool)
        and 0 <= audio_index < len(audio_streams)
    ):
        if audio_streams[audio_index] is not audio:
            audio_filename = None

        audio = audio_streams[audio_index]

    frame_rate = (
        video.get("avg_frame_rate")
        or video.get("r_frame_rate")
    )
    transfer = str(
        video.get("color_transfer") or ""
    ).casefold()
    dynamic_range, hdr, video_signal_source = (
        _dynamic_range(video, filename)
    )
    dolby_vision = dynamic_range == "Dolby Vision"
    hdr10_plus = dynamic_range == "HDR10+"
    pixel_format = (
        str(video.get("pix_fmt") or "").strip()
        or None
    )

    audio_codec, immersive_audio = _audio_label(
        audio,
        audio_filename,
    )

    channels = (
        str(audio.get("channel_layout") or "").strip()
        if audio
        else ""
    )

    if not channels and audio:

        count = _positive_integer(audio.get("channels"))

        if count:

            channels = f"{count} channels"

    format_data = data.get("format") or {}
    audio_profile = None

    if audio:

        audio_profile = (
            str(audio.get("profile") or "").strip()
            or None
        )

    return {
        "url": url,
        "filename": filename or None,
        "source_host": source_host,
        "fps": parse_frame_rate(frame_rate),
        "width": video.get("width"),
        "height": video.get("height"),
        "codec": video.get("codec_name"),
        "video_profile": (
            str(video.get("profile") or "").strip()
            or None
        ),
        "pixel_format": pixel_format,
        "video_bit_depth": _video_bit_depth(video),
        "chroma_subsampling": _chroma_subsampling(
            pixel_format
        ),
        "color_range": (
            str(video.get("color_range") or "").strip()
            or None
        ),
        "color_space": (
            str(video.get("color_space") or "").strip()
            or None
        ),
        "color_transfer": transfer,
        "color_primaries": _colour_label(
            video.get("color_primaries")
        ),
        "dynamic_range": dynamic_range,
        "video_signal_source": video_signal_source,
        "hdr": hdr,
        "dolby_vision": dolby_vision,
        "hdr10_plus": hdr10_plus,
        "audio_codec": audio_codec,
        "audio_profile": audio_profile,
        "audio_channels": channels or None,
        "audio_sample_rate": (
            _positive_integer(audio.get("sample_rate"))
            if audio
            else None
        ),
        "audio_bitrate": (
            _positive_integer(audio.get("bit_rate"))
            if audio
            else None
        ),
        "immersive_audio": immersive_audio,
        "bitrate": _positive_integer(
            format_data.get("bit_rate")
        ),
    }
