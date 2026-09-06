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

## Evidence boundary

Source compatibility is not proof of rendered output. FFprobe describes the
input stream, while the local profile describes what the user says the display
supports. Orion does not currently measure the Windows advanced-colour state,
GPU output format, HDMI signalling or the television's active picture mode.

For that reason, the interface uses wording such as “compatible with configured
HDR capability” and always states that television output was not measured.
Filename-derived Dolby Vision or HDR hints are shown as notes rather than
verified stream metadata.
