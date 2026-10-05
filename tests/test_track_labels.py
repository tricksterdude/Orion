from app.track_labels import (
    clean_audio_labels,
    clean_subtitle_labels,
    with_clean_audio_labels,
)


print("=" * 60)
print("TRACK LABEL CLEANUP TEST")
print("=" * 60)
print()


def cleaned(*raw_names):

    tracks = [
        {"index": position, "label": raw, "selected": position == 1}
        for position, raw in enumerate(raw_names, start=1)
    ]

    return [track["label"] for track in clean_audio_labels(tracks)]


# ---- Each player's own raw style --------------------------------------

assert cleaned("English - Dolby TrueHD Atmos 7.1 - Default") == [
    "Dolby Atmos"
]
assert cleaned("English - Dolby Digital 5.1") == ["Dolby Digital"]
assert cleaned("English - DTS-HD MA 7.1") == ["DTS-HD MA"]
assert cleaned("English - DTS-HD MA + DTS:X 7.1") == ["DTS:X"]
assert cleaned("English - Dolby Digital Plus - 5.1") == [
    "Dolby Digital Plus"
]
assert cleaned("English - Dolby Digital Plus + Dolby Atmos") == [
    "Dolby Atmos"
]
assert cleaned("English - EAC3 5.1") == ["Dolby Digital Plus"]

print(
    "✓ Jellyfin/Emby-style names (language, format, channels, "
    "'Default') shrink to just the format, with Atmos and DTS:X "
    "winning over the container format they ride in"
)

assert cleaned("English (E-AC-3 7.1, 48 kHz, 6144 kb/s)") == [
    "Dolby Digital Plus"
]
assert cleaned("English AC3 5.1 (48 kHz, 448 kb/s)") == ["Dolby Digital"]
assert cleaned("English DTS-HD MA 7.1, 48 kHz, 24 bit") == ["DTS-HD MA"]
assert cleaned("English Atmos 7.1") == ["Dolby Atmos"]
assert cleaned("English - TrueHD 7.1") == ["Dolby TrueHD"]
assert cleaned("DTS 5.1 (1509 kbps)") == ["DTS"]

print(
    "✓ MPC-HC/MPC-BE/Kodi-style names lose their sample rate, bit "
    "depth and bitrate - the 'frequencies etc' Richard asked to be "
    "rid of"
)

assert cleaned("eng truehd") == ["Dolby TrueHD"]
assert cleaned("eng ac3") == ["Dolby Digital"]
assert cleaned("jpn dts") == ["DTS"]

print("✓ mpv-style short names are cleaned the same way")

assert cleaned("English - AAC - Stereo") == ["AAC"]
assert cleaned("English FLAC 2.0") == ["FLAC"]
assert cleaned("English LPCM 5.1") == ["PCM"]
assert cleaned("English - Opus 5.1") == ["Opus"]
assert cleaned("DTS-HD HRA 7.1") == ["DTS-HD HRA"]
assert cleaned("DTS-ES 6.1") == ["DTS"]

print("✓ Other common formats are named plainly too")

assert cleaned("English - AAC 2.0") != ["Dolby Digital"]
assert cleaned("English EAC3 5.1") != ["Dolby Digital"]

print(
    "✓ AAC and E-AC-3 are never mistaken for plain AC-3 just because "
    "the letters overlap"
)

# ---- Never blank or guess ---------------------------------------------

assert cleaned("Commentary track") == ["Commentary track"]
assert cleaned("Audio 1") == ["Audio 1"]
assert cleaned("") == [""]

print(
    "✓ A name that isn't recognised is left exactly as the player gave "
    "it - never blanked, never guessed at"
)

# ---- A normal list stays short -----------------------------------------

assert cleaned(
    "English - Dolby TrueHD Atmos 7.1 - Default",
    "English - Dolby Digital 5.1",
    "English - DTS-HD MA 7.1",
) == ["Dolby Atmos", "Dolby Digital", "DTS-HD MA"]

print(
    "✓ A list of different formats reads as just the formats, with "
    "no language or channel clutter added back"
)

# ---- Identical formats get only as much detail as it takes ------------

assert cleaned("English DTS-HD MA 7.1", "French DTS-HD MA 7.1") == [
    "English - DTS-HD MA",
    "French - DTS-HD MA",
]
assert cleaned("English DTS 5.1", "English DTS 2.0") == [
    "English - DTS 5.1",
    "English - DTS 2.0",
]
assert cleaned("DTS", "DTS") == ["DTS #1", "DTS #2"]
assert cleaned("English DTS", "English DTS") == [
    "English - DTS #1",
    "English - DTS #2",
]

print(
    "✓ Two tracks with the same format are told apart by language "
    "first, then channel layout, then position - only when they "
    "would otherwise read identically"
)

assert cleaned(
    "English - Dolby Digital 5.1",
    "French - Dolby Digital 5.1",
    "English - DTS-HD MA 7.1",
) == [
    "English - Dolby Digital",
    "French - Dolby Digital",
    "DTS-HD MA",
]

print(
    "✓ Only the tracks that actually clash get extra detail - the "
    "others stay short"
)

assert cleaned(
    "Commentary track", "English - Dolby Digital 5.1", "Audio 3"
) == ["Commentary track", "Dolby Digital", "Audio 3"]

print("✓ Unrecognised tracks sit alongside cleaned ones untouched")

# ---- Shape is preserved ------------------------------------------------

original = {
    "audio": [
        {
            "index": 1,
            "label": "English - Dolby TrueHD Atmos 7.1",
            "selected": True,
        },
        {
            "index": 2,
            "label": "English - Dolby Digital 5.1",
            "selected": False,
        },
    ],
    "subtitle": [
        {"index": 1, "label": "English (SDH) - SubRip", "selected": True}
    ],
}
snapshot = {
    "audio": [dict(track) for track in original["audio"]],
    "subtitle": [dict(track) for track in original["subtitle"]],
}

result = with_clean_audio_labels(original)

assert result["audio"] == [
    {"index": 1, "label": "Dolby Atmos", "selected": True},
    {"index": 2, "label": "Dolby Digital", "selected": False},
]
assert result["subtitle"] == [
    {"index": 1, "label": "English - SDH", "selected": True}
]
assert original == snapshot

print(
    "✓ Index and selected come through unchanged, subtitles are "
    "tidied in the same pass, and the player's own list is never "
    "modified"
)

# ---- Subtitle names -----------------------------------------------------


def subtitle_labels(*raw):
    return [
        track["label"]
        for track in clean_subtitle_labels(
            [
                {"index": position, "label": label}
                for position, label in enumerate(raw, start=1)
            ]
        )
    ]


assert subtitle_labels(
    "S: English [eng] (subrip) (default)",
    "French [fre] (hdmv_pgs_subtitle)",
    "ger - SubRip",
    "Japanese",
) == ["English", "French", "German", "Japanese"]

print("✓ A subtitle track reads as just its language")

assert subtitle_labels(
    "English (SDH) [PGS]",
    "English [Forced]",
    "English - Director's Commentary",
    "English (Hearing Impaired)",
    "English forced SDH",
    "English Signs & Songs",
) == [
    "English - SDH (PGS)",
    "English - Forced",
    "English - Commentary",
    "English - SDH",
    "English - Forced - SDH",
    "English - Signs",
]

print(
    "✓ Forced, SDH, commentary and signs tracks say so, since that "
    "is what you choose between"
)

assert subtitle_labels(
    "English (SubRip)", "English (PGS)", "Spanish", "Spanish"
) == ["English (SRT)", "English (PGS)", "Spanish #3", "Spanish #4"]

print(
    "✓ Two tracks in the same language are told apart by file type, "
    "then by position"
)

assert subtitle_labels("Off", "Track 3", "", "No subtitles") == [
    "Off", "Track 3", "", "No subtitles",
]
assert clean_subtitle_labels(None) is None
assert clean_subtitle_labels([{"index": 1}, "odd"]) == [
    {"index": 1}, "odd",
]

print(
    "✓ A name with no language in it (Off, Track 3) is left exactly "
    "as the player gave it"
)

assert with_clean_audio_labels(None) is None
assert with_clean_audio_labels({"subtitle": []}) == {"subtitle": []}
assert with_clean_audio_labels({"audio": None}) == {"audio": None}
assert clean_audio_labels([{"index": 1}]) == [{"index": 1}]

print("✓ Missing or odd-shaped lists pass through, never a crash")

print()
print("✓ Track label cleanup test passed")
