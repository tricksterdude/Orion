# Video signal evidence

Orion analyses the selected source with FFprobe and records the evidence that
the stream actually exposes.

## Recorded source facts

- Dolby Vision configuration side data, with a filename hint only as a clearly
  labelled fallback
- HDR10+ dynamic-metadata markers
- HDR10/PQ and HLG transfer characteristics
- Video codec and profile
- Pixel format and inferred bit depth
- Chroma subsampling
- Colour primaries, space and range

Playback History shows these source facts beside the display mode Orion chose.
Cinema Checkup compares the latest source with the HDR capability saved in the
local system profile.

Playback History labels the display mode as the **Windows display mode**: the
mode Windows switched to. Windows reports the 23.976 mode as 23 Hz, so a
23.976 fps film shows "23 Hz (the 23.976 mode)". The page does not add
disclaimers to this line; it simply does not claim more than Windows reported.

## Dolby Vision without usable colour information

When FFprobe confirms a Dolby Vision stream but its colour transfer or colour
primaries come back blank or "unspecified" (common for Profile 5), Orion shows
a warning instead of a healthy result: a player or display that cannot decode
Dolby Vision may show wrong colours, often a green or purple tint. Orion cannot
see the picture, so the wording asks you to check it. Sources that never
reported colour information at all, such as some media-server clients, are not
warned about, because missing data is not evidence of a missing stream value.

## Evidence boundary

Source compatibility is not proof of rendered output. FFprobe describes the
input stream, while the local profile describes what the user says the display
supports. Orion does not currently measure the Windows advanced-colour state,
GPU output format or HDMI signalling. The supported LG adapter can read its
current picture preset, but a preset name is not proof of HDR, Dolby Vision,
resolution or refresh rate.

For that reason, the interface uses wording such as “Matches the HDR support
you set for your display” and never presents a source or profile fact as
something the television measured. Filename-derived Dolby Vision or HDR hints
are shown as notes rather than verified stream metadata.

Picture verification is **capability-driven**. It appears only when the
television adapter you configured in Setup declares that it can report the
signal it receives (`signal_resolution`, `signal_refresh_rate` or
`signal_dynamic_range`). StreamGaffer does not scan the network for other
equipment. With today's supported adapters no such capability exists, so
Playback History shows no verification lines, headings or notes at all: a
device that cannot measure the signal is not a fault and is not displayed as
one. When a capable adapter is configured, Playback History shows a green
"Signal reported by the television" line when the device returned an explicit,
independently observed value, an amber "Picture check gave mixed results" line
when the readings were unclear or contradictory (the values are hidden), and an
amber "could not report the picture signal this time" line when the device can
report the signal but did not.
