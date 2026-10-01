# MPC-BE playback

## Known gotcha: MPC-BE's own internal audio pass-through settings can hang it

**Found live 2026-09-26, confirmed outside StreamGaffer entirely.** If
MPC-BE's own *Options → Playback → Internal Filters → Audio Decoders →
Pass-through (S/PDIF, HDMI)* checkboxes (AC-3, E-AC-3, TrueHD, DTS-HD) are
enabled, switching the audio track - by mouse, with StreamGaffer not even
running - can lock MPC-BE up: video stops, it never resumes, and it can't
be closed from within MPC-BE itself. Confirmed by testing with StreamGaffer
completely out of the loop (MPC-BE launched normally, track switched with
the mouse) - the hang reproduced identically, ruling out anything
StreamGaffer's own code does. Disabling those pass-through checkboxes
fixed it immediately.

This is MPC-BE's own internal decoder conflicting with itself, not
something StreamGaffer causes or can fix in code - but it's a real risk
for Phase 1 testers, since videophile users are exactly the audience likely
to already have MPC-BE's own pass-through options configured (independent
of StreamGaffer, which manages the *Windows* audio format instead of
MPC-BE's own internal pass-through). **Recommend testers leave these
options off** and let StreamGaffer/Windows own the audio format instead -
worth a call-out in whatever setup guidance reaches MPC-BE testers, and
worth deciding whether StreamGaffer should actively detect and warn about
this in Setup rather than relying on documentation alone.

## Status

MPC-BE support is implemented and fully live-verified, including a real
selected-audio-track getter (see "A second interface" below) that closes
the limitation described in the next section for a StreamGaffer-launched
slave-mode instance. Passes the full Windows safe regression suite locally.
Base detection via `variables.html` was live-tested on Richard's own PC on
23 September 2026 (see "Live verification" below); the WM_COPYDATA
audio-track getter, its launch button, and a full real
`CinemaStateMonitor`-integrated session (real Windows display switch, real
HDMI audio reconnect, audible correct sound through all of a file's audio
tracks) were live-tested on 24 September 2026 (see the two "Live
verification"/"Full end-to-end" sections near the end of this document).
PR #131 (the base `variables.html` work) is still open, awaiting Codex's and
another Claude session's review before merge; the audio-track-getter work
described later in this document is on a separate local branch,
`claude/mpc-be-audio-track-api`, not yet pushed or opened as a PR.

Although MPC-BE and MPC-HC share history and similar names, this
implementation does not assume MPC-BE behaves like MPC-HC. Everything below
was confirmed by reading MPC-BE's own C++ source
(`Aleksoid1978/MPC-BE` on GitHub, `src/apps/mplayerc/WebClient.cpp` and
`src/apps/mplayerc/res/web/variables.html`), not by assumption.

## Safe connection

MPC-BE has no JSON status endpoint - `/status.json` does not exist. The
machine-readable page is `/variables.html`, a fixed HTML template with
`[token]` placeholders the C++ web server (`CWebClientSocket::OnVariables`)
substitutes with real values before sending. StreamGaffer parses this HTML
with a small, narrow pattern matching only the known `<p id="...">value</p>`
fields the template always contains - the same safe, template-specific
technique already used elsewhere in StreamGaffer, not general HTML parsing.

Enabled via **View → Options → Webinterface → "Listen on Port"** (default
**13579** - the same default MPC-HC uses). There is no password/authentication
in the web server code at all, the same as MPC-HC - StreamGaffer itself
connects only through `http://127.0.0.1:<port>/` on this PC.

**Correction, 2026-10-01: MPC-BE's web interface is NOT localhost-only by
design** - a previous version of this document claimed it was, which was
wrong. Read directly from MPC-BE's own real source
(`AppSettings.cpp`/`WebServer.cpp` in `Aleksoid1978/MPC-BE`):
`fWebServerLocalhostOnly` defaults to **false**, and is the separate
**"Allow access from localhost only"** checkbox on the same Webinterface
page - `WebServer.cpp`'s `OnAccept` only rejects a non-127.0.0.1 connection
when that box is actually checked. Left off (the default), the web
interface - now including the command endpoint `toggle_pause()`/`close()`
use below, not just the read-only `variables.html` status page - is
reachable from anywhere that can reach this PC's network, with no
password. This matters more now than when this interface was read-only.

In MPC-BE:

1. Open **View → Options → Webinterface**.
2. Turn on **Listen on Port**.
3. Turn on **"Allow access from localhost only"** too - a separate
   checkbox, not implied by the first one.
4. If MPC-HC also runs on this PC, give MPC-BE a **different port** -
   both default to 13579, the same clash Jellyfin/Emby sharing port 8096
   already warns about.
5. Enter the same port in StreamGaffer Setup.

## What StreamGaffer reads

`variables.html` supplies the current file (`file`/`filepath`), Playing/
Paused/Stopped state (the same DirectShow `OAFilterState` integers MPC-HC
uses: 0/1/2), and a coarse `hdr` string read live from the connected video
renderer's pin format: `"HDR"`, `"HDR(HLG)"`, `"SDR"`, or `"n/a"`. A Paused
file remains one active cinema session; MPC-BE can keep reporting the
last-loaded path after Stop, so StreamGaffer requires the live Playing/
Paused state as well as a non-empty path. `size` is a human-formatted
string (e.g. "4.2 GB"), not raw bytes, and is not used for anything.

For a normal local file, StreamGaffer analyses the actual file with
FFprobe, the same as MPC-HC and Kodi - that is the source of frame rate,
colour/HDR information and audio properties. If the file cannot be
analysed, StreamGaffer falls back to `variables.html`'s own `hdr` string as
the only real technical fact available; frame rate, exact codec and
Atmos/DTS:X presence stay genuinely unknown in that case, the same posture
as VLC's fallback path. `"HDR"` and `"HDR(HLG)"` are both reported as a
generic HDR fact (never a specific HDR10/HDR10+/Dolby Vision claim, since
the renderer's pin format cannot tell those apart); `"SDR"` is reported as
SDR; `"n/a"` stays unknown rather than being guessed as SDR.

## Known limitation - no audio-track information at all

This is the real, confirmed gap, and it is **worse than VLC, not level with
MPC-HC**:

- **MPC-HC**'s `status.json` has an `audio.tracks`/`audio.active` structure
  that tells StreamGaffer which track is currently selected, so it notices
  a manual mid-file track switch (e.g. Dolby → DTS) and reconnects HDMI
  audio after a same-rate format change.
- **VLC**'s `status.json` does not say which track is *currently* selected,
  but it does list every track's Type/Codec in the file.
- **MPC-BE**'s `variables.html` carries no audio-track information
  whatsoever - no track list, no selected index, no codec name. (A separate,
  unused `OnStatus` handler in the same source file returns a JS-callback
  string with strictly less information - no audio, no HDR - and is not
  used for anything.)

Consequences, following directly from the source (not yet confirmed live):

- StreamGaffer always analyses the file's own default audio track with
  FFprobe; there is no selected-track index to pass in, unlike MPC-HC.
- Switching tracks mid-playback is invisible to StreamGaffer in the same
  way it is for VLC: the file path hasn't changed, so no new
  `PlaybackRequest` fires, and the automatic same-rate HDMI reconnect never
  triggers.

This is documented in StreamGaffer's Setup and Settings pages next to the
MPC-BE fields, not just here.

**Update, 24 September 2026:** this gap is closeable, not permanent, and is
now live-confirmed, not just researched - see "A second interface: the
WM_COPYDATA audio-track getter" and "Live verification of the WM_COPYDATA
piece" near the end of this document. A real mid-file audio-track switch
(TrueHD Atmos to DTS-HD MA) was correctly detected on Richard's own PC. The
summary above stays correct for `variables.html` itself; it is no longer the
whole picture.

## Display and audio ownership

`variables.html` does not report whether MPC-BE or madVR is configured to
switch refresh rate, and it does not report whether the active audio filter
is bitstreaming - the same gap MPC-HC's status page has. Setup therefore
keeps the same two separate, off-by-default choices used for MPC-HC:

- **MPC-BE or madVR changes the display refresh rate** - StreamGaffer
  observes playback and receiver/television state but makes no competing
  display switch.
- **MPC-BE sends compressed audio directly to the receiver** - StreamGaffer
  leaves the Windows spatial-audio setting unchanged.

## Live verification - 23 September 2026

Richard ran this test himself against his real cinema PC, with MPC-BE 1.9.1.0
actually installed and its web interface enabled on port 13580 (a different
port than MPC-HC's 13579, as this document already recommended).

- Direct confirmation of the raw `variables.html` response (fetched with
  `fetch()` from a browser tab pointed at the real page, not assumed):
  the field set matched this document's research exactly, plus two extra,
  unused fields (`filepatharg`, `filedirarg`) the parser correctly ignores.
  The idle instance reported `state: -1` before any file was loaded - the
  same `-1`/idle quirk MPC-HC 2.8.2 has - and `MpcBeController.now_playing()`
  correctly treated it as no playback, confirming the defensive design
  rather than a specific assumed value.
- `MpcBeController` and `MpcBePlaybackProvider` were run directly against
  the live instance (not just the test suite's fakes) while a real title was
  playing: a 1080p Blu-ray REMUX with Dolby TrueHD/Atmos, DTS-HD MA 7.1 and
  AC3 tracks. The real Windows file path was parsed correctly, and FFprobe
  correctly analysed the file's default track: 1920x1080, 23.976 fps, H.264
  High profile, SDR, Dolby TrueHD + Atmos 7.1 at 48kHz.
- With StreamGaffer's full background runtime running from this branch and
  MPC-BE the only enabled playback provider, playing the same title live
  produced this from the real log: playback detected, a display recovery
  checkpoint saved, metadata received (`Source: MPC-BE`, `23.976` FPS), and
  the display switched from `3840x2160 @ 120 Hz` to `3840x2160 @ 23 Hz`.
  Richard confirmed picture and sound were fine at the new rate.
- **The known audio-track limitation was confirmed live, not just assumed:**
  switching MPC-BE's audio track mid-file produced a brief audible click and
  no visible confirmation that a switch even happened, but StreamGaffer's
  log shows zero activity across the switch - no new detection event, no
  display change, no reconnect attempt - exactly the documented, expected
  gap. The AVR was not observed to change during this switch either.
- Stopping playback produced the expected sequence in the log: an 8-second
  grace wait (`Playback stop reported; waiting 8 seconds for a resume or
  next title`), then `Playback stopped`, then `Desktop display mode
  restored`. Richard confirmed the screen visibly returned to normal.

This test proves MPC-BE detection, the real `variables.html` shape and idle
quirk, FFprobe-based technical analysis, the StreamGaffer-owned display
switch/restore path, and the documented audio-track limitation, all against
a real MPC-BE installation. It does **not** yet prove receiver/AVR
coordination specifically (AVR automatic control was not exercised in this
pass), the direct-audio-passthrough ownership choice, MPC-BE/madVR-owned
display switching, or MPC-BE and MPC-HC actually running at the same time
on the same PC (only MPC-BE was enabled as a monitored provider for this
test).

## What was built

- [`app/mpc_be_controller.py`](../app/mpc_be_controller.py),
  `MpcBeController` - reads `/variables.html` with a small `re`-based
  parser, matching each `<p id="...">value</p>` field. Config field:
  `mpc_be_port` only (always `127.0.0.1`, no host field - matching MPC-HC's
  localhost-only design, not VLC's networked one). No `SecureSettingsStore`
  key - no password exists to store. A response is only accepted as a
  genuine MPC-BE `variables.html` page when it carries all of
  `file`/`filepath`/`state`/`hdr`/`version` and `state` parses as an
  integer - the same defensive posture MPC-HC's version/shape check uses to
  reject an unrelated local web service.
- [`app/providers/playback/mpc_be.py`](../app/providers/playback/mpc_be.py),
  `MpcBePlaybackProvider` - reuses `app/technical/kodi_probe.py`'s
  `KodiProbe` directly (the same class `MpcHcPlaybackProvider` already
  uses), calling `probe.analyse(file_path)` with no `audio_index`/
  `audio_codec`, since there is nothing to pass. Poll loop keyed on
  `filepath` alone (not a `(path, audio_index)` tuple like MPC-HC's).
- Registration: `ProviderManager.PROVIDERS["MPC-BE"]`,
  `SetupProfileManager.SUPPORTED_PROVIDERS`, `PLAYBACK_MONITOR_LABELS`, and
  matching Setup/first-run wizard fields (port plus the two ownership
  checkboxes, same layout as MPC-HC's).
- MPC-BE has **no** installed-player detection or launch button, unlike
  Stremio/Nuvio/MPC-HC - that capability is out of scope for this
  integration; it was not part of the approved plan and is a separate,
  optional future addition if wanted.
- Tests: `tests/test_mpc_be_controller.py` and
  `tests/test_mpc_be_playback.py`, mirroring the MPC-HC test files, adjusted
  for HTML parsing and the absence of any audio-index concept. Both are
  part of the Windows safe regression suite
  (`.github/workflows/windows-tests.yml`).

## Live-test gate

Before calling MPC-BE support complete:

1. ✅ Confirm MPC-BE is detected through its localhost-only `variables.html`
   page, with MPC-HC (if also installed) on a different port. Confirmed
   23 September 2026 on port 13580.
2. ✅ Play a known local title and confirm StreamGaffer records the selected
   file. There is no selected-audio-track fact to confirm - only that the
   file's own default track is analysed correctly. Confirmed.
3. ✅ With MPC-BE/madVR display switching off, confirm StreamGaffer requests
   the expected mode and restores the original desktop mode after Stop.
   Confirmed: 120 Hz → 23 Hz on playback, restored to 120 Hz on Stop.
4. Exercise the saved direct-audio choice that matches the actual LAV Audio
   configuration, the same way MPC-HC's live test did. Confirm audible
   sound and record exactly what the receiver displays without treating
   that label as source proof. **Not yet exercised** - this pass used
   StreamGaffer's own Windows audio management, not the direct-passthrough
   choice.
5. ✅ Confirm switching MPC-BE's audio track mid-file is invisible to
   StreamGaffer (the expected, documented limitation) rather than causing
   an error. Confirmed live - zero log activity across the switch.
6. Confirm the normal Windows sound and desktop mode are usable after the
   test, and review Playback History for display, audio and receiver
   recovery. Desktop/sound confirmed usable after Stop; Playback History
   review not yet done.

Remaining before this is fully proven: the direct-audio-passthrough choice,
AVR/receiver coordination specifically, MPC-BE/madVR-owned display
switching, and MPC-BE running alongside MPC-HC at the same time.

No installer build is part of this milestone.

## Implementation handoff

- Branch: `claude/mpc-be-player-support`
- Baseline: `18dbd0c` (`main` after PR #130/mpv merged) - already includes
  VLC (#129) and MPC-HC.
- Research commit: `a709ddd` (`Research MPC-BE's web interface and record
  an implementation handoff`) - read MPC-BE's actual C++ source
  (`Aleksoid1978/MPC-BE`, `WebClient.cpp`'s `OnVariables`/`OnStatus`,
  `res/web/variables.html`, `AppSettings.h`'s `APP_WEBSRVPORT_DEF 13579`),
  not assumption or live testing.
- New modules: `app/mpc_be_controller.py`,
  `app/providers/playback/mpc_be.py`.
- Final automated result: full Windows safe regression suite (compilation
  plus every script in `.github/workflows/windows-tests.yml`, including the
  two new MPC-BE test files) passing locally.
- Live result: **passed** on 23 September 2026 against a real MPC-BE 1.9.1.0
  installation - detection, the real `variables.html` shape and idle quirk,
  FFprobe analysis, the display switch/restore path, and the documented
  audio-track limitation were all confirmed live. See "Live verification"
  above for full detail.
- Remaining risks: the direct-audio-passthrough ownership choice,
  receiver/AVR coordination, and MPC-BE/madVR-owned display switching were
  not exercised in this pass; MPC-BE and MPC-HC running at the same time on
  the same PC was not tested together (only MPC-BE was enabled as a
  monitored provider for this test, on a different port than MPC-HC's
  default).
- Next action: get Richard's explicit go-ahead to merge after CI passes and
  Codex's/another Claude session's review - this PR does not merge on CI
  passing alone, and stays open for that review regardless of this live
  result.

## A second interface: the WM_COPYDATA audio-track getter

Richard asked whether the "no audio-track information whatsoever" limitation
above was really unsolvable, or whether it deserved the same kind of second
look Codex gave PotPlayer (which turned out to have an unofficial local
getter channel beyond its obvious HTTP-ish surface). It was worth a second
look, and this time the answer is genuinely better than PotPlayer's: MPC-BE
has one.

**What it is.** MPC-BE ships its own unofficial remote-control API,
`src/apps/mplayerc/mpcapi.h` in `Aleksoid1978/MPC-BE` (read directly from
that source, the same discipline as everything else in this document) - a
`WM_COPYDATA`-based Windows message protocol, separate from `variables.html`
and the web server entirely. It includes `CMD_GETAUDIOTRACKS`, which MPC-BE
answers with `CMD_LISTAUDIOTRACKS`: every audio track's name, plus which one
is currently active. That is a genuine getter for exactly the fact
`variables.html` has never had.

**The catch, and it's a real one.** This channel is not "poll an
already-running MPC-BE" the way `variables.html` is. Per `mpcapi.h`'s own
documentation, MPC-BE must be *launched* with `/slave <hwnd>` on its command
line, where `<hwnd>` is a window handle a host process already owns; MPC-BE
then sends that window a `CMD_CONNECT` handshake with its own handle, and
only after that will it answer `CMD_GETAUDIOTRACKS`. There is no way to
attach this channel to an MPC-BE window that's already open - the community
`unifiedremote/MPC-BE-Remote` project, for comparison, does not use this API
at all; it sends plain `WM_COMMAND` menu-shortcut codes to whatever MPC-BE
window it finds, which is control-only and was never going to answer a
"what's selected" question either way.

So this closes the audio-track gap only for an MPC-BE process StreamGaffer
itself starts in slave mode - not for an MPC-BE window Richard opens the
ordinary way (double-clicking a file, a shortcut, Kodi's external-player
hand-off, etc.). Those keep exactly today's behaviour: `variables.html`
detection, no selected-track information, nothing about this branch changes
that path at all.

**What this branch adds**, on top of PR #131's already-merged-ready work
(merged into this branch's history, not into #131 itself):

- `app/mpc_be_slave_client.py` - the protocol constants (read from
  `mpcapi.h`), pure payload parsing (`parse_audio_tracks`,
  `selected_audio_track`), and `MpcBeSlaveSession`, a Win32
  message-only-window client built with `ctypes` (the same convention
  `app/nuvio_controller.py` already uses, no new dependency). It launches
  MPC-BE with `/slave <hwnd>`, waits for the `CMD_CONNECT` handshake, and can
  then ask `CMD_GETAUDIOTRACKS` and parse the reply.
- `MpcBeController` gained an optional `slave_session` constructor argument.
  With none supplied (the default, and every existing call site), behaviour
  is completely unchanged. When a connected session is supplied,
  `now_playing()` folds in `selected_audio_index`/`selected_audio_name`.
- `MpcBePlaybackProvider` now mirrors `MpcHcPlaybackProvider` exactly: it
  keys on `(path, selected_audio_index)` instead of `path` alone, adds the
  same free-text `_audio_codec_hint()` matcher, and passes
  `audio_index`/`audio_codec` into `KodiProbe.analyse()`. A mid-file track
  switch is now detectable the same way MPC-HC's already is - but only for a
  slave-launched instance.
- `tests/test_mpc_be_slave_client.py` - full coverage of the protocol
  constants and payload parsing (the part that's genuinely verifiable
  without a live Windows message loop): normal track lists, the `-1`/`-2`
  no-tracks/no-file sentinels, an out-of-range or malformed active index,
  and the default MPC-BE x64/x86 install-path lookup.
- `tests/test_mpc_be_controller.py` / `tests/test_mpc_be_playback.py` -
  extended with a connected slave session, a not-yet-connected one, and one
  that raises, confirming ordinary playback detection never breaks because
  of this.

**What is deliberately not built yet:** a Setup/UI "launch MPC-BE" button
(mirroring MPC-HC's) that would actually start a slave-mode session in
normal use. PR #131 documented that MPC-BE has no launch button at all,
by design, out of scope for that PR - wiring one up is real additional
surface (routes, `player_capabilities.py`, templates) better done once the
core WM_COPYDATA mechanism is proven to actually work at all.

## Live verification of the WM_COPYDATA piece - 24 September 2026

The core mechanism has now been tested against a real MPC-BE process on
Richard's actual PC, the morning after it was built. Two real bugs were
found and fixed in the process - both classic 64-bit `ctypes` pitfalls that
only a genuine live test could have caught:

- **`CreateWindowExW` failed outright** the first run
  (`MpcBeSlaveError: Could not create the listener window`). Cause: none of
  the Win32 API calls had explicit `argtypes`/`restype` declared. Without
  them, `ctypes` guesses each argument's marshaling from its Python type,
  which silently mis-handles pointer-sized values (`HWND`, `HINSTANCE`,
  `LRESULT`) on 64-bit Windows. Fixed by adding a `_bind_api()` step that
  declares the full prototype for every user32/kernel32 function used,
  matching the careful style `app/nuvio_controller.py` already follows.
- **`SendMessageTimeoutW` then raised `ctypes.ArgumentError`** on the actual
  `WM_COPYDATA` send. Cause: `WM_COPYDATA`'s `lParam` is conventionally a
  pointer to a `COPYDATASTRUCT` reused as a plain `LPARAM` integer, but
  `ctypes.byref(data)` is a `POINTER`-typed object, incompatible with an
  `LPARAM` (plain-integer) argtype. Fixed by passing `ctypes.addressof(data)`
  (a plain integer) instead.

With both fixed, a full real test passed, using
`live_test_repeated.py` (a throwaway script, not part of the codebase) to
connect once and query on demand rather than at fixed points:

1. `MpcBeSlaveSession.connect()` launched a real MPC-BE process with
   `/slave <hwnd>` and received its `CMD_CONNECT` handshake correctly -
   confirmed via real, distinct HWND values logged on both sides.
2. With no file loaded, `CMD_GETAUDIOTRACKS` correctly returned "no active
   track" (the idle sentinel), not an error or a false track.
3. With a real 4K title playing (multiple audio tracks, one of them
   TrueHD/Atmos), the getter returned a genuine, detailed track name and
   index - not just "track 3", but MPC-BE's own full label including codec,
   sample rate and channel count:
   `0 'English, English (Audio 1) [Default] (TrueHD + Atmos, 48.0 kHz, 7.1 chn)'`
4. Richard then switched MPC-BE's audio track live, in the same running
   session, to its DTS-HD MA track. A fresh query on the same connection
   correctly reported the change:
   `2 'English, English DTSHD MA 7.1 4 210 Kbps (Audio 3) (DTS-HD MA, 48.0 kHz, 7.1 chn, 24 bit)'`
   - this is the exact scenario (a manual mid-file audio-track switch)
   that was previously invisible to StreamGaffer for MPC-BE. It is no
   longer invisible over this channel.
5. Closing the listener session left MPC-BE itself completely unaffected -
   confirmed by process ID and continued playback both before and after.

**What this test deliberately did not cover:** it launched raw MPC-BE
directly, with no StreamGaffer runtime involved at all - no Windows audio,
HDMI or receiver code ran, so there was correctly no sound during this test.
That's expected and doesn't need re-checking; it says nothing about whether
the *getter* works, which is what was being tested. Also not yet exercised:
a slave-launched instance's own `variables.html` web interface (item 4
below), MPC-BE already running normally when `connect()` is attempted (item
5), and cross-privilege/elevation behaviour (item 6). These remain open:

4. Does a slave-launched MPC-BE process behave normally in every other way -
   does `/slave` change anything about playback, the UI, or its own
   `variables.html` web interface, which StreamGaffer's already-proven
   detection path also still needs to work?
5. What happens if MPC-BE is already running normally (not slave-launched)
   when this is tried - does `connect()` fail cleanly (it should refuse to
   launch a second instance, or simply time out waiting for a handshake that
   will never come), or does something worse happen? (Practical note from
   tonight: MPC-BE does not appear to enforce single-instance by default -
   a second, independent process launched successfully alongside an
   existing normal one during testing, so `connect()`'s handshake wait
   rather than any MPC-BE-side refusal is what actually protects this case.)
6. Elevation/UIPI: if MPC-BE ever runs elevated and StreamGaffer does not (or
   vice versa), Windows blocks cross-privilege `WM_COPYDATA` silently. Not
   yet checked either way.

**Still not built at all (at the time of the section above):** wiring this
into `MpcBeController`'s real polling loop end-to-end inside the actual
running app, and the Setup/UI "launch MPC-BE in slave mode" button that
would make this available in normal use rather than only through a manual
script.

## The launch button, the shared session, and full end-to-end verification - 24 September 2026 (later the same morning)

Built and live-tested the remaining piece: a real "Launch MPC-BE" capability
in Setup, the homepage's "launch a player directly" bar, and the tray - all
for free, since `PlayerCapabilityRegistry`/`home.html` are fully generic and
needed no template changes.

**The real architectural problem this raised, and how it was solved.**
`MpcBeController` instances are constructed independently in two different
places with no link between them: once in `routes.py` for the launch route,
and again inside `ProviderManager`'s generic `types[name](session,
on_playback, on_stopped)` construction for the actual polling
`MpcBePlaybackProvider`. Unlike MPC-HC's stateless HTTP polling (where any
number of independent controller objects give identical results because
they all just re-poll the same local HTTP endpoint), the slave session is a
single, stateful, in-process connection - only whoever holds that exact
Python object can query it. A launch button whose session only the launch
route's own controller could see would be invisible to the provider actually
polling playback.

Solved with a process-wide shared session
(`start_shared_slave_session()`/`get_shared_slave_session()`/
`stop_shared_slave_session()` in `app/mpc_be_slave_client.py`), the same
"class-level shared state" pattern `app/televisions/android_tv.py` already
uses for its own status cache, for the same underlying reason.
`MpcBeController._active_slave_session()` prefers an explicitly-injected
session (what the unit tests use) and otherwise falls back to this shared
one - so any independently-constructed controller anywhere in the running
app automatically sees a session connected elsewhere, with zero changes
needed to `ProviderManager` or ProviderManager's provider-construction loop.

Also closed, while doing this: `is_connected()` now also checks the
slave-launched process is still alive (`Popen.poll()`), not just that the
handshake once completed - closing the "stale session after MPC-BE closes"
gap flagged as unverified in the previous section.

**Full end-to-end live test, using the actual production code:**

1. `MpcBeController().launch()` - the exact method the Setup/homepage/tray
   button calls - launched a real MPC-BE process in slave mode and
   connected successfully.
2. A completely separate, independently-constructed `MpcBeController` +
   `MpcBePlaybackProvider` - built the same shape `ProviderManager` builds
   for real, deliberately unrelated to the controller that called `launch()`
   - started its own polling thread.
3. With a real file playing (three audio tracks: TrueHD Atmos 7.1, AC-3 5.1,
   DTS-HD MA 7.1), the provider's `on_playback` callback fired correctly for
   the initial track and correctly again after Richard switched tracks live,
   reporting the real changed `audio_codec` each time
   (`'Dolby TrueHD'` → `'DTS-HD Master Audio'` in the first pass).
4. A second, fresh round (a new slave-launched MPC-BE window, since a
   session only lives as long as the process that made it - see the note
   below) exercised switching through **all three** tracks in the same file
   one at a time via direct `now_playing()` queries against yet another
   independently-constructed controller: track 0 (TrueHD Atmos 7.1), track 1
   (AC-3 5.1, 448 kbit/s), track 2 (DTS-HD MA 7.1, 24-bit) - every one
   correctly identified, by name and codec, exactly matching what was
   selected in MPC-BE at the time.

**Practical note confirmed live: the shared session is process-scoped, not
persistent.** It lives only as long as the Python process that created it -
when a test script's process exited normally after finishing its checks, the
WM_COPYDATA listener window Windows had tied to that process was destroyed
with it, silently severing the connection to that specific MPC-BE instance
(MPC-BE itself kept running and playing fine; only the query channel to it
was gone). A later attempt to query the same window correctly - and safely -
returned no audio-track information rather than stale or wrong data,
because a fresh process's shared-session slot starts empty. This is exactly
correct behaviour for the real app (StreamGaffer runs as one continuous
process for as long as it's monitoring playback, so this isn't a real-world
gap), but it is why a second live-launched MPC-BE process was needed
partway through today's testing rather than reusing the first one.

**No display switching or audio was exercised in any of today's tests, by
design.** Every test today launched MPC-BE directly through a standalone
script or the bare `MpcBeController`/`MpcBePlaybackProvider` classes - none
of it ran through StreamGaffer's actual `CinemaStateMonitor`, display
switcher or spatial-audio code, which is what would normally react to an
`on_playback` callback. That path was already proven separately for MPC-BE's
`variables.html` detection in the "Live verification - 23 September 2026"
section above; today only closed the specific audio-track-detection gap on
top of it.

## Full end-to-end browser and CinemaStateMonitor verification - 24 September 2026 (same morning)

The two items left open above were both closed with one final test, run
through an isolated instance of this worktree (`background.py`, this
worktree's own `data/profile`, port 8765 freed by briefly stopping the real
`C:\Projects\Orion` instance with Richard's explicit go-ahead, restarted
afterward exactly as before - the real checkout was never otherwise
touched).

Richard's real, non-secret display and receiver settings (Android TV
display profile, Denon/Marantz receiver, automatic spatial control) were
copied into the isolated profile so the test would exercise real hardware,
not a placeholder config - `secure_settings.json` and any credentials were
never copied, matching the same discipline used for PotPlayer's testing.

1. **The actual "Launch MPC-BE" button, clicked for real in a browser**
   (`http://127.0.0.1:8765`) - not `MpcBeController.launch()` called
   directly, the real homepage button, the real POST route, the real CSRF
   token check. Response: "MPC-BE was launched with audio-track detection
   enabled." A real MPC-BE process launched in slave mode.
2. **A real `CinemaStateMonitor`-integrated session, watched through
   `orion.log`:** `Source: MPC-BE`, `Using reported FPS: 23.976`, then
   `Current: 3840x2160 @ 60 Hz` → `Target: 3840x2160 @ 23 Hz` →
   **"✓ Display switched successfully."** - a real Windows display mode
   change, not simulated.
3. Richard played the file and switched through all three of its audio
   tracks (TrueHD Atmos 7.1 → AC-3 5.1 → DTS-HD MA 7.1) with real physical
   confirmation each time: the screen changed at startup as expected; the
   TrueHD-to-AC-3 switch produced no flicker (expected - AC-3 isn't an
   immersive format, so Windows had no spatial-format change to make);
   switching on to the DTS:X/DTS-HD MA track correctly triggered the
   same-rate HDMI reconnect (a real screen flicker) and audio was
   confirmed audible afterward. `orion.log` recorded this as
   `✓ Continuing directly to the next title` followed by
   `✓ HDMI audio link refreshed for the next title`, matching what Richard
   physically saw and heard.
4. The isolated test instance was stopped with `app.lifecycle
   .signal_runtime_stop()` (the same graceful shutdown the tray uses), port
   8765 confirmed free, and Richard's real `C:\Projects\Orion` instance was
   left for him to restart normally - untouched throughout.

**Everything from "A second interface" onward in this document is now fully
live-verified**, end to end: the WM_COPYDATA getter itself, the shared
session architecture, the launch button (both called directly and clicked
for real in a browser), the real `MpcBePlaybackProvider` polling thread, and
the real display/audio consequences (Windows display mode switch, HDMI
audio reconnect, audible correct sound) driven by a real
`CinemaStateMonitor`-integrated session.

Item 5 (MPC-BE already running normally when `connect()` is attempted -
practical note already recorded above: MPC-BE does not enforce
single-instance, so a second process launches independently rather than
being refused) and item 6 (elevation/UIPI) remain the only genuinely open
items, and are edge cases rather than blockers to normal use.

## Fullscreen on launch - 28 September 2026

Stremio, Nuvio, and MPC-HC all launch StreamGaffer-controlled playback in
fullscreen already (MPC-HC via a plain `/fullscreen` CLI switch on its own
Popen call). MPC-BE was given the same `/fullscreen` switch on its
slave-mode launch line first, as the obvious equivalent - confirmed live,
twice, with a real file actually playing through the normal StreamGaffer
flow (not just a bare `connect()` with no file loaded), that it does
nothing in slave mode.

Read MPC-BE's own source directly
(`Aleksoid1978/MPC-BE`, `src/apps/mplayerc/mpcapi.h`) rather than guessing
further from the CLI-switch list, and found a second, genuinely real
host-to-MPC command that had gone unused so far:
`CMD_TOGGLEFULLSCREEN = 0xA0004000`, alongside the `CMD_GET*` family this
codebase already sends. Unlike those, it is fire-and-forget - MPC-BE sends
no `0x5xxxxxxx` reply to it, so `_request()`'s response-event-wait logic
doesn't fit it; a plain `_send()` helper was factored out of `_request()`
(same `SendMessageTimeoutW`/`WM_COPYDATA` construction, no
`threading.Event` wait) and `toggle_fullscreen()` built on top of it.

**Correction, 2026-10-01**: this previously said there was no `CMD_OPENFILE`
in this protocol at all - that was true when written (28 September), but
MPC-BE's own upstream source has since gained one (`CMD_OPENFILE =
0xA0000000`, confirmed directly in the current `mpcapi.h`). Not used
anywhere in this codebase - nothing here currently launches MPC-BE with a
file already queued over this channel, and adopting it is a separate,
unevaluated piece of future work, not something this correction implies is
now wired up. The practical point below stands regardless: this codebase's
own `MpcBeSlaveSession.connect()` never sends a file path, so there is
still no "file just loaded" event inside this code to hook a toggle to.
`toggle_fullscreen()` is instead called once, right after `connect()`'s
handshake succeeds, and the useless `/fullscreen` CLI switch was removed
from the slave-mode launch line since it was confirmed to do nothing there.

**Not yet live-verified** - this is protocol-logic-tested only (a fake
`user32.SendMessageTimeoutW` confirms the right command ID goes out over
WM_COPYDATA once connected, and that a send failure is reported honestly),
matching this file's established distinction between the parsing/protocol
layer (unit-testable) and the live Win32 message-loop mechanics (not,
without a real MPC-BE process). Needs the same live real-file test the
`/fullscreen` CLI switch was given before this is relied on.
