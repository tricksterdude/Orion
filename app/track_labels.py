import re


# Richard's own ask 2026-10-02 (relayed by the Android session, note
# 064): audio track names should just read as the format - "DTS",
# "Dolby Atmos" - not each player's full raw name with sample rate,
# bitrate and so on. Every player's raw name comes straight from its
# own API in its own style, so this is done once, here, rather than
# in each controller or each phone app.
#
# Order matters: the first rule that matches wins, so the most
# specific formats come first ("DTS-HD MA + DTS:X" must read as
# DTS:X, "E-AC-3" must not be caught by plain AC-3).
_NOT_WORD = r"(?<![a-z0-9])"
_END = r"(?![a-z0-9])"
_FORMAT_RULES = (
    ("DTS:X", re.compile(_NOT_WORD + r"dts[\s:_-]*x" + _END)),
    (
        "DTS-HD MA",
        re.compile(
            _NOT_WORD
            + r"dts[\s_-]*hd[\s_-]*(ma|master)"
            + _END
        ),
    ),
    (
        "DTS-HD HRA",
        re.compile(
            _NOT_WORD
            + r"dts[\s_-]*hd[\s_-]*(hra|high)"
        ),
    ),
    ("DTS-HD", re.compile(_NOT_WORD + r"dts[\s_-]*hd" + _END)),
    ("DTS", re.compile(_NOT_WORD + r"(dts|dca)" + _END)),
    # Atmos rides inside TrueHD or Dolby Digital Plus; Richard wants
    # it named as Atmos either way.
    ("Dolby Atmos", re.compile(r"atmos")),
    (
        "Dolby TrueHD",
        re.compile(_NOT_WORD + r"(true[\s_-]*hd|mlp)" + _END),
    ),
    (
        "Dolby Digital Plus",
        re.compile(
            r"(e[\s_-]?ac[\s_-]?3"
            r"|dolby[\s_-]*digital[\s_-]*(plus|\+)"
            r"|" + _NOT_WORD + r"dd\+"
            r"|" + _NOT_WORD + r"ddp" + _END + ")"
        ),
    ),
    (
        "Dolby Digital",
        re.compile(
            r"("
            + _NOT_WORD
            + r"ac[\s_-]?3"
            + _END
            + r"|dolby[\s_-]*digital"
            + r"|"
            + _NOT_WORD
            + r"dd"
            + _END
            + r")"
        ),
    ),
    ("PCM", re.compile(_NOT_WORD + r"l?pcm" + _END)),
    ("FLAC", re.compile(_NOT_WORD + r"flac" + _END)),
    ("AAC", re.compile(_NOT_WORD + r"aac" + _END)),
    ("Opus", re.compile(_NOT_WORD + r"opus" + _END)),
    ("Vorbis", re.compile(_NOT_WORD + r"vorbis" + _END)),
    ("MP3", re.compile(_NOT_WORD + r"mp3" + _END)),
    ("MP2", re.compile(_NOT_WORD + r"mp2" + _END)),
)

_CHANNELS = re.compile(
    r"(?<![0-9.])([1-9]\.[0-2])(?![0-9])|\b(stereo|mono)\b"
)

_LANGUAGES = {
    "english": "English", "eng": "English", "en": "English",
    "french": "French", "fre": "French", "fra": "French",
    "german": "German", "ger": "German", "deu": "German",
    "spanish": "Spanish", "spa": "Spanish",
    "italian": "Italian", "ita": "Italian",
    "portuguese": "Portuguese", "por": "Portuguese",
    "dutch": "Dutch", "dut": "Dutch", "nld": "Dutch",
    "swedish": "Swedish", "swe": "Swedish",
    "norwegian": "Norwegian", "nor": "Norwegian",
    "danish": "Danish", "dan": "Danish",
    "finnish": "Finnish", "fin": "Finnish",
    "polish": "Polish", "pol": "Polish",
    "russian": "Russian", "rus": "Russian",
    "japanese": "Japanese", "jpn": "Japanese",
    "korean": "Korean", "kor": "Korean",
    "chinese": "Chinese", "chi": "Chinese", "zho": "Chinese",
    "mandarin": "Mandarin", "cantonese": "Cantonese",
    "hindi": "Hindi", "hin": "Hindi",
    "arabic": "Arabic", "ara": "Arabic",
    "turkish": "Turkish", "tur": "Turkish",
    "greek": "Greek", "gre": "Greek", "ell": "Greek",
    "hebrew": "Hebrew", "heb": "Hebrew",
    "czech": "Czech", "cze": "Czech", "ces": "Czech",
    "hungarian": "Hungarian", "hun": "Hungarian",
    "thai": "Thai", "tha": "Thai",
    # Full names and codes that are not also everyday words - "cat",
    # "may", "per", "est", "tam" and "tel" are deliberately left out.
    "romanian": "Romanian", "ron": "Romanian", "rum": "Romanian",
    "bulgarian": "Bulgarian", "bul": "Bulgarian",
    "croatian": "Croatian", "hrv": "Croatian",
    "serbian": "Serbian", "srp": "Serbian",
    "slovak": "Slovak", "slk": "Slovak",
    "slovenian": "Slovenian", "slv": "Slovenian",
    "ukrainian": "Ukrainian", "ukr": "Ukrainian",
    "vietnamese": "Vietnamese", "vie": "Vietnamese",
    "indonesian": "Indonesian",
    "malay": "Malay", "msa": "Malay",
    "icelandic": "Icelandic", "isl": "Icelandic",
    "estonian": "Estonian",
    "latvian": "Latvian", "lav": "Latvian",
    "lithuanian": "Lithuanian", "lit": "Lithuanian",
    "catalan": "Catalan",
    "persian": "Persian", "farsi": "Persian", "fas": "Persian",
    "bengali": "Bengali", "ben": "Bengali",
    "tamil": "Tamil",
    "telugu": "Telugu",
    "filipino": "Filipino", "fil": "Filipino",
}

# What makes two subtitle tracks in the same language different to
# the person choosing one. Order is the order they are shown in.
_SUBTITLE_KINDS = (
    ("Forced", re.compile(_NOT_WORD + r"forced" + _END)),
    (
        "SDH",
        re.compile(
            _NOT_WORD
            + r"(sdh|cc|hearing[\s_-]*impaired|closed[\s_-]*captions?)"
            + _END
        ),
    ),
    ("Commentary", re.compile(r"commentary")),
    ("Signs", re.compile(_NOT_WORD + r"signs" + _END)),
)

_SUBTITLE_FORMATS = (
    ("PGS", re.compile(_NOT_WORD + r"(pgs|hdmv|sup)" + _END)),
    ("VobSub", re.compile(_NOT_WORD + r"(vobsub|dvdsub|dvd)" + _END)),
    ("ASS", re.compile(_NOT_WORD + r"(ass|ssa)" + _END)),
    ("SRT", re.compile(_NOT_WORD + r"(srt|subrip)" + _END)),
)


def _format_of(raw):

    lowered = raw.casefold()

    for name, pattern in _FORMAT_RULES:
        if pattern.search(lowered):
            return name

    return None


def _language_of(raw):

    for word in re.findall(r"[a-z]+", raw.casefold()):
        if word in _LANGUAGES:
            return _LANGUAGES[word]

    return None


def _channels_of(raw):

    match = _CHANNELS.search(raw.casefold())

    if not match:
        return None

    if match.group(1):
        return match.group(1)

    return "2.0" if match.group(2) == "stereo" else "1.0"


def _make_unique(entries):
    """entries: dicts with "base", "language", "channels", "index".
    Adds only as much as it takes to tell identical formats apart -
    language first, then channel layout, then position - so a plain
    list still reads as just "DTS", "Dolby Atmos"."""

    for entry in entries:
        entry["label"] = entry["base"]

    def duplicated():
        counts = {}

        for entry in entries:
            counts[entry["label"]] = counts.get(entry["label"], 0) + 1

        return {label for label, count in counts.items() if count > 1}

    for field in ("language", "channels"):
        repeated = duplicated()

        if not repeated:
            return

        for entry in entries:
            if entry["label"] in repeated and entry[field]:
                if field == "language":
                    entry["label"] = (
                        f"{entry[field]} - {entry['label']}"
                    )
                else:
                    entry["label"] = (
                        f"{entry['label']} {entry[field]}"
                    )

    repeated = duplicated()

    for entry in entries:
        if entry["label"] in repeated:
            entry["label"] = f"{entry['label']} #{entry['index']}"


def clean_audio_labels(audio_tracks):
    """Returns a copy of a controller's audio track list with each
    label shortened to its format. A name that isn't recognised is
    left exactly as the player gave it, never blanked or guessed."""

    if not isinstance(audio_tracks, list):
        return audio_tracks

    recognised = []

    for track in audio_tracks:
        if not isinstance(track, dict):
            continue

        raw = str(track.get("label") or "")
        base = _format_of(raw)

        if base is not None:
            recognised.append(
                {
                    "track": track,
                    "base": base,
                    "language": _language_of(raw),
                    "channels": _channels_of(raw),
                    "index": track.get("index"),
                }
            )

    _make_unique(recognised)

    replacements = {
        id(entry["track"]): entry["label"] for entry in recognised
    }

    return [
        (
            {**track, "label": replacements[id(track)]}
            if id(track) in replacements
            else track
        )
        for track in audio_tracks
    ]


def clean_subtitle_labels(subtitle_tracks):
    """Returns a copy of a controller's subtitle track list with each
    label shortened to its language, plus what kind it is when it
    says ("English - SDH", "English - Forced"). Same rule as audio: a
    name with no language in it ("Off", "Track 3") is left exactly as
    the player gave it.

    Richard's ask 2026-10-02, after the audio names were tidied."""

    if not isinstance(subtitle_tracks, list):
        return subtitle_tracks

    recognised = []

    for track in subtitle_tracks:
        if not isinstance(track, dict):
            continue

        raw = str(track.get("label") or "")
        language = _language_of(raw)

        if language is None:
            continue

        lowered = raw.casefold()
        kinds = [
            name
            for name, pattern in _SUBTITLE_KINDS
            if pattern.search(lowered)
        ]
        subtitle_format = next(
            (
                name
                for name, pattern in _SUBTITLE_FORMATS
                if pattern.search(lowered)
            ),
            None,
        )

        recognised.append(
            {
                "track": track,
                "label": " - ".join([language] + kinds),
                "format": subtitle_format,
                "index": track.get("index"),
            }
        )

    def duplicated():
        counts = {}

        for entry in recognised:
            counts[entry["label"]] = counts.get(entry["label"], 0) + 1

        return {label for label, count in counts.items() if count > 1}

    # Two plain "English" tracks: say which kind of file each is,
    # then fall back to its position.
    repeated = duplicated()

    for entry in recognised:
        if entry["label"] in repeated and entry["format"]:
            entry["label"] = f"{entry['label']} ({entry['format']})"

    repeated = duplicated()

    for entry in recognised:
        if entry["label"] in repeated:
            entry["label"] = f"{entry['label']} #{entry['index']}"

    replacements = {
        id(entry["track"]): entry["label"] for entry in recognised
    }

    return [
        (
            {**track, "label": replacements[id(track)]}
            if id(track) in replacements
            else track
        )
        for track in subtitle_tracks
    ]


def with_clean_audio_labels(tracks):
    """tracks is a controller's {"audio": [...], "subtitle": [...]}.
    Audio names become their format, subtitle names their language."""

    if not isinstance(tracks, dict):
        return tracks

    cleaned = dict(tracks)

    if "audio" in cleaned:
        cleaned["audio"] = clean_audio_labels(cleaned["audio"])

    if "subtitle" in cleaned:
        cleaned["subtitle"] = clean_subtitle_labels(cleaned["subtitle"])

    return cleaned
