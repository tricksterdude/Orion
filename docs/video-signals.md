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

Playback History labels the display mode as a **Windows display request**. It
is evidence of the current Windows mode only, not proof of the format that
reached the receiver or television.

## Evidence boundary

Source compatibility is not proof of rendered output. FFprobe describes the
input stream, while the local profile describes what the user says the display
supports. Orion does not currently measure the Windows advanced-colour state,
GPU output format or HDMI signalling. The supported LG adapter can read its
current picture preset, but a preset name is not proof of HDR, Dolby Vision,
resolution or refresh rate.

For that reason, the interface uses wording such as “compatible with configured
HDR capability” and always states that television output was not measured.
Filename-derived Dolby Vision or HDR hints are shown as notes rather than
verified stream metadata. Independent picture proof is therefore shown as
**Unavailable** with today's supported adapters. A future adapter must declare
the exact signal capability and return an explicit independently observed value
before Orion can show **Verified**. Unsupported or malformed claims are hidden
and shown as **Unclear**.
