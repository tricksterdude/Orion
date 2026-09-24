# PotPlayer playback monitoring

## Support status

StreamGaffer includes an experimental, opt-in PotPlayer playback provider for
Windows. It is deliberately best-effort because PotPlayer does not publish or
guarantee this message interface.

The compatibility gate is exact: the supported x64 runtime file version is
`1.7.23122.0`, shipped with PotPlayer `26.08.19.0` / release `260819`.
Other versions and architectures remain unavailable until they receive the same
controlled validation. Updating PotPlayer can therefore make the provider
unavailable by design.

No MSI, service, scheduled-task, elevation or background-process behavior is
changed by this integration.

## What the provider reads

The provider sends only the community-described `POT_GET_*` messages below.
It never sends Play, Pause, Seek, Stop or any other playback control.

| Message | Read result |
| --- | --- |
| `WM_USER`, `0x5002` | Total time in milliseconds |
| `WM_USER`, `0x5003` | Progress time in milliseconds |
| `WM_USER`, `0x5004` | Current time in milliseconds |
| `WM_USER`, `0x5006` | Playback state |
| `WM_USER`, `0x6020` | UTF-8 current-file callback via `WM_COPYDATA` |
| `WM_USER`, `0x6030` | Video width |
| `WM_USER`, `0x6031` | Video height |
| `WM_USER`, `0x6032` | Frames per second multiplied by 1,000 |

The protocol evidence is the community-maintained
[`InternalSimpleCmd.h`](https://github.com/ld3l/PotPlayerControl/blob/main/InternalSimpleCmd.h),
traced by its repository to a Daum Cafe “PotPlayer SDK” post. PotPlayer's
[official update history](https://t1.kakaocdn.net/potplayer/PotPlayer/v4/Update2/UpdateEng.html)
identifies `260819` as the tested release, but does not document or support the
message interface.

The private callback receiver follows Microsoft's
[`WM_COPYDATA` lifetime rules](https://learn.microsoft.com/en-us/windows/win32/dataxchg/wm-copydata).
Every request is bounded with
[`SendMessageTimeoutW`](https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendmessagetimeoutw)
using hung-window and exited-window protection.

## Fail-closed boundaries

PotPlayer monitoring becomes unavailable rather than guessing when any of these
conditions is present:

- the host is not Windows;
- there is no PotPlayer process, more than one process, or more than one exact
  PotPlayer top-level window;
- the process cannot be inspected, including an elevation/UIPI mismatch;
- the executable identity, x64 window class or runtime version is not the
  controlled-test identity;
- a bounded query or filename callback times out or fails;
- the callback type, sender, size, NUL layout or strict UTF-8 payload is invalid;
- playback state changes during the observation or is not Paused (`1`) or
  Running (`2`);
- the callback is not an existing absolute drive/UNC file, or is a URL,
  relative path, device path, missing path or directory.

Window titles are never read. Process handles are not scraped. Full paths are
not included in diagnostics or ordinary error messages. Once a genuine local
path is established, the existing FFprobe pipeline remains authoritative for
picture and audio metadata.

Stopped values are intentionally inactive even if PotPlayer retains the last
filename. On the tested build, natural completion returned `0` with the path
retained, while explicit Stop returned `-1`; neither can create a
`PlaybackRequest`.

## Setup and ownership

Select **PotPlayer** under playback monitoring in Setup. Keep exactly one
non-elevated PotPlayer x64 instance open in the same signed-in Windows session
as StreamGaffer.

When PotPlayer is selected, Diagnostics shows whether getter-only monitoring is
ready. An unverified build, ambiguous process/window, privilege mismatch or
unavailable instance is reported as action required without exposing media
paths. No PotPlayer row appears when the provider is not selected.

The two ownership switches are independent and off by default:

- enable **PotPlayer changes the display refresh rate** only if PotPlayer
  already performs refresh switching;
- enable **PotPlayer sends compressed audio directly to the receiver** only if
  PotPlayer is configured for HDMI bitstreaming.

These switches prevent StreamGaffer from competing with player-owned display or
audio behavior. The provider itself remains observation-only.

## Selected audio-track limitation

The getter protocol has no trustworthy selected-audio-track identity.
StreamGaffer therefore analyses the file's tagged default audio track. Changing
tracks in PotPlayer mid-file is invisible: the report does not change and an
audio-format handover cannot be triggered from that selection.

PotPlayer may briefly report its playback state as stopped while rebuilding the
audio graph for a track change. StreamGaffer requires that inactive state to
remain present across three consecutive polls before ending the session, so the
temporary transition does not trigger display and audio restoration.

StreamGaffer does not infer the selected track from a menu, window title, track
label, receiver sound mode or the file's list of tracks.

## Controlled Windows validation — 23 September 2026

Richard was present and explicitly authorized the live test. The normal
StreamGaffer background process remained untouched. A private, silent,
320x180, 24 fps, 30-second local fixture was used; display mode, Windows spatial
audio, HDMI and receiver state were not changed.

Observed on PotPlayer x64 `26.08.19.0`, runtime `1.7.23122.0`, class
`PotPlayer64`:

- idle before any file: state `-1`, empty filename callback, zero timing and
  video values;
- Running: state `2`, exact Unicode fixture path, 29,994 ms duration,
  320x180 and 24,000 scaled fps;
- Paused: state `1`, the same exact path and media values;
- natural completion: state `0` with the last path retained, correctly
  inactive;
- explicit Stop: state `-1` with the last path retained and numeric values
  reset, correctly inactive;
- a transient second PotPlayer process was refused as ambiguous;
- repeated post-implementation idle polls exercised the production controller
  and its private callback receiver. This found a receiver-class reuse bug,
  which was fixed with a unique private class per poll and covered by a
  regression test.

- the production playback provider was then exercised end to end against a
  visible PotPlayer instance and a silent 60-second local fixture. It emitted
  one `PlaybackRequest` with the exact file, 320x180, 24 fps, H.264 and AAC,
  with both ownership switches off by default, then emitted exactly one stop
  callback after the validation harness stopped playback. This follow-up found
  and fixed a runtime integration gap so PotPlayer's explicit display and HDMI
  audio ownership switches now use the established MPC-HC safety paths.
- with PotPlayer selected, the production Diagnostics integration reported
  Healthy through the real getter protocol without exposing the media path.

## Follow-up physical validation — 24 September 2026

A real multi-track remux was used to create two 45-second stream-copy fixtures:
one with its TrueHD Atmos 7.1 track as default and one with its DTS-HD MA 7.1
track as default. The original movie was not changed.

- Starting from the Dolby Atmos Windows spatial format, the DTS-default fixture
  switched the display from 60 Hz to 23 Hz, selected DTS:X, remained audible,
  and the Denon reported `DTS:X MA`. Closing PotPlayer restored 60 Hz and the
  original Atmos setting and cleared both recovery checkpoints.
- Switching the original movie from its Atmos track to its DTS-HD MA track
  mid-file caused no second HDMI blackout, audio continued, and StreamGaffer
  retained the active 23 Hz session instead of reporting a false stop. As
  documented above, the reported source audio and Windows spatial format stayed
  on the default Atmos track because PotPlayer exposes no selected-track getter.
- With DTS:X deliberately established as the pre-playback baseline, the
  Atmos-default fixture selected the Dolby Atmos Windows format and remained
  audible. The Denon showed `DOLBY DSUR`, so this verifies the Windows control
  path but not native TrueHD Atmos bitstream delivery. PotPlayer remained in its
  tested decoded-output configuration and `potplayer_audio_passthrough` stayed
  off.

The one-off Play/Pause/Stop controls used to create live states belonged only to
the controlled validation harness. They are not present in StreamGaffer's
controller or provider.

## Handoff

- Branch: `codex/potplayer-integration`
- Current-main integration: merged through `51a7920` on 23 September 2026
- Research checkpoint: `b7cc435`
- Provider: Windows-only, opt-in, getter-only, exact-version gated
- Automated verification: all 105 safe Windows CI scripts pass on the merged
  tree, including PotPlayer, Android TV, network access and mpv coverage
- Live verification: getter protocol passed Running, Paused, natural completion,
  explicit Stop, Unicode path and ambiguity checks; the production provider
  emitted verified media metadata and exactly one stop callback. A visible,
  silent 1280x720 23.976 fps test pattern then passed replay, five-second pause,
  resume and Stop with no duplicate or false callbacks and no unexpected HDMI
  blackout. Refresh switching and audible receiver output were not exercised by
  that standalone-provider test.
- Installer/service changes: none
- Remaining risks: unofficial protocol compatibility, unsupported x86/ARM64 and
  future PotPlayer builds, no selected-audio identity, and normal Windows UIPI
  restrictions
- Next action: run the full-runtime refresh-switching and low-volume audio
  physical tests; do not merge or publish from this task
