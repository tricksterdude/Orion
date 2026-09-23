# PotPlayer handoff — 23 September 2026

## State tonight

- Feature branch: `codex/potplayer-integration`.
- Current-main merge checkpoint: `373a2cf`, incorporating `main` through
  `51a7920` (PRs #132, #133 and #134). This handoff is the next local commit,
  leaving the branch clean and six commits ahead of `origin/main`, with nothing
  pushed, published or merged into `main`.
- All 105 safe Windows CI scripts passed after the merge. The Windows workflow
  now includes the three PotPlayer regression scripts.
- Normal `C:\Projects\Orion` is restored and listening on port 8765. Its only
  local change remains `scripts/orion-tray.ps1`; do not touch it. The desktop is
  3840x2160 at 60 Hz. No temporary profile backup remains.

## What Codex built and why

PotPlayer support is Windows-only, experimental and opt-in. Production code is
strictly observation-only: it sends only the unofficial local getter messages,
uses a private callback window and bounded `SendMessageTimeoutW`, and never
contains Play/Pause/Stop controls. It accepts exactly one
`PotPlayerMini64.exe` / `PotPlayer64` instance and only the controlled-tested
runtime `1.7.23122.0` shipped with PotPlayer x64 26.08.19. Any ambiguity,
version/architecture mismatch, UIPI/elevation issue, timeout, malformed callback,
state race, URL or non-existent/non-local path fails closed.

The provider passes PotPlayer's real local file to the existing FFprobe-backed
`KodiProbe`. PotPlayer exposes no selected-audio getter, so the provider can
only report the file's default audio track. Setup says this explicitly. The two
ownership switches default off: PotPlayer owns neither display refresh nor HDMI
bitstreaming unless Richard explicitly configures and enables those choices.
Diagnostics shows a privacy-safe PotPlayer row only when the provider is
selected.

## Physical tests completed

1. A visible silent 1280x720, 23.976 fps H.264/AAC fixture passed real provider
   detection. Replay, a five-second pause, resume and Stop produced exactly one
   playback and one stop callback, with no false stop or duplicate callback.
   Multiple PotPlayer processes were correctly refused.
2. Full runtime test used a real 3840x1608, 23.976 fps HEVC Dolby Vision title
   with default TrueHD Atmos 7.1 audio. PotPlayer was decoding to multichannel
   PCM (`MULTI IN`), so both ownership flags correctly remained off.
3. Playback physically switched Windows from 60 Hz to 23 Hz with one HDMI
   resync. Pause/resume retained 23 Hz with no second resync. Stop restored 60 Hz
   with the expected resync and removed the display recovery checkpoint.
4. Audio was initially silent only because PotPlayer's own internal Mute was
   enabled. Windows still showed an active, unmuted, 100%, eight-channel
   PotPlayer session, so Windows session inspection cannot detect this player-
   internal mute. Unmuting PotPlayer restored sound immediately. This was not a
   StreamGaffer fault.
5. Final history recorded Dolby Vision, TrueHD Atmos 7.1, a successful native
   60→23 Hz switch, exact Denon Dolby Atmos match, no unnecessary spatial/AVR
   change, successful audio state and 23→60 Hz restoration.

## Tomorrow: required DTS:X physical test

Use a local 23.976/24 fps movie whose **default** audio track is confirmed
DTS-HD MA + DTS:X. A manually selected non-default track is not a valid test of
this provider because PotPlayer cannot report the selected track.

1. Preflight: exactly one PotPlayer process; movie stopped; PotPlayer internal
   Mute off; Denon volume low; desktop 60 Hz; no active display/audio recovery
   checkpoint. Record the current Windows spatial format (expected Dolby Atmos).
2. Recreate the isolated test profile. Back up this worktree's `data/profile`
   to a unique temp directory. With Richard's explicit approval, copy only
   `C:\Projects\Orion\data\profile\media.json` into the worktree—never copy
   `secure_settings.json`, television credentials, history or service files.
   Using `LocalConfiguration`, select only `PotPlayer`, disable failover, clear
   test services, set player to PotPlayer, and keep both PotPlayer ownership
   flags false.
3. Cleanly stop normal main with `app.lifecycle.signal_runtime_stop()` and wait
   until port 8765 is free. Start this worktree's `background.py` hidden using
   `C:\Projects\Orion\.venv\Scripts\pythonw.exe`; verify the listener command
   line points at this worktree and PotPlayer Diagnostics is Healthy.
4. Play the DTS:X title. Expected: one playback session; correct FPS/video and
   default DTS:X metadata; physical 60→23/24 Hz HDMI resync; automatic Windows
   spatial change from Dolby Atmos to DTS:X; audible output; Denon reports DTS:X.
   A spatial recovery checkpoint should exist only while needed.
5. Pause five seconds and resume. Expected: display remains at the cinema rate,
   no HDMI resync, no false stop/duplicate playback, and audio resumes normally.
6. Stop and wait through the configured grace period. Expected: one stop;
   physical return to 60 Hz; previous Dolby Atmos spatial setting restored;
   display/audio checkpoints removed; history reports the DTS:X change and
   successful audio/display restoration. If the baseline is already DTS:X,
   `changed` may correctly be false, but restoration must still be clean.

If DTS:X is not detected, first prove it is the file's default track. If there
is no sound, check PotPlayer's internal Mute before diagnosing Windows or HDMI.
Do not enable `potplayer_audio_passthrough` unless PotPlayer is deliberately
configured to bitstream and the Denon proves native codec reception. Do not
enable `potplayer_display_refresh_managed` unless PotPlayer itself is configured
to switch refresh rates; those are separate optional ownership tests.

## Mandatory cleanup

Cleanly stop the feature runtime and wait for port 8765 to free. Restore the
worktree profile backup, remove only test-generated history/recovery files and
the exact temp backup after validating its path, then restart
`C:\Projects\Orion\background.py` hidden with the main `.venv` Python. Verify:

- port 8765 belongs to `C:\Projects\Orion\background.py`;
- display is 3840x2160 at 60 Hz and no movie is active;
- `C:\Projects\Orion` still has only the tray-script local change;
- `codex/potplayer-integration` is clean;
- no temp profile backup remains.

Do not merge, push, publish or open a PR unless Richard explicitly asks.
