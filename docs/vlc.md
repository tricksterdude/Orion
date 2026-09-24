# VLC playback

## Status

A first version of VLC support is implemented and has passed a controlled
live test on the designated cinema PC on 23 September 2026: real playback
was detected, the display switched to the file's native refresh rate, and
the Denon/Marantz receiver was powered on with the correct input and audio.
One real limitation was found during that test and is recorded below rather
than hidden. Automated coverage is part of the Windows safe suite
(`test_vlc_controller.py`, `test_vlc_playback.py`, `test_vlc_probe.py`).

## Safe connection

VLC's official Lua HTTP interface exposes a JSON status page at:

`http://<host>/requests/status.json` (and `playlist.json`)

Unlike Kodi and MPC-HC, VLC's web interface always requires HTTP Basic
authentication - a blank username and a password set in VLC's own
preferences. There is no authentication-off mode.

In VLC:

1. Open **Tools → Preferences**, set "Show settings" to **All**.
2. Under **Interface → Main interfaces**, tick **Web**.
3. Under **Interface → Main interfaces → Lua → Lua HTTP**, set a password.
4. Restart VLC so the web interface actually starts.
5. In StreamGaffer Setup, enter VLC's address (e.g. `localhost:8080` if
   VLC runs on the same PC) and save the same password on the Settings page.
6. Tick "VLC player — direct web interface API" under Playback monitoring
   in Setup - the address/password fields alone do not start monitoring.

## What StreamGaffer reads

`status.json` gives playback state (playing/paused/stopped), position and
length, and a per-stream list (Type, Codec, Resolution) for every track in
the file - but not HDR, Dolby Vision, Atmos/DTS:X presence or frame rate,
the same gap Kodi and MPC-HC already have. StreamGaffer resolves the
`currentplid` field against `playlist.json` to get the real local file path
VLC is playing, then runs FFprobe on that file for the same confirmed
technical detail Kodi and MPC-HC use. If the path isn't a local file (a
network stream or optical source), StreamGaffer falls back to VLC's own
reported stream properties, and frame rate, HDR and Atmos/DTS:X presence
stay genuinely unknown in that case.

## Known limitation - selected audio track

Kodi's JSON-RPC API and MPC-HC's status page both report which audio track
is *currently selected* when a file has more than one, so StreamGaffer
notices a manual track switch mid-file and reconnects HDMI audio after a
same-rate format change (the fix originally built for MPC-HC, in
`app/runtime.py`, is player-neutral and already applies to VLC).

**VLC's status.json has no equivalent field.** Its per-stream list shows
every track in the file, and once a track has been decoded at all during
the session its entry gains extra `Decoded_*` fields - but this was
confirmed live to be a "has been played at some point" marker, not
"currently playing": after cycling through all three audio tracks of a
real title, all three carried `Decoded_*` fields. There is no reliable way
to tell which track VLC is outputting right now.

Consequences, confirmed live on 23 September 2026:

- StreamGaffer always analyses the file's own tagged **default** audio
  track with FFprobe, regardless of what a user actually selects in VLC.
  Selecting a track before pressing Play does not change this, because
  StreamGaffer only sees the file path, not VLC's selection.
- Switching tracks mid-playback (e.g. Dolby TrueHD → DTS-HD MA) is
  invisible to StreamGaffer: the file path hasn't changed, so no new
  `PlaybackRequest` fires, the reported format stays whatever the default
  track was, and the automatic same-rate HDMI reconnect never triggers -
  the receiver's audio can stay silent after such a switch until the file
  is restarted or the display/refresh rate genuinely changes.
- Setting a "preferred audio language" in VLC's own preferences does not
  help either, for the same reason: StreamGaffer still only sees the
  file's tagged default, not VLC's runtime choice.

The only way to get an accurate report from StreamGaffer for a VLC title is
to leave the file on its own default audio track for the whole session.
This is documented in StreamGaffer's Setup and Settings pages next to the
VLC fields, not just here.

## Display and audio ownership

VLC has no setting of its own for refresh-rate switching and no ownership
signal StreamGaffer can read (unlike Kodi's `Player.Passthrough`), so
StreamGaffer always owns the display switch for VLC and guided
spatial-audio guidance is never suppressed for VLC playback.

## Live verification - 23 September 2026

Richard supervised the test throughout, using the safe live-test pattern:
the real background service was stopped, a branch build was run from a
source checkout on port 8765 with an isolated copy of non-secret profile
data (never the real `secure_settings.json`), and the real service was
restored afterward.

- VLC 3.0.23 "Vetinari" was used, with the Web interface and a Lua HTTP
  password enabled through Preferences and a restart.
- The first connection attempt found `vlc_host` saved as blank after an
  unrelated Setup validation error ("Saved display profile names must be
  unique") reset the form; re-entering the address and saving cleanly
  fixed it. Not a VLC-specific bug - a general reminder that a failed
  Setup save should be checked before assuming a value was kept.
- A real bug was found and fixed live: the initial implementation read
  `status.json`'s `id` field to find the current playlist item, but VLC
  actually names it `currentplid`; `id` is not present at all. This is now
  covered by `test_vlc_controller.py`.
- With the fix applied, playing a 1080p AVC REMUX with Dolby TrueHD/Atmos,
  DTS-HD MA 7.1 and AC3 tracks: StreamGaffer detected playback, switched
  Windows to the file's native refresh rate, and the Denon/Marantz receiver
  powered on with the correct input; picture and sound were confirmed on
  the real display and receiver.
- Switching the audio track from Dolby to DTS mid-playback dropped the
  sound and did not recover, confirming the known limitation above; cycling
  through all three tracks showed VLC's status page marks any
  previously-decoded track the same way, ruling out a workaround.

This test proves VLC detection, FFprobe-based technical analysis of the
default track, and the StreamGaffer-owned display/receiver path for a
genuine local file. It does not prove behaviour for a non-file source
(network stream or optical disc) or the mid-file audio-track limitation
being solved - that remains a real VLC-side gap.

## Live-test gate

Before extending VLC support further:

1. Confirm the fixed `currentplid` handling continues to work across a
   VLC update (VLC's JSON field names are not a documented, stable API).
2. Decide whether to accept the default-audio-track limitation permanently
   or investigate a workaround (e.g. asking users to disable all but one
   audio track in VLC's own Track Synchronisation options is unverified
   and not recommended without a further live test).
3. Test a non-file source (network stream) to confirm the properties
   fallback behaves as expected rather than silently misreporting.

## Implementation handoff - 23 September 2026

- Branch: `claude/vlc-player-support`
- Baseline: `1650b42` (`main` when this feature branch was created), then
  merged with `origin/main` at `05a5d8e` to pick up the MPC-HC
  player-neutral audio-reconnect fix (`c218da9`) before live testing.
- New modules: `app/vlc_controller.py`, `app/technical/vlc_probe.py`,
  `app/providers/playback/vlc.py`.
- Live-fix: corrected `status.json`'s playlist-item field from the assumed
  `id` to the real `currentplid`.
- Final automated result: full Windows safe regression suite passing
  locally, including three new VLC test files.
- Live result: passed under Richard's direct supervision for the primary
  path (detection, display switch, receiver switch, audible sound); the
  audio-track-selection limitation was found, confirmed, and documented
  rather than worked around.
- Remaining risks: `currentplid` is an unofficial field name observed on
  VLC 3.0.23, not documented API - a future VLC version could rename it;
  the default-track limitation has no known fix; MPC-BE is now implemented
  separately (`docs/mpc-be.md`, worse off than VLC on the audio-track
  question) and mpv is also merged; PotPlayer remains the next roadmap item.
- Next action: get Richard's explicit go-ahead to merge; this PR does not
  merge on CI passing alone.
