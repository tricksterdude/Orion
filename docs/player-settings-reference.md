# Player & server settings reference

One place to check what needs to be turned on or off for each player/server
StreamGaffer supports - both in StreamGaffer's own Setup page and in that
app's own settings, which StreamGaffer can't read or change for you. Each
section links to that player's own full doc for the deeper technical detail;
this page is the quick "what do I actually need to set" checklist.

Unless noted, a setting below is **off by default** and should stay off
unless the note says otherwise.

## How to read the confidence notes

Some settings here are confirmed by a real, supervised test on real
hardware. Others are StreamGaffer's best-sourced guess (read from the
player's own code/docs, not assumed) that hasn't been tested live yet.
Where it matters, this page says which - a setting marked "not yet
confirmed live" is still the right thing to try, just not yet proven on a
real system the way a "confirmed live" one is.

---

## MPC-HC

**StreamGaffer Setup:**
- Web-interface port (`mpc_hc_port`, default 13579) - must differ from
  MPC-BE's port if both run on this PC.
- "MPC-HC or madVR changes the display refresh rate" - leave **off**
  unless MPC-HC/madVR already does this itself.
- "MPC-HC sends compressed audio directly to the receiver" - leave **off**
  unless LAV Audio is already configured for HDMI bitstreaming.

**MPC-HC's own settings:**
- Options → Player → Web Interface: enable the web interface, same port as
  Setup, and turn on the option that restricts it to **localhost only**
  (there is no password on this interface at all).
- Options → Playback → Output → **Audio Renderer: set to "MPC Audio
  Renderer"** - not "System Default", not a named DirectSound device, and
  not WASAPI Exclusive. **Confirmed live 2026-10-01** on Richard's own
  Denon setup: the other choices could cause a several-second audio delay
  on playback start/resume, or occasionally drop audio outright; MPC Audio
  Renderer was reliable across repeated tests. Confirmed on one receiver/PC
  only - not proven universal.

**Known gotchas:**
- Full implementation live-tested 23 Sept 2026: detection, track reporting,
  display switch/restore, and same-rate HDMI reconnect on a track change
  all confirmed.
- MPC-HC/madVR-owned refresh switching and direct LAV bitstream passthrough
  are **not yet confirmed live**.

See [mpc-hc.md](mpc-hc.md).

---

## MPC-BE

**StreamGaffer Setup:**
- Web-interface port (`mpc_be_port`, default 13579) - must differ from
  MPC-HC's port if both run on this PC.
- "MPC-BE or madVR changes the display refresh rate" - leave **off**
  unless MPC-BE/madVR already does this.
- "MPC-BE sends compressed audio directly to the receiver" - leave **off**
  unless MPC-BE's own audio filter is already configured for bitstreaming.

**MPC-BE's own settings:**
- View → Options → Webinterface: turn on **"Listen on Port"** (match
  Setup's port).
- **Also turn on "Allow access from localhost only"** on that same page -
  a *separate* checkbox, not implied by the first one. **Correction
  2026-10-01**: unlike MPC-HC, MPC-BE's web interface is reachable from
  your network by default, with no password, until this is checked - this
  now matters more since StreamGaffer's Pause/Close actions use this same
  interface, not just a read-only status page.
- Options → Player: **"Remember file position"** - turn this **on** if you
  want a stopped/closed title to resume where you left off. **Confirmed
  live 2026-10-01**: with this off (MPC-BE's own default), nothing
  resumes no matter how gracefully StreamGaffer closes the player; once
  turned on, resume worked reliably across repeated tests.
- Options → Playback → Internal Filters → Audio Decoders → Pass-through
  (S/PDIF, HDMI): **recommend leaving these off** (AC-3, E-AC-3, TrueHD,
  DTS-HD). **Found live 2026-09-26**, with StreamGaffer completely out of
  the loop: if these are on, switching audio tracks by mouse alone can
  permanently hang MPC-BE. This is MPC-BE's own internal decoder
  conflicting with itself, not a StreamGaffer bug.

**Known gotchas:**
- `variables.html` (MPC-BE's status page) reports **no audio-track
  information at all** - worse than VLC, which at least lists every track.
  This only improves for an MPC-BE instance StreamGaffer itself launches
  in slave mode (the "Launch MPC-BE" button) - never for one Stremio hands
  a file to normally, which stays genuinely track-blind.
- Pause (`toggle_pause()`) and Close (`close()`, used for both the
  standalone Stop button and as Stremio's configured external player) are
  **not yet confirmed live** - built from MPC-BE's own real source, same
  command numbering MPC-HC uses, but not yet tested on a real running
  MPC-BE the way MPC-HC's are.

See [mpc-be.md](mpc-be.md).

---

## PotPlayer

**StreamGaffer Setup:**
- No host/port - detection is via a Windows message protocol, gated to
  exactly PotPlayer x64 `26.08.19.0` (runtime `1.7.23122.0`).
- "PotPlayer changes the display refresh rate" - leave **off** unless
  PotPlayer already switches it.
- "PotPlayer sends compressed audio directly to the receiver" - leave
  **off** unless already configured for HDMI bitstreaming.

**PotPlayer's own requirements:**
- Must be exactly PotPlayer x64 `26.08.19.0` - other versions or
  architectures (x86, ARM64) are not supported by design.
- Keep exactly **one** non-elevated PotPlayer x64 window open, in the same
  signed-in Windows session as StreamGaffer. Multiple instances, an
  elevation mismatch, or an ambiguous window all fail closed.

**Known gotchas:**
- No reliable way to know which audio track is currently selected -
  StreamGaffer always analyses the file's own default track; a mid-file
  switch is invisible.
- This is an unofficial, reverse-engineered protocol, not published or
  guaranteed by PotPlayer's developer - a PotPlayer update can silently
  break detection.
- Core detection live-tested twice (23 and 24 Sept 2026) including a real
  display switch, DTS:X selection, and audible sound - check
  [potplayer.md](potplayer.md) for current status before assuming
  everything in it is still fully proven, since it was mid-testing when
  last written.

See [potplayer.md](potplayer.md).

---

## VLC

**StreamGaffer Setup:**
- Host/port (e.g. `192.168.1.70:8080`); password is saved separately on
  the Settings page - required, there's no "no password" mode.
- No display/audio-ownership toggles exist for VLC - **StreamGaffer always
  owns the display switch** for VLC, since VLC has no refresh-switching
  setting of its own to defer to.

**VLC's own settings:**
- Tools → Preferences → Show settings: All → Interface → Main interfaces:
  tick **Web**.
- Interface → Main interfaces → Lua → Lua HTTP: set a password (leave
  username blank).
- Restart VLC so the web interface actually starts.

**Known gotchas:**
- VLC's status page has **no field for which audio track is currently
  selected** - a manual mid-file track switch (e.g. Dolby→DTS) is
  invisible to StreamGaffer, and sound can stay silent until a real
  display/refresh change happens.
- Confirmed live 23 Sept 2026: detection, native-refresh display switch,
  and Denon power-on/input/audio all passed. The track-switch limitation
  was confirmed live the same day, not solved.

See [vlc.md](vlc.md).

---

## mpv

**StreamGaffer Setup:**
- IPC pipe name (`mpv_ipc`, default `\\.\pipe\mpv`).
- A separate one-time Windows permission approval for Stremio-launched mpv
  detection - verify the exact program name shown
  (`StreamGaffer Playback Detection Helper`) before approving.
- No display-ownership toggle - mpv is not treated as able to own Windows
  refresh switching. StreamGaffer does not enable mpv's own bitstream
  passthrough - that's an mpv-side setting, done in mpv itself.

**mpv's own settings:**
- Must be started with `--input-ipc-server=\\.\pipe\mpv` (or
  `input-ipc-server=\\.\pipe\mpv` in `mpv.conf`).

**Known gotchas:**
- Live-tested 23 Sept 2026: selected track visible, mid-file track switch
  correctly detected (unlike VLC/MPC-BE/PotPlayer), frame rate preserved
  on a track-only change.
- The receiver commonly shows "Dolby Surround" for both plain Dolby
  Digital and Dolby Atmos when mpv decodes normally (ordinary PCM out) -
  that label reflects normal receiver processing, not that Atmos arrived
  unchanged.

See [mpv.md](mpv.md).

---

## Jellyfin

**StreamGaffer Setup:**
- Server host (e.g. `192.168.1.50:8096`); API key saved on the Settings
  page.
- Device name - only needed to also catch a browser session on this same
  PC; leave blank otherwise so a remote phone/tablet session is never
  mistaken for this PC's own.
- "Jellyfin sends compressed audio directly to the receiver" - leave
  **off** unless your Jellyfin client (e.g. Jellyfin Media Player) is
  actually configured for HDMI passthrough/bitstreaming. StreamGaffer
  cannot read this setting from Jellyfin itself.
- No display-ownership toggle exists for Jellyfin in Setup.

**Known gotchas:**
- Pause/Stop are StreamGaffer's real session API commands, not a hard
  kill - the app itself stays open either way.
- Closing the Jellyfin Media Player app entirely (separate from stopping
  the stream) is new and **not yet confirmed live** - sends `WM_CLOSE` to
  its window.

---

## Emby

**StreamGaffer Setup:**
- "Display refresh control" - choose **StreamGaffer** (default) or
  **Emby**. If StreamGaffer, turn Emby's own automatic refresh switching
  **off** in Emby's app (Settings → Display Control). If Emby, turn it
  **on** there instead. Leaving both on causes competing changes; leaving
  both off means no refresh switch happens at all - the published Emby
  API doesn't let StreamGaffer see Emby's own app-level setting, so this
  has to be told explicitly.
- Server host (e.g. `192.168.1.50:8097` - note the different default port
  from Jellyfin's 8096, to avoid a clash if both run on this PC).
- Device name - also needed if Emby runs in Docker on this PC (Docker
  networking can make a local player not look local).
- No audio-passthrough Setup toggle exists for Emby - that's entirely a
  native Emby-app setting (see below).

**Emby for Windows' own settings (confirmed live 21 Sept 2026):**
- Video Player settings: turn on **exclusive audio** and **passthrough**
  for every format your receiver supports. Required - with Emby's default
  (decode-to-PCM) audio, the receiver only ever shows whatever Windows is
  set to, never the film's real format, and switching tracks mid-movie
  can lose sound entirely.
- If passthrough is on, set StreamGaffer's spatial-audio mode to
  **Guided**, since the receiver is decoding the film itself and
  StreamGaffer can't see Emby's own passthrough state.

**Known gotchas:**
- Pause (`toggle_pause()`) is new and **not yet confirmed live** -
  modelled on Emby's own documented command family (the same one its
  existing Stop uses), corroborated independently by two separate reviews
  of Emby's real API docs, but genuinely untested against a real server.
- Closing Emby Theater entirely (separate from stopping the stream) is
  also new and **not yet confirmed live**.
- Emby's API has no field for Atmos/DTS:X at all (unlike Jellyfin) -
  StreamGaffer reads the track's own text label as whole words and
  requires a codec capable of that format before reporting it.
- Emby Theater is installed as a Microsoft Store app on Richard's PC - its
  real running-process name differs from the name used to launch it
  (`Emby.Client.WinUI.exe` vs `EmbyClientWinUI.exe`), found live 1 Oct
  2026.

See [emby.md](emby.md).

---

## Plex

**StreamGaffer Setup:**
- Server host (e.g. `192.168.1.50:32400`); auth token saved on the
  Settings page.
- Device name - same "leave blank unless matching a local browser
  session" rule as Jellyfin/Emby.

Plex support is less documented/verified than Jellyfin/Emby/MPC-HC in the
current docs - treat any Plex-specific native-setting claim as unconfirmed
until a dedicated doc exists.

---

## Kodi

**StreamGaffer Setup:**
- Server host (e.g. `192.168.1.60:8080`).
- Username - only needed together with a password (saved on the Settings
  page) if Kodi's own "Require authentication" is on.
- No display-ownership checkbox in Setup for Kodi - instead, control it
  directly in Kodi (see below); StreamGaffer reads Kodi's own passthrough
  state directly, unlike VLC/mpv.

**Kodi's own settings:**
- Settings → Services → Control: **"Allow remote control via HTTP"** must
  be on.
- Player → Videos → **"Adjust display refresh rate"**: leave **off** so
  StreamGaffer switches refresh rate automatically. Turn it **on** only if
  you want Kodi itself to own refresh switching.

See [audio.md](audio.md) for Kodi's passthrough-detection detail.

---

## Nuvio

**StreamGaffer Setup:**
- Enable "Nuvio" in the providers checklist to turn on playback
  monitoring. No host/port - uses process detection plus a local
  AIOStreams-bridge manifest set up from the **Operations** page, not
  Setup.
- "Try flicker-free Nuvio episode changes" (`nuvio_audio_keepalive_enabled`)
  - keeps a silent sound connection open while Nuvio plays, to avoid an
  unnecessary screen flicker on a same-rate episode handover. Requires a
  StreamGaffer restart after changing. Doesn't prove the receiver actually
  heard the intended format - it's a display-flicker fix, not an audio
  guarantee.

**Known gotchas:**
- Only enabled for explicitly-tested Nuvio Desktop versions (currently
  1.1.22-1.1.25) - fails closed after an unrecognised update until
  re-verified.
- Native Dolby/DTS bitstream passthrough inside Nuvio Desktop is tracked
  separately and never assumed - StreamGaffer must not claim an
  Atmos/DTS:X source reached the receiver when Nuvio actually decoded it
  to PCM.

See [nuvio.md](nuvio.md).

---

## Stremio - choosing its external player

**StreamGaffer Setup:**
- "Stremio's external player" - choose **mpv** (default), **MPC-HC**, or
  **MPC-BE**. This is *not* an mpv-specific setting - it tells
  StreamGaffer which player Windows will actually hand a Stremio-launched
  video off to (via Windows' own `.m3u` file association), since
  StreamGaffer can't read that choice from Windows directly. Whichever
  player is chosen here still needs its own card configured too (port,
  pipe name, etc).
- The "Choose Stremio's player in Windows" button opens Windows' real
  "Open with" dialog for a `.m3u` file - most players, MPC-HC and MPC-BE
  included, never show up in Windows' own Default Apps list for this file
  type even though they can play it. Use "More apps" → "Look for another
  app on this PC" to browse to it directly, tick "Always use this app",
  then set the matching player above and save.

**Known gotchas:**
- Any player Stremio hands off to needs its own fullscreen setting
  configured inside that player - StreamGaffer can't inject launch flags
  into Windows' file-association handoff.
- Pause/Stop/Close work fully for mpv and MPC-HC (both confirmed live).
  MPC-BE support is built but not yet confirmed live. Track switching
  (audio/subtitle) only works for MPC-BE when StreamGaffer itself launches
  it directly (the "Launch MPC-BE" button) - never through Stremio's
  handoff, since that never puts MPC-BE in the "slave mode" the
  track-reading channel requires.
- "Close Stremio" (the full close, distinct from the Stop button that just
  ends the current title) hard-kills the Stremio process itself - a
  separate, known gap where this can lose Stremio's own "continue
  watching" progress. Confirmed to affect MPC-HC too, not MPC-BE-specific.
  Tracked as its own follow-up, not yet fixed.

---

## Settings that apply across every player

### Windows spatial audio: Guided vs Automatic

- **Guided** (the simpler option): StreamGaffer never changes the Windows
  spatial-sound setting itself. It recommends the right one on the
  homepage and via a one-time tray notification instead, hedged since the
  format can come from a filename guess. Stays silent when the current
  player already owns passthrough to the receiver (Kodi passthrough,
  Jellyfin's own desktop player) - except for VLC, which has no ownership
  signal StreamGaffer can read, so its guidance is never suppressed.
- **Automatic**: StreamGaffer actually switches Windows' spatial-sound
  setting for you. Requires two separately-installed NirSoft tools
  (**SoundVolumeView** and **SoundVolumeCommandLine**) - not bundled with
  StreamGaffer, must be downloaded separately. Setup and the first-run
  wizard both refuse to save/finish with Automatic selected while either
  tool is missing. Also needs Dolby Access and/or DTS Sound Unbound
  (free Microsoft Store apps) actually installed - StreamGaffer only
  detects whether they're present, it can't install or configure them.
  Confirmed live: a DTS/DTS-HD MA title correctly selects Windows' DTS:X
  setting, audible and receiver-confirmed, in both Stremio and Nuvio.

See [audio.md](audio.md).

### Display refresh-rate ownership (the general pattern)

Most players follow the same shape: a checkbox, **off by default**, that
means "StreamGaffer owns the display switch." Turn it **on** only if
that specific player (or madVR, for the MPC family) is already configured
to switch refresh rate itself - otherwise you can get two competing
display changes, or none at all. MPC-HC, MPC-BE and PotPlayer all use this
exact pattern; Emby uses a select instead (StreamGaffer/Emby) because of
its two-app (desktop vs web) distinction; Kodi and VLC have no Setup
checkbox at all - Kodi is read directly from its own app setting, and VLC
always has StreamGaffer own the switch since VLC exposes no ownership
signal of its own.

See [display.md](display.md).

### Receiver (Denon/Marantz) coordination

- "Receiver control": **Observe** (default, read-only) or **Automatic**.
- Three separate action checkboxes, all **off by default**: power control,
  input control, unmute control.
- The receiver's own **Network Control must be set to "Always On"** for
  power-on/recovery to work at all - a native receiver setting, not
  something StreamGaffer can change remotely.
- Volume and listening mode are **never** controlled, under any setting.
- Power-on is deliberately **not** reversed to standby after playback
  ends, so the receiver's ready for the next title immediately.

See [cinema-coordinator.md](cinema-coordinator.md).

### "Enable automatic monitoring fallback" - read this before turning it on

**Found live 2026-10-01**: this toggle is easy to misread as "normal
monitoring, plus a safety net." It's the opposite of the default
behaviour, not an addition to it.

- **Off (the normal choice, and the default):** every enabled
  player/server is monitored at once. Detection, display switching and
  everything else works for whichever one you actually use at the time.
- **On:** StreamGaffer watches **only** the "Preferred" connection you
  picked, switching to "Backup" only if Preferred stops responding
  entirely. Any other connection - even one that's actively playing
  something right now - is **not monitored at all** while Preferred stays
  healthy, with no separate warning that this is happening.

This is exactly what caused a real incident tonight: "Preferred" was left
set to MPC-BE after a test, the toggle stayed on, and Jellyfin/Emby
playback went completely undetected (no display switch, nothing) even
though it was genuinely playing - because MPC-BE stayed "healthy" and
therefore stayed the only thing being watched. If display switching or
detection ever silently "stops working" for a player that used to work,
**check this toggle first** before assuming something is broken.

Failover technical detail, once it's actually on: the preferred provider
must fail three consecutive health checks before StreamGaffer switches
away from it, and must pass two consecutive checks before switching back.
It never changes providers during an active playback session - a pending
change waits until playback ends. This part of the mechanism itself has
not been explicitly confirmed by a live test in the docs, unlike most of
the player integrations above.

See [playback.md](playback.md).
