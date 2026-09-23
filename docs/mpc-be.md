# MPC-BE playback

## Status

A first version of MPC-BE support is implemented and passing the full
Windows safe regression suite locally (`test_mpc_be_controller.py`,
`test_mpc_be_playback.py`, and the updated setup/wizard/profile tests). It
has **not** been live-tested yet - MPC-BE is not installed anywhere. This
document records the source-level research the build was based on and will
be updated with real results once Richard runs the controlled cinema-PC
test described below.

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
in the web server code at all, the same as MPC-HC, and it is always
localhost-only by design; StreamGaffer connects only through
`http://127.0.0.1:<port>/variables.html` on this PC.

In MPC-BE:

1. Open **View → Options → Webinterface**.
2. Turn on **Listen on Port**.
3. If MPC-HC also runs on this PC, give MPC-BE a **different port** -
   both default to 13579, the same clash Jellyfin/Emby sharing port 8096
   already warns about.
4. Enter the same port in StreamGaffer Setup.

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

1. Confirm MPC-BE is detected through its localhost-only `variables.html`
   page, with MPC-HC (if also installed) on a different port.
2. Play a known local title and confirm StreamGaffer records the selected
   file. There is no selected-audio-track fact to confirm - only that the
   file's own default track is analysed correctly.
3. With MPC-BE/madVR display switching off, confirm StreamGaffer requests
   the expected mode and restores the original desktop mode after Stop.
4. Exercise the saved direct-audio choice that matches the actual LAV Audio
   configuration, the same way MPC-HC's live test did. Confirm audible
   sound and record exactly what the receiver displays without treating
   that label as source proof.
5. Confirm switching MPC-BE's audio track mid-file is invisible to
   StreamGaffer (the expected, documented limitation) rather than causing
   an error.
6. Confirm the normal Windows sound and desktop mode are usable after the
   test, and review Playback History for display, audio and receiver
   recovery.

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
- Live result: **not started.** MPC-BE is not installed on the cinema PC or
  anywhere else yet.
- Remaining risks: no live confirmation yet that MPC-BE's idle state (no
  file ever loaded) matches the assumed shape - the controller treats any
  state outside Paused/Running, or an empty file path, as no playback,
  which should cover an idle instance safely either way, but this is
  unverified against a real running copy; the exact HTML whitespace/casing
  of a real `variables.html` response has not been checked against the
  parser; running MPC-BE and MPC-HC on the same PC needs distinct ports
  (both default to 13579) - not yet tested together live.
- Next action: get Richard's explicit go-ahead to merge after CI passes;
  this PR does not merge on CI passing alone. Arrange the controlled live
  test described above once he can supervise it.
