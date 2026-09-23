# PotPlayer feasibility checkpoint

## Status

PotPlayer support is **not implemented or enabled**. The protocol research is
promising, but the feasibility gate has not been crossed: StreamGaffer has not
yet observed the current PotPlayer release return both a genuine playing file
path and a trustworthy playback state.

No PotPlayer installation or running PotPlayer process was present on the
development PC on 23 September 2026. In accordance with the live-test safety
rule, the research did not install or start PotPlayer, open media, change a
track, change the display, change Windows spatial audio, reconnect HDMI or run
the normal StreamGaffer background process against a player.

Implementation must remain blocked until Richard is present and gives explicit
permission immediately before the controlled live validation below.

## Evidence reviewed

Kakao's official update history identifies `260819` (19 August 2026) as the
current release:

<https://t1.kakaocdn.net/potplayer/PotPlayer/v4/Update2/UpdateEng.html>

The strongest message-protocol evidence found is the community-maintained
`InternalSimpleCmd.h` added to `ld3l/PotPlayerControl` on 22 August 2026. Its
commit message traces the header to a Daum Cafe post titled “PotPlayer SDK” and
says that post was updated on 29 August 2023:

- <https://github.com/ld3l/PotPlayerControl/blob/main/InternalSimpleCmd.h>
- <https://github.com/ld3l/PotPlayerControl/commit/8c8902a0aa4656d4ba8f3791975cbce75f7462b7>

The evidence describes the following read operations. StreamGaffer has not
copied the third-party implementation and will not add its JNA dependency.

| Message | Community-described result |
| --- | --- |
| `WM_USER`, `0x5002` | Total time in milliseconds |
| `WM_USER`, `0x5003` | Progress time in milliseconds |
| `WM_USER`, `0x5004` | Current time in milliseconds |
| `WM_USER`, `0x5006` | Playback state |
| `WM_USER`, `0x6030` | Video width |
| `WM_USER`, `0x6031` | Video height |
| `WM_USER`, `0x6032` | Video frames per second multiplied by 1,000 |
| `WM_USER`, `0x6020` | Request `POT_GET_PLAYFILE_NAME` callback |

For `POT_GET_PLAYFILE_NAME`, the described request places a receiver window
handle in `lParam`. PotPlayer then sends that window `WM_COPYDATA`; the
`COPYDATASTRUCT.dwData` value is `0x6020`, and the payload is described as
UTF-8. Microsoft's `WM_COPYDATA` contract requires the receiver to copy and
validate the bytes during message handling because the source buffer is only
valid for the duration of that call:

<https://learn.microsoft.com/en-us/windows/win32/dataxchg/wm-copydata>

This is useful evidence, not a supported Kakao API guarantee. PotPlayer's
official product and update pages do not document the interface or promise
compatibility. StreamGaffer must therefore describe the eventual adapter as
Windows-only, opt-in, best-effort and version-gated.

## Unresolved feasibility questions

These points cannot be settled by the header alone:

1. The current `260819` x64 build must be shown to answer all read requests
   without changing playback.
2. Playback-state evidence conflicts at the stopped boundary. The newly found
   header says `0 = Stopped`, while older community implementations handle
   `-1 = Stopped`. Only `1 = Paused` and `2 = Running` are consistently
   described. An adapter must not guess how an idle or unsupported response
   should be interpreted.
3. The filename callback's exact byte count, terminator behaviour, Unicode
   handling and response timing need observation on the current build.
4. The returned value must be the real current local file, not a display name,
   retained previous file, playlist entry or transient value from a different
   instance.
5. The video values must be checked against a known file and correlated with
   the same playing instance. FFprobe should remain authoritative for media
   analysis once a genuine path is established.
6. PotPlayer's ARM64 build is new in `260819`; its window class, executable
   identity and message behaviour are unverified and must remain unsupported.

## Selected audio-track limitation

The reviewed read interface exposes volume, time, playback state, file name
and basic video properties, but no selected-audio-track identity. The much
larger community command table contains a command that opens the audio-stream
menu; that is a control action, not a trustworthy read of the selected track.

Unless a separate read-only, current-version interface is proven, PotPlayer
must have the same explicit limitation as VLC: StreamGaffer analyses the
file's tagged default audio track and does not claim to know a different track
selected in PotPlayer. It must not infer selection from a menu, window title,
track label, receiver sound mode or a file's list of tracks.

## Fail-closed adapter design

If the live gate passes, the provider should follow these boundaries:

- Enumerate top-level Windows desktop windows and match exact, live-validated
  PotPlayer window classes. Do not read the window title.
- Resolve each candidate window to its process ID with
  `GetWindowThreadProcessId`, then require an expected PotPlayer executable
  identity and a live-validated file version. Do not enumerate open process
  handles.
- Refuse ambiguity: zero candidates means unavailable; more than one candidate
  process or player window means unsupported until the user closes the extra
  instance.
- Use bounded `SendMessageTimeoutW` calls with hung-window and window-exit
  handling. Any timeout, invalid handle, unexpected return, malformed callback
  or access/elevation failure means no playback evidence.
- Own a small private receiver window and message loop for `WM_COPYDATA`.
  Accept only the expected `0x6020` data type from the exact queried PotPlayer
  process, enforce a conservative byte limit, copy the payload immediately,
  decode strict UTF-8 and reject embedded NULs or malformed data.
- Require one absolute, normal Windows drive or UNC path that resolves to a
  file for the StreamGaffer user. Reject device paths, relative paths, URLs,
  nonexistent files and inaccessible paths.
- Read status before and after the filename callback and require the same
  active state from the same window. Treat only live-validated Running and
  Paused values as an active cinema session. Stopped, changing or unknown
  values produce no `PlaybackRequest`.
- Keep paths out of diagnostics and ordinary logs. Pass a confirmed path only
  to the existing FFprobe pipeline and privacy-safe playback model.
- Do not add playback controls. The adapter is observation-only.

`SendMessageTimeoutW` is important because a normal `SendMessage` can block on
an unresponsive player. Microsoft's API exposes `SMTO_ABORTIFHUNG` and
`SMTO_ERRORONEXIT` for this case:

<https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-sendmessagetimeoutw>

StreamGaffer runs at logon as the signed-in user with `Interactive` logon type
and `Limited` run level, so it normally shares the user's desktop session.
PotPlayer running elevated is intentionally unsupported: Windows User
Interface Privilege Isolation can block custom messages from a lower-integrity
process, and StreamGaffer must report that as unavailable rather than elevate
or weaken message filters:

<https://learn.microsoft.com/en-us/windows/win32/api/winuser/nf-winuser-changewindowmessagefilterex>

## Controlled live-validation gate

This sequence is not authorised by this checkpoint. Run it only with Richard
present and after he gives explicit permission immediately beforehand.

1. Record the PotPlayer architecture and executable product/file version.
   Begin with the official x64 `260819` build; do not include ARM64 in the
   first support claim.
2. Keep the normal StreamGaffer background process stopped. Run a standalone,
   observation-only protocol probe so no display, spatial-audio, HDMI or
   receiver action can occur.
3. With one PotPlayer instance, observe the idle response. Record every raw
   return without treating it as playback.
4. Richard manually opens a known local video and controls Play/Pause/Stop.
   Query only the getter messages above. Confirm state transitions, total and
   current time, video width/height/fps and the `0x6020` UTF-8 callback against
   the known file.
5. Confirm Stop cannot leave a retained path that StreamGaffer mistakes for
   active playback. Confirm closing the player during a query and a deliberately
   unresponsive test double both fail within the timeout.
6. Separately exercise injected automated cases for multiple instances,
   malformed callbacks, invalid paths, process disappearance, access denied,
   elevation mismatch, unsupported versions and every timeout boundary. Do not
   create extra real player instances solely for those negative cases unless
   Richard separately approves it.
7. Record whether any read-only selected-audio getter exists. If none is
   demonstrated, retain the default-audio-track limitation above.
8. Only after the evidence is reviewed should provider integration, setup UI,
   diagnostics and safe regression coverage begin. Any player update starts
   unavailable until its protocol behaviour is revalidated or an explicitly
   reviewed compatibility policy is adopted.

## Checkpoint handoff — 23 September 2026

- Branch: `codex/potplayer-integration`
- Baseline: `0fbaa45` (`origin/main` after a fresh fetch)
- Working tree before this document: clean
- Implementation: none; PotPlayer remains absent from the provider loader,
  setup, settings, diagnostics and player catalogue
- Automated tests: not required for the read-only research itself; no product
  code or configuration changed
- Live test: not run; blocked by the explicit Richard-present permission gate
- Installer/background process: not built, installed, stopped or changed
- Main risks: unofficial unsupported protocol, unresolved current-build
  callback/state semantics, no selected-audio identity, multiple-instance and
  UIPI/elevation ambiguity, and unverified ARM64 behaviour
- Next action: obtain Richard's immediate explicit permission for the controlled
  x64 `260819` observation-only validation above; do not implement or publish a
  provider before it passes
