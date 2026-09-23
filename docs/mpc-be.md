# MPC-BE playback

## Status

A first version of MPC-BE support is implemented, passing the full Windows
safe regression suite locally (`test_mpc_be_controller.py`,
`test_mpc_be_playback.py`, and the updated setup/wizard/profile tests), and
has now passed a real controlled live test on Richard's own PC on
23 September 2026: MPC-BE 1.9.1.0 was actually installed, real playback was
detected, the display switched to the file's native refresh rate and
restored correctly on Stop, and the documented audio-track limitation was
confirmed live rather than only assumed from source. See "Live
verification" below for the full detail. This is still awaiting Codex's
and another Claude session's review before merge - PR open, not merged.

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
