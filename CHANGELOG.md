# Changelog

- Delay AIOStreams FFprobe inspection until Stremio reports active playback, avoiding startup contention with updated AIOStreams streams.

All notable changes to Orion will be documented in this file.

The format is based on **Keep a Changelog** and follows **Semantic Versioning** where practical.

---

## [Unreleased]
## [Unreleased]

### Changed

- Nuvio playback detection no longer switches off for a new Nuvio version.
  StreamGaffer now tries every installed Nuvio version, and remembers
  automatically - on your own PC - which versions have been seen to report
  playback. The fixed list of "verified" versions that lived in the code is
  gone. While the installed version has not been seen to work yet, the Nuvio
  guide page, Cinema Diagnostics and Cinema Checkup show a plain-language
  note instead of silently dropping detection: play something in Nuvio once
  and StreamGaffer confirms the version by itself; if cinema switching still
  does not start, update StreamGaffer.

### Added

### Added

- The Live cinema signal panel: the format buttons (Dolby Atmos, DTS:X, Off) now
  show for the whole film while StreamGaffer switches spatial sound itself, in
  the player-launch button style, not only on a mismatch (a player such as the
  Plex desktop app never triggers one). Choosing a format shows 'Format
  chosen', and the full 'Audio mismatch?' text returns only if the receiver
  stops agreeing with the choice. 'Open sound settings' now shows only when
  spatial sound is set to guided.
- The panel treats a receiver listening mode in the right family (a Dolby mode
  for a Dolby source, a DTS mode for DTS) as a match, in green, and names the
  Windows spatial setting ('Dolby Atmos for home theater') instead of 'Dolby
  Access'.
- 'Audio mismatch?' buttons on the home page's Live cinema signal: when a player
  cannot tell StreamGaffer which audio track is playing (MPC-BE started by
  Stremio, VLC, PotPlayer, the Plex desktop app), choose Dolby Atmos, DTS:X or
  Off and StreamGaffer sets Windows' Spatial sound to match. It saves the
  setting first, so the normal end-of-film restore puts Windows back. Only in
  Automatic mode, and only while a film is playing. The amber line no longer
  tells the user to 'select Dolby Access', which is an app, not a setting.
- The phone can stop Plex's playback (the keyboard Stop media key; Plex stays
  open, Exit still closes it).
- The phone can pause and resume VLC and Plex, and stop VLC (the film ends,
  VLC stays open). VLC uses its own web-interface commands; Plex has no
  remote-control interface, so Pause presses the keyboard Play/Pause media key.
- Setup guide pages say whether the player was really found on this PC (green
  tick or an amber "was not found"), instead of always claiming it was.
- The elevated mpv detection helper is now built into the installer (its own
  `mpv_elevation_helper` folder) and the installer build fails if it is
  missing. Before this, "Turn on Stremio/mpv detection" failed on every
  installed copy (found on the test PC with 0.7.3). The protected copy under
  Program Files is now the helper's whole folder, not one exe.
- The compiled programs carry a product name, description and version, so the
  taskbar shows "StreamGaffer" rather than `desktop_window.exe`.
- VLC can be Stremio's external player: a choice in Setup and on Stremio's
  guide, with its checks, Stop/Close Stremio support, and `VLC.m3u` counted as
  VLC being the Windows hand-off.
- Kodi has an Exit on the phone remote (`close_id` "kodi", Kodi's own
  Application.Quit). Plex and VLC desktop apps have Launch (dashboard, tray,
  phone) and Exit, like Jellyfin Media Player and Emby Theater.
- The Jellyfin Media Player and Emby Theater desktop apps get the green "found
  on this PC" notice and the setup link.
- Setup pages: "Tick it for me" saves what was typed on the page, the Plex
  token and Jellyfin/Emby API key boxes say where to get the key, and Setup
  advises leaving Windows' spatial sound format on Off (left on DTS:X, plain
  tracks go out as DTS:X). VLC's pass-through path and the Jellyfin phone arrow
  pad tip are corrected/added.
- Restarts no longer hang: after "stopped" a watchdog ends the process within
  8 seconds and the single-instance lock is released only when it really exits
  (an old copy used to stay alive holding ports 8765/8766).
- The tray no longer contains any third-party tray library. The tray that
  ships in the installer was already StreamGaffer's own PowerShell tray
  (`scripts/orion-tray.ps1`); the Python tray built on pystray (LGPL) was only a
  leftover fallback, now removed from the program, its requirements and the
  build lock. The one thing only the fallback did, showing the guided
  spatial-audio advice as a notification once per playback session, is now done
  by the PowerShell tray.
- Stremio's dashboard card gained a real Pause/Stop/Close three-button
  shape instead of a single "Stop" that actually hard-closed Stremio:
  Pause toggles whichever external player Stremio is configured for
  (mpv/MPC-HC/MPC-BE), Stop ends just the current title (closing that
  player's own window, then re-foregrounding Stremio) while preserving
  the file's resume position, and a separate Close action closes
  Stremio entirely - now correctly closing whichever external player
  is actually configured too, fixing a real bug where it previously
  always tried mpv regardless of Setup's choice. MPC-HC's and MPC-BE's
  own standalone tiles gained the same Pause/Close actions. A new
  Setup choice ("Stremio's external player": mpv/MPC-HC/MPC-BE) tells
  StreamGaffer which player Windows will actually hand a Stremio file
  to, since that's a Windows file-association setting StreamGaffer
  can't read directly - a real Setup-save bug that silently dropped
  this choice on every save was found and fixed the same session. All
  of Pause/Stop/Close are live-confirmed for mpv and MPC-HC; MPC-BE's
  equivalents are built the same way but not yet live-confirmed.
- Jellyfin and Emby gained the matching Pause/Stop/Close shape: Emby's
  Pause is new (previously only Jellyfin had one), and both apps can
  now be closed entirely (not just have their stream stopped) via a
  new `close_id`/`/close` API action - neither Jellyfin Media Player
  nor Emby Theater had any way to be closed remotely before this.
- A new `stop_kind` field on the mobile players API tells clients
  whether a player's Stop action closes the whole app or just ends the
  stream, replacing each client app's own guess.
- MPC-HC's Pause now uses its real confirmed command
  (`ID_PLAY_PLAYPAUSE`, found by reading MPC-HC's actual source after
  an initial guess turned out to be a different, momentary command),
  and its Stop/Close now sends the same graceful `WM_CLOSE` message its
  own titlebar X button does, instead of a hard kill or its native Stop
  command - both were found live to reset a file's saved resume
  position to zero rather than preserving it.
- Fixed a real audio delay on playback start/resume with Stremio/MPC-HC:
  the background "keep the HDMI link awake" sound was genuine digital
  silence, which some receivers and Windows' own audio stack can treat
  as "no signal" and let the link drop anyway. Now plays a technically
  non-zero, still-inaudible stream instead, the same technique
  dedicated tools for this exact problem use. Documented alongside it:
  MPC-HC's own Audio Renderer setting matters a lot here too - "MPC
  Audio Renderer" proved reliable against a real receiver where "System
  Default" and a DirectSound-named device both showed the delay.
- Fixed a false "audio didn't switch as expected" phone alert: after a
  title changed from an immersive (DTS/Atmos) track to a plain one, the
  cinema-state monitor kept expecting the old spatial-audio target
  forever instead of recognising that Windows audio had been correctly
  restored to its plain format.
- A real settings gap found and documented: the "Enable automatic
  monitoring fallback" toggle in Setup, when on, silently stops
  monitoring every player except whichever one is "Preferred" - this
  caused a real, confusing night where Jellyfin/Emby playback and
  display switching appeared to just stop working. The toggle's own
  hint text now explains this directly, and a new
  `docs/player-settings-reference.md` lists every player's required
  StreamGaffer and native settings in one place.
- Experimental, opt-in PotPlayer x64 playback monitoring for Windows through
  its unofficial local getter-message protocol. The provider is observation-
  only, exact-version gated to the controlled-tested 26.08.19 build, refuses
  multiple instances, elevation/access mismatches, timeouts, malformed
  callbacks, state races and invalid paths, and leaves display-refresh and
  HDMI-bitstream ownership off by default. Running, Paused, natural completion,
  explicit Stop, Unicode paths and ambiguous-instance behavior were exercised
  on the cinema PC. PotPlayer exposes no selected-audio getter, so the setup UI
  and documentation explicitly retain the default-audio-track limitation.
  No installer, service or scheduled-task behavior changes; see
  `docs/potplayer.md`.

- Read-only Android TV / Google TV monitoring, the same read-only shape as
  the existing LG webOS integration: power state, model and foreground app,
  via Google's real Android TV Remote protocol v2 (the `androidtvremote2`
  library, the same one Home Assistant's official integration depends on).
  Pairing needs a typed 6-digit code (unlike LG's one-tap on-screen
  approval), so Setup gained a real two-step pairing flow instead of a
  one-off external command. Active power control was tried and live-tested
  first, then deliberately dropped after a real `SLEEP` command didn't
  visibly turn the TV off - this is read-only only, matching LG.
  Live-tested three times against a real TCL Android TV set (23 September
  2026): pairing through Setup, status reads, and actual film playback with
  display switching and episode handovers all confirmed working. Two real
  bugs were found and fixed during that testing - a repeated
  TLS-reconnect-during-playback bug that was measurably disrupting
  audio/video sync, and a receiver settle-window timing-order bug - both
  covered by new/extended tests. A residual sync drift noticed right after
  those fixes turned out, on investigation, to be an unrelated saved
  display-profile mismatch on the real install, not a bug in this branch;
  a clean re-test with the correct profile confirmed everything working. No
  open issues remain; see `docs/android-tv-remote.md` for the full trail,
  including a separate, unrelated Denon Pure Mode finding and a
  flagged-but-not-built phone-friendly pairing UX improvement.
- A new, off-by-default **Network access** switch in Setup lets
  StreamGaffer's Setup and dashboard be reached from another device
  on the same network (a phone or tablet), instead of only this PC.
  Useful for pairing a television that shows an on-screen code - the
  code and the entry field no longer have to be on the same screen -
  or for doing the whole setup from a tablet. Off by default:
  StreamGaffer still only listens on `127.0.0.1` unless this is turned
  on, and any failure reading the saved choice also falls back to
  localhost-only, never the other way. Setup explains the real
  tradeoff plainly: anyone on that network who can reach this PC can
  then open Setup and Settings, including saved connection passwords
  and receiver details - only meant for a trusted network such as a
  private home WiFi. Takes effect after StreamGaffer restarts.
- A first version of MPC-BE playback detection, built from a source-level
  read of MPC-BE's own C++ web-interface code (`Aleksoid1978/MPC-BE`), not
  assumed from MPC-HC. MPC-BE has no JSON status endpoint - StreamGaffer
  parses its `variables.html` page instead, narrowly matching only its
  known fields. Setup gained an MPC-BE port field and the same two
  off-by-default display/audio ownership choices MPC-HC has.
  **Known limitation:** MPC-BE's web interface reports no audio-track
  information whatsoever - worse than VLC (which at least lists every
  track) and MPC-HC (which reports the selected one) - so StreamGaffer
  always analyses the file's default audio track, and a mid-file track
  switch is invisible to it, the same documented gap as VLC's; see
  `docs/mpc-be.md`. Implemented, passing the full automated suite, and
  live-tested on 23 September 2026 against a real MPC-BE 1.9.1.0 install:
  detection, FFprobe analysis, the display switch (120Hz→23Hz) and restore
  on Stop, and the documented audio-track limitation were all confirmed for
  real. The direct-audio-passthrough choice and AVR coordination were not
  yet exercised. PR open, awaiting Codex's and another Claude session's
  review before merge.
- mpv can be monitored through its JSON IPC pipe. Turn it on in Setup
  and start mpv with `--input-ipc-server=\\.\pipe\mpv`. StreamGaffer
  reads the playing file, including the audio track mpv has selected, and
  does not change mpv's picture settings.
- A first version of VLC playback detection, mirroring the Kodi pattern:
  VLC's official web interface (`--extraintf http`) reports state and
  per-stream Type/Codec/Resolution, and StreamGaffer fills in HDR, frame
  rate and Atmos/DTS:X presence by running FFprobe on VLC's own reported
  local file, falling back to VLC's reported stream properties for a
  non-file source. Setup and Settings gained a VLC address field and an
  encrypted web-interface password, matching Kodi's layout. Live-tested on
  23 September 2026: detection, display switch and receiver switch passed
  on a real title. A real bug found live was fixed before that pass - VLC
  names the currently playing playlist item `currentplid`, not `id`.
  **Known limitation, confirmed live and documented rather than worked
  around:** unlike Kodi and MPC-HC, VLC's API never says which audio track
  is currently selected, so the file's default track is always analysed
  and a mid-file track switch (e.g. Dolby to DTS) does not update the
  report or trigger the automatic HDMI audio reconnect; see `docs/vlc.md`
  and `docs/audio.md`.

- The first-run wizard now actively asks about Dolby Atmos/DTS:X switching
  (step 4), steering toward **Automatic** as the recommended choice, with
  **Guided** as the fallback for anyone who would rather not install the two
  free NirSoft tools. Shows a live found/not-found check for both tools with
  a "Check again" button and the real per-user folder paths, and will not
  finish the wizard with Automatic selected while a tool is missing. A
  profile that has already been completed keeps its own explicit choice on
  a wizard re-run, instead of defaulting back to Automatic every time.
- Setup can no longer silently save Automatic spatial-audio switching
  without both tools installed - the same rule now applies whether it is
  saved from Setup or from the wizard.
- Diagnostics shows an **Automatic spatial-audio switching** row only when
  Automatic mode is actually turned on, confirming its tools are installed
  or naming them if missing. Guided mode adds no row.
- Setup shows the real, resolved per-user folders for the two optional
  NirSoft tools instead of a `C:\Users\your_username\...` placeholder, and
  a genuine "Open tools folder" button that opens Explorer there directly
  (creating the folder first if this is a fresh install).
- MPC-HC 2.8.2 playback support through its built-in localhost JSON status
  feed. StreamGaffer reads the real selected file and audio track, analyses
  local media with FFprobe, and keeps MPC-HC/madVR display ownership separate
  from direct HDMI audio ownership. Both ownership choices are off by default.
  Controlled cinema-PC playback, audio-track changes, display/audio recovery
  and receiver observation passed on 23 September 2026. A live-discovered
  same-rate HDMI reconnect now restores sound after Windows changes spatial
  format while MPC-HC remains on the same title.
- An optional, off-by-default Nuvio audio handover helper can keep the HDMI
  sound path active across a same-rate next-episode transition without the
  usual display reconnect. It falls back to the previous reconnect when the
  helper is unavailable or the audio format changes. A live Nuvio episode
  handover had uninterrupted picture and sound; final stop restored the
  desktop and ordinary audio.
- Guided spatial-audio mode is now proactive instead of silent. As soon as
  StreamGaffer can name a title's immersive format, it recommends the
  matching Windows Sound setting up front: a homepage line (with the
  existing "Open sound settings" button) and, with the tray icon running,
  a one-time Windows notification for that session. Hedged ("appears to
  be"), the same way the existing reactive mismatch message already is,
  since the format name can come from a filename guess rather than
  confirmed stream data. Stays silent when the current player already
  sends the format straight to the receiver itself (Kodi passthrough,
  Jellyfin's own desktop player), reusing the same check Automatic mode
  already uses before switching anything. Works without a receiver
  monitor configured, unlike the existing reactive card. Setup's own
  description of Guided mode is corrected to match.

### Removed

- The legacy `POST /playback` API endpoint. Nothing in StreamGaffer called
  it (every player/server is detected by its own provider), yet it accepted
  unauthenticated JSON from any web page the user had open - or from the
  network with Network access on - and a malformed field such as a text
  `fps` could raise inside the playback-monitoring loop and stop monitoring
  until a restart. Removed with its `PlaybackController` rather than
  hardened. Found in an internal security review.
- Cinema Scenes. It only ever wrapped the homepage's existing one-click
  player launch behind a saved name/room/content label, was off by default,
  and had no way to turn it on from the UI once it shipped (the section that
  showed it only rendered once it was already enabled). Removed rather than
  fixed: `app/cinema/scenes.py`, its routes, the standalone Cinema Scenes
  page, and its homepage section are gone; direct player launch from the
  homepage and Windows tray is unchanged.
- The Setup page's own "Docker services" panel (list, checkboxes and Delete
  button). It duplicated the Operations page's own discovery/add/delete flow
  in a clunkier form (check a box, then save the entire Setup form, instead
  of one button per service) and its "manage on the homepage" link pointed
  at the wrong page. Discovery, adding and deleting Docker services now only
  lives on Operations, where it already worked correctly.

### Changed

- The developer install script (`install-orion.cmd` / `repair-orion.cmd`) now
  names its Start Menu and Desktop shortcuts "StreamGaffer", like the
  installer does, and removes the old "Orion Home Cinema" ones so there are
  not two. (A Desktop shortcut you already had is kept under the new name.)
- The application icon is now the StreamGaffer ring-and-arrow icon in place of
  the leftover Orion symbol (window, tray, installer and shortcuts all use the
  same `assets\orion.ico` / `assets\orion-icon.png` files, now with the new
  artwork).
- Automatic spatial-audio switching now selects Windows DTS:X for a selected
  DTS codec, including DTS-HD Master Audio, not only tracks labelled DTS:X.
  The same-file Nuvio test confirmed audible DTS-HD MA and plain DTS tracks
  with the Denon showing DTS:X Master Audio; both restored the prior Atmos
  setting and 120 Hz desktop afterward. This does not prove untouched
  bitstream passthrough or DTS:X objects in the source.
- Nuvio Desktop 1.1.25 is included in the verified playback-event allowlist.
- Configurable playback-stop grace periods keep brief Nuvio episode gaps from
  ending the cinema session, while confirmed stops still restore the desktop.
- Settings' Plex token hint links Plex's own "Finding an authentication
  token" support article, the same way the TMDb key field already links
  TMDb's key page. (TMDb, Jellyfin, Emby and Kodi already explained what
  their field is for and how to get one; Jellyfin and Emby keep plain
  instructions rather than a link, since their dashboard address is the
  user's own local server, not a fixed public page.)
- Every dashboard page now links one shared stylesheet
  (`app/api/static/css/design-tokens.css`) for its colour palette instead of
  each page carrying its own copy. The three pages that already used a
  slightly different palette (Operations, Playback History, Service) keep
  their exact colours unchanged, now defined in that one shared file.
- The "Inter" font named in most pages' font stack is now actually bundled
  and loaded (`app/api/static/fonts/inter/InterVariable.woff2`, offline, no
  CDN); it previously had no `@font-face` rule, so every page silently fell
  back to Segoe UI.
- Every page now respects the operating system's "reduce motion"
  accessibility setting for its (small, non-essential) hover/state
  transitions.

- Playback History shows signal verification only when the television or
  receiver you configured can report the signal it receives. Equipment that
  cannot (every supported adapter today) no longer adds grey "not proof" or
  "verification unavailable" lines; a capable device shows a green verified
  line, or an amber line when its readings were unclear or it could not
  answer. The read model exposes a plain `capable` flag per picture and audio
  component.
- Playback History wording: "Windows display mode" with "23 Hz (the 23.976
  mode)", "Television", "Receiver" (instead of "AVR"), "Dolby Access (Windows
  Atmos app): installed", a separate "Play time" entry shown as 0:23, and the
  Windows "2 - " device index is no longer shown.

- Diagnostics and Cinema Checkup say plain **Healthy** / **Ready** when the
  only thing missing is a device that can measure the incoming signal. The
  "Independent output verification" row, the whole "Proof" category, the
  "not verified" audio-path notes and the picture "not measured" line are gone
  for equipment that cannot report the signal (and from the safe report). A
  signal row appears only for a configured television or receiver that can
  report the signal: verified is Ready, unclear or unreadable is a note. "No
  playback recorded yet" is now information ("Not yet"), not a warning, and a
  receiver listening mode that differs from the source is a plain note to
  check. A Cinema Checkup saved by an earlier version is not shown; run it
  again.
- The first-run walkthrough no longer promises to report unverifiable output.
- Cinema Checkup no longer adds a "Ready with notes" note just because
  Nuvio Desktop is installed but not open; that resting state is plain Ready.
  An unverified Nuvio version is still a note, and Nuvio running without
  StreamGaffer's detection still needs attention.
- Wording pass: Diagnostics says "One StreamGaffer runtime is running"
  (the word "independent" now means only "measured by the device"); the safe
  report labels the embedded result "Last saved Cinema Checkup" with its date so
  it cannot read as a live check; the Checkup says "receiver" instead of "AVR"
  and describes the HDR match as "the HDR support you set for your display".

### Fixed

- A web page open in your browser can no longer make StreamGaffer send a
  "opened in your browser instead of its usual window" notification to your
  phone: the window-fallback alert now refuses requests that come from a
  browser page and only accepts StreamGaffer's own window launcher.
- Sending a token with unusual (non-English) characters to a StreamGaffer
  action no longer causes an internal error; it is refused cleanly like any
  other wrong token.
- The Playback history delete buttons now use a signed, StreamGaffer-issued
  token, so another web app running on this PC (for example a Docker
  service's page) cannot plant a matching cookie and form value to delete
  history. A delete form left open across a restart still works.
- The Setup "Detect" button for the receiver's current input now needs
  Setup's own token and is a POST, so a web page cannot trigger the receiver
  check just by loading an image.
- The developer install and release-build scripts no longer crash with a raw
  PowerShell error when Python is missing or prints a warning while being
  checked; they reach their own plain-English message instead.
- A DTS track in a file whose name says "Atmos" (for example
  `...Atmos.DTS-HD.MA...`) is no longer announced as Dolby Atmos: the stream's
  own codec decides, so the Live cinema signal panel and the receiver check
  expect DTS, and a DTS:X name is likewise ignored for a Dolby track.
- After the home page's Dolby Atmos / DTS:X / Off buttons change Windows' spatial
  sound mid-film, the HDMI link is refreshed once so the receiver picks up the
  new format (a Denon kept showing DSUR after an Atmos click). Skipped when no
  film is tracked or the player owns the display. MPC-BE (and mpv) are then
  asked to reopen their audio output, so the sound comes back by itself instead
  of needing a tap on fast-forward.
- After a Dolby Atmos / DTS:X click, if the player blips (a brief 'stopped'
  report) and the same film carries straight on, the format you chose is now
  kept instead of being reset to the file's own format, and the Live cinema
  signal panel keeps showing your choice.
- The green / amber / red result message that appears at the top of the home
  page after a button press (such as choosing a format) now fades away by itself
  after about 12 seconds, and the message is removed from the address bar so a
  reload does not bring it back.
- Reading a Windows audio device's name no longer uses a buffer 8 bytes smaller
  than Windows' own PROPVARIANT on 64-bit Windows.
- StreamGaffer's conversation with mpv no longer takes one of mpv's own event
  lines (pause, seek, file-loaded) for the answer to a question, which could
  shift every later answer by one. Each question now has its own number, a reply
  that arrives together with an event is kept, and a missing reply fails after
  5 seconds instead of waiting for ever.
- A track chosen from the phone in Jellyfin is now kept for 45 seconds, not 15,
  while the server catches up, so a slow server no longer makes StreamGaffer
  announce the old track again.
- Receivers now say separately whether the volume can be SET. Only Denon and
  Marantz can; the other six brands still report the volume but no longer
  look as if the phone could change it.
- The sound-settings message no longer says 'Select the Denon output'; it names
  the Windows output StreamGaffer is actually using and gives the recommended
  Spatial sound setting (with the TV in the middle the receiver is not a Windows
  output at all).
- The MPC-BE guide explains that, when Stremio starts MPC-BE, the Live cinema
  signal can show the first track's format while a different track plays.
- Closing the Plex desktop app while a film is playing now ends the session in
  StreamGaffer's eyes at once, so the screen goes back to its desktop rate. The
  Plex server keeps listing a film for about three minutes after its player
  disappears, which used to leave the screen at the film rate for that long.
- After an audio-track change in a film Stremio plays through mpv, the sound no
  longer waits 10 to 20 seconds for mpv to fetch the new track: StreamGaffer
  jumps one second forward and straight back (only for network streams, only
  for mpv), the same fix a tap of fast-forward gave by hand.
- The elevated mpv helper now asks Windows which file it is when it makes its
  protected copy, instead of relying on sys.executable (which in a compiled
  build is not always the helper's own exe). The comments that said the
  substitution window was closed for good now say what it really does.
- A Rotel input name can no longer be a command word such as power_off or
  volume_down (a typo in Setup used to be sent at the start of every film).
- A phone push token that Firebase reports as dead is now forgotten for good;
  it used to be re-added from its old slot on every load.
- The cinema state monitor names MPC-HC and PotPlayer correctly instead of
  calling them Kodi.
- The MPC-BE setup guide says to change the audio track in MPC-BE's own menu
  when Stremio starts it, and that StreamGaffer reopens MPC-BE's sound after
  a phone track change.
- The ffprobe third-party notice and licence folders follow the lawyer's 10
  October corrections: xz/liblzma is labelled 0BSD, the notice no longer says
  all encoders are switched off (only the external encoder libraries are), the
  GCC runtime file names libgcc only, the libiconv licence file has a version,
  holder and source header, the mingw-w64 label follows its own licence file,
  and the build record's configuration field holds the single configure line.
- Display switching no longer switches itself off on a TV running at 59.94 Hz:
  the desktop rate is matched to the nearest listed whole-number mode when the
  exact fractional rate is not on Windows' list.
- Closing Stremio (or its background service) no longer starts the stop
  countdown for a film playing in Plex, Jellyfin, Emby or Kodi.
- The phone's Plex Pause and Stop only send the media key while Plex itself is
  playing, so they cannot pause Spotify or a browser tab.
- The Delete/Remove confirmation survives a name with an apostrophe or quote
  (it used to skip the question, and a crafted name could inject script).
- Saving private settings from several places at once no longer loses a setting
  or fails with 'could not save' (one shared lock, unique temporary files).
- A container update whose restart fails or times out after the new image was
  pulled is now rolled back to the previous image.
- MPC-BE no longer loses its sound after an audio-track change from the phone:
  the audio-output reopen it already got after a screen switch is now also done
  after the HDMI audio link is refreshed for the track change.
- Security: the local dashboard/API now refuses (HTTP 400) any request whose
  `Host` header does not name this PC, closing a DNS-rebinding hole where a
  malicious web page could point its own domain at 127.0.0.1, read pages
  that embed StreamGaffer's per-process tokens, and use them on protected
  routes (Setup save, Settings, service/container control, profile import).
  Only `127.0.0.1`, `localhost` and `[::1]` on port 8765 are accepted by
  default; with Network access switched on, this PC's own network addresses
  (and computer name) are accepted too. Found in an internal security review.
- Plex: switching audio tracks mid-file was invisible to StreamGaffer.
  Found live: the audio stream StreamGaffer read was whichever one came
  first in Plex's own stream list, not the one Plex marks selected, and
  even reading the right one, the session-change detection never noticed
  a track switch because Plex's `sessionKey` doesn't change for one.
  Fixed both. **Known remaining limitation, confirmed live and not
  fixable client-side:** at least the Plex for Windows desktop client
  does not update its own server session to reflect a track switch at
  all - `Stream.selected` kept reporting the original track selected
  minutes after switching to a different one, with no sign of catching
  up. A mid-file switch therefore still won't be detected with this
  specific client; other Plex clients were not tested and may differ.
- Emby: a TrueHD Atmos film played in Emby for Windows was recorded as plain
  TrueHD, so Windows spatial audio was never switched and the receiver showed
  DTS. Found in the first real playback test: Emby leaves the `Profile` field
  empty for TrueHD and E-AC-3 tracks, and the word "Atmos" appears only in the
  track's own name (for example `TrueHD Atmos 7.1 / 2781 kbps / Lossless`).
  StreamGaffer now also reads the track name, but only trusts Atmos on a
  TrueHD or E-AC-3 track and DTS:X on a DTS track, and ignores look-alikes and
  denials such as "Atmosphere", "non-Atmos" or "no Atmos".
- Display targeting now fails closed when Windows duplicates multiple active
  physical screens onto one display source. Setup explains that Windows must
  use Extend before that cinema screen can be selected.
- Docker-service configuration backups now stay with the packaged profile
  under `%LOCALAPPDATA%\Orion`, instead of writing beside the installed app.
- Setup waits for a genuinely new StreamGaffer runtime instance before
  reloading after Restart, so the old server cannot satisfy the readiness
  check during shutdown.
- The Windows safe suite now includes the CCD/EnumDisplayDevices merge and
  cloned-display regression test, and its desktop-window icon check no longer
  assumes a particular checkout drive or folder.

### Added

- **Emby playback provider.** StreamGaffer can watch an Emby server for
  playback that starts on this PC and switch the display and audio for it,
  recorded in Playback History as source Emby. It reads resolution, frame
  rate, Dolby Vision / HDR10 / HDR10+ / HLG / SDR, video and audio codec and
  channels, judging picture and sound separately when Emby transcodes. Field
  names were checked against a real Emby Server 4.10, not assumed from
  Jellyfin: Emby has no `AudioSpatialFormat`, so Dolby Atmos or DTS:X is
  reported only when the playing track's own text (`Profile`, `DisplayTitle` or
  the track name) says so and the codec can carry it, never from a codec alone.
  The API key is stored encrypted like the
  Jellyfin key and is sent only in Emby's `X-Emby-Token` header. Emby has
  entries in Setup, Settings and the first-run walkthrough; see `docs/emby.md`.
- Setup and Settings warn in plain words when the saved Jellyfin address is
  answered by Emby, or the saved Emby address by Jellyfin. Both default to
  port 8096, and "localhost" can reach the other one on a PC that runs both.
  The check is read-only, runs after the page has loaded, and says nothing
  for an empty, offline or unrecognised address.

- Unsigned per-user `StreamGaffer.msi` community installer path (MSVC
  Nuitka standalone + WiX). The payload is inspected so first-party
  `.py` source is not shipped; SmartScreen warnings are expected.
- The community MSI does not run Microsoft's WebView2 setup during
  install (that nested installer can abort with no error). Missing
  WebView2 is still handled when the native window starts, and the
  dashboard falls back to the ordinary browser.
- The unsigned MSI uses a standard installer UI. Running that MSI
  again offers Repair or Remove, and StreamGaffer launches when
  install or repair finishes. Repair and uninstall stop the packaged
  tray and runtime first so Windows does not show Files in Use, and
  the notification icon does not stay behind. That stop uses a
  windowless script so opening the MSI does not flash a console.
- New testers get Start with Windows from the unsigned MSI. If the
  existing cinema `OrionHomeCinema` startup command is already present,
  the MSI leaves it alone.
- `scripts/tester-wait-for-docker.cmd` waits for Docker Desktop's
  Linux engine, lists containers, then starts the packaged
  StreamGaffer tray so testers can discover a copied self-hosted
  stack. It refuses Windows-container mode, which cannot serve the
  pipe StreamGaffer uses.
- The unsigned MSI shows a Browse folder page so testers can install
  on a drive other than C:, still per-user and without Administrator.
  Repair and uninstall stop only processes from that chosen folder.
  Packaged settings, first-run answers, history and logs stay under
  `%LOCALAPPDATA%\Orion`. Uninstall removes the program, Start Menu
  shortcut and this MSI's registry values, and removes Start with
  Windows only when this MSI created it; it does not delete the Orion
  AppData profile.

### Changed

- Verified Nuvio Desktop 1.1.24's packaged playback-event contract and added
  it to the guarded Windows telemetry allowlist; unknown future versions still
  fail closed
- Remaining on-screen Orion wording now uses StreamGaffer, including
  recovery notices, cinema-state summaries, playback history, and the
  PowerShell tray labels; install identities stay Orion
- Playback from a 120 Hz desktop now continues to request each recognised
  stream's native Windows refresh-rate mode, while identifying refresh-only
  changes as unverified QMS candidates and refusing to guess unclear rates
- Setup, the homepage and the Windows tray now derive supported player names,
  availability and launch actions from one capability registry instead of
  maintaining separate Stremio and Nuvio menus
- Verified Nuvio Desktop 1.1.23's packaged playback-event contract and added
  it to the guarded Windows telemetry allowlist; unknown future versions still
  fail closed
- Nuvio stops and duplicate same-stream reattachments shortly after playback
  begins are no longer mistaken for next-episode handovers
- Invalid active-playback display checkpoints remain visible as recovery
  failures and are retried during final cleanup instead of being reported as
  successfully restored
- Nuvio next-episode handovers now retain the active display, Windows audio
  and AVR recovery checkpoints instead of restoring them between titles
- Player launch actions now target process-owned windows and use a stronger
  Windows foreground fallback; Stremio receives the same focus handling as
  Nuvio
- Homepage destinations and player launches now show immediate progress while
  slower status pages or applications open
- Replaced the detailed homepage with a compact cinema control surface: one
  player-launch area, the live signal and colour-coded destination buttons,
  with overall health reported only once through Diagnostics
- Moved service health, discovery, container updates and Nuvio bridge setup to
  a dedicated Operations page, removing duplicate navigation and actions
- Consolidated the future roadmap around resilient playback recovery,
  self-healing signal verification, provider failover, automatic player
  discovery, cinema scenes, compact privacy-safe Playback History summaries,
  homepage simplification and an optional Oracle/private-server control plane
  with a PWA companion
- Clarified that future playback summaries belong inside Playback History and
  must not introduce a separate Insights page, menu or settings area

### Fixed

- Cinema Checkup's overall result ignores persistent proof notes, so
  **Mark notes as read** returns the headline to Ready and stays next
  to **Run Cinema Checkup** while ordinary notes remain.
- After Setup Restart, the native window reloads automatically instead
  of asking testers to refresh a page that has no refresh control.
- Tray Exit closes the native StreamGaffer window so the taskbar button
  does not stay behind after the tray icon is gone.
- The cinema source-tree native window uses `assets\\orion.ico` instead
  of the generic pythonw taskbar icon. Packaged `desktop_window.exe`
  already carried that icon from the Nuitka build.
- Cinema screen setup now lists every active Windows display target,
  including a cloned HDMI TV that the old monitor-0 enumerator hid
  behind the DisplayPort PC monitor's name.

- The packaged cinema tray treats the MSI install folder as its root
  when `orion-tray.ps1` sits next to `background.exe`. Testers were
  seeing a generic or missing notification icon and Open StreamGaffer
  doing nothing, because the script still assumed the source-tree
  `scripts\\` layout.
- Packaged StreamGaffer now writes live settings next to the user
  AppData receipt folder rather than inside the program folder, and
  copies an older install-folder `data` copy there once if AppData
  does not already have it.
- Packaged Setup Restart now relaunches `background.exe --restart-wait`
  instead of a missing `.py` helper, and returns the restart reply before
  the runtime stops, so testers are not told to use the tray after Save
- Packaged tray Exit hides the notify icon before waiting on the runtime,
  so the icon does not stay behind after Exit StreamGaffer
- The unsigned MSI now ships this cinema PC's `orion-tray.ps1` menu and
  starts it from `tray_app.exe`, so testers get Segoe UI, Launch Stremio
  / Nuvio as top-level rows, and packaged `background.exe` instead of
  the old pystray Players submenu
- Packaged tray icon falls back to the StreamGaffer icon embedded in
  `tray_app.exe` when `assets\\orion.ico` is not beside the script
- Packaged tray and native window wait until the dashboard HTTP API
  answers, so Launch Stremio/Nuvio appear and the window is not a blank
  off-screen WebView2 surface
- AIOStreams Stremio detection no longer crashes when `%LOCALAPPDATA%` is
  missing; the provider now treats that as unavailable, matching the Stremio
  controller
- UsenetStreamer now terminates its `docker logs` watcher if the watch thread
  exits early, so a failed follow cannot leave a leftover Docker process
- SoundVolume helper detection now looks in `%LOCALAPPDATA%\StreamGaffer\tools\`
  first and falls back to the legacy Orion tools folder, and the running app
  copies those helpers across once when the StreamGaffer copies are missing
- Homepage display-recovery notices can be dismissed with OK in the native
  window, instead of depending on a browser refresh
- Tray Stop now reaches a console `main.py` runtime, not only `background.py`,
  so a leftover process cannot keep the tray stuck on Running
- Setup now remains available when its page updates before the running Orion
  process has restarted into the matching profile format
- Cinema Checkup notes can be marked as read and removed, returning its overall
  state to Ready until a later checkup produces new notes
- Operations service cards now show a permanent **Open details** cue and use a
  larger clickable area
- Playback History keeps each session timeline closed behind a clear view
  control until its details are needed

### Added

- A compact Playback History summary showing only the number of locally stored
  recent sessions and whether any restoration outcome needs review
- Reusable display profiles in Setup for keeping separate screen, desktop
  baseline, HDR-capability and read-only television-monitoring choices; the
  selected profile continues through the existing fail-closed multi-display
  targeting and recovery path
- Optional LG OLED/webOS monitoring that requests read-only permissions only,
  keeps the pairing key in Windows-protected storage and reuses live cinema
  status, Diagnostics, Cinema Checkup and Playback History without adding TV
  power, input or picture controls
- Opt-in Cinema Scenes with validated local room, player and content
  preferences, protected create/delete/launch actions and friendly homepage
  shortcuts that continue to use Orion's existing player and hardware safety
  boundaries
- Opt-in playback-provider failover with user-selected preferred and backup
  providers, service-aware health checks, three-check failure confirmation,
  two-check recovery confirmation and a hard no-switch boundary during active
  playback; independent provider monitoring remains the default
- Opt-in bounded active-session self-healing for verified display,
  spatial-audio and AVR fallbacks, with three-observation debounce, two
  attempts per component, cooldowns, manual-change preservation and unchanged
  recovery checkpoints; read-only monitoring remains the default
- Privacy-safe, plain-language cinema session timelines in Playback History,
  covering player detection, display and audio decisions, AVR actions,
  next-title handovers, startup retries, failures and restoration without
  copying raw device errors or private technical identifiers
- Bounded startup playback recovery that rejoins a supported active stream and
  retains valid display, spatial-audio and AVR checkpoints instead of restoring
  them underneath continuing playback
- First-click homepage opening from interactive Orion shortcuts while Windows
  startup remains silent in the notification area
- High-DPI-aware Segoe UI Variable typography, spacious rounded layout and
  modern rendering for a cleaner, consistent Windows tray menu
- Silent Windows shortcut and startup launching without a console-window flash
- Per-user Windows Install, Repair, Check and Uninstall entry points with
  dependency verification, Start Menu integration and profile-safe removal
- A dedicated multi-resolution Orion application and notification-area icon
- **Launch Stremio** and **Launch Nuvio** actions in the Windows tray; player
  launches remain inside Orion so monitoring and cinema preparation stay active
- Readiness-driven Nuvio bridge setup that recognises an existing local
  AIOStreams link, enables Nuvio monitoring safely and explains how template
  and manifest updates flow through the bridge
- Local Nuvio/AIOStreams bridge manifest that matches the exact signed stream
  selected by Nuvio without exposing the saved add-on credential
- Version-gated Nuvio playback lifecycle capture and FFprobe metadata handoff
  for display, spatial-audio, AVR and playback-history coordination
- Nuvio bridge setup with a copyable, credential-free localhost URL
- Windows notification-area lifecycle controller with Open, Start, Stop,
  Restart and an explicit per-user Start with Windows option
- Cooperative cross-process shutdown so tray actions allow active display,
  spatial-audio and AVR recovery to finish before Orion exits
- Bounded, read-only receiver discovery across active Windows network
  interfaces, with safe first-run prefill, configured-address verification
  when multicast is silent, and no automatic control opt-in
- Safe Nuvio Desktop installation detection, version reporting, setup guidance
  and a protected homepage launch/focus action
- A Nuvio-aware Cinema Checkup note that clearly separates application
  readiness from unavailable Windows playback telemetry
- Opt-in Cinema Session Coordinator for Denon/Marantz receivers, with
  separately enabled power-on, approved-input and unmute actions
- Protected Launch Stremio shortcut beside Orion's homepage health indicator
- AVR preparation before Stremio opens so HDMI handshaking precedes playback
- Atomic AVR recovery checkpoints, command verification and safe restoration
  of reversible settings that preserves manual receiver changes and leaves an
  AVR powered on for the next title
- FFprobe-backed Dolby Vision, HDR10+, HDR10 and HLG classification with
  video profile, pixel format, bit depth, chroma and colour metadata
- Source-picture compatibility evidence in Playback History and Cinema
  Checkup, kept explicitly separate from unmeasured Windows/television output
- Live homepage picture-signal facts alongside the existing audio-path guidance
- Recent settled audio-path evidence in Cinema Checkup
- One-button, read-only Cinema Checkup covering the configured profile,
  services, player detection, FFprobe, desktop baseline, recovery state,
  audio path and AVR monitoring
- Streamlined one-page onboarding with safe display, audio, Stremio,
  playback-provider and Docker-service detection
- Direct Setup, Diagnostics and History shortcuts on the homepage
- One-confirmation registration of preselected, recognised cinema containers
- Vendor-neutral, read-only AV receiver adapter contract
- Optional Denon/Marantz network status monitoring for power, input, volume,
  mute and sound mode
- Expected-versus-reported immersive audio comparison in playback history
- Live homepage audio guidance with a protected Windows sound-settings action
- Opt-in Atmos/DTS:X endpoint switching with exact-GUID verification and
  crash-safe restoration through separately installed SoundVolume helpers
- Read-only FFprobe audio metadata for AIOStreams and UsenetStreamer playback
- Default Windows audio-output observation and configured-receiver diagnostics
- Read-only Dolby Access and DTS Sound Unbound detection with content mapping
- Stream audio and observed Windows output details in playback history
- Guided system setup for display, playback-provider and content-directed audio
- Stream-derived playback refresh with only the desktop restoration rate configured
- Local installation profiles that survive repository updates
- Validated non-secret profile import/export with pre-change ZIP backups
- Windows-protected storage and a local Settings page for private values
- Roadmap architecture for reusable profiles, vendor-neutral AVR adapters,
  Nuvio Desktop and an optional self-hosted control plane

- Atomic display recovery checkpoints before cinema-mode switching
- Automatic display restoration after an interrupted Orion session
- Homepage recovery and failure status messages
- Fail-closed display switching when recovery state cannot be saved
- Existing MediaProfile desktop baseline kept independent of temporary stream FPS
- User-controlled Stremio launch with AIOStreams playback detection enabled
- Homepage health indicator and read-only system diagnostics page
- Safe diagnostic reports that exclude private configuration and playback data
- Windows pull-request regression checks for critical Orion workflows
- Simulated playback lifecycle coverage from 120 Hz through cinema mode and restoration
- Tamtaro AIOStreams template version detection on the AIOStreams service page
- One-time secure AIOStreams configuration linking using Windows-protected credentials
- Authenticated template update launch with the latest Tamtaro template preselected

### Fixed

- Playback-history delete forms now remain valid across an Orion restart while
  retaining same-site request protection
- Dolby/DTS family compatibility is reported without assuming height speakers
- AVR sound mode is refreshed during active playback so history records the
  settled listening mode instead of an initial stereo state
- Removed the TMDb API key from tracked application configuration
- Missing TMDb credentials no longer cause playback metadata lookup errors

- Playback metadata is retained when display switching is safely blocked
- Console and background launchers now enforce the same single Orion instance
- AIOStreams service page reports whether Stremio playback detection is ready
- Updated Stremio WebView2 security requirements are included when launching playback detection
- Background playback analysis resolves per-user WinGet FFprobe installations
- AIOStreams 2.33 template updates now guide users through loading the existing
  configuration before application so saved services are preselected
- Playback detection accepts streams served by Orion's configured local
  AIOStreams service while continuing to ignore unrelated local services

---

## [0.8.0] - 2026-08-04

### Summary

This release establishes Orion's new playback architecture and completes the foundation for Orion's cinema engine.

Orion can now detect playback, identify media selected through AIOStreams, retrieve TMDb metadata, perform technical analysis, analyse the optimal display mode, and maintain a shared playback context throughout the application.

---

### Added

#### Core

- OrionEngine
- MovieContext
- PlaybackSession
- MediaSession
- ProviderManager
- Configuration management

#### Playback

- Playback detection
- Playback session lifecycle
- Playback start/stop monitoring
- AIOStreams integration

#### Metadata

- TMDb API integration
- IMDb lookup
- Movie metadata model
- Automatic poster and backdrop retrieval

#### Technical Analysis

- TechnicalManager
- TechnicalExtractor
- TechnicalMetadata model

(Currently uses placeholder values ready for MediaInfo and FFprobe.)

#### Cinema

- CinemaEngine
- CinemaSession
- Display analysis
- Refresh-rate recommendation engine

#### Display

- Display mode detection
- Display restore system
- Display switching framework

#### Events

- MovieContext
- Event-driven playback pipeline
- MediaSession subscriptions

#### Diagnostics

- System dashboard
- Docker service monitoring
- Service health checks
- Hardware detection
- Display detection
- Orion Doctor
- Recommendation engine

---

### Changed

- Introduced OrionEngine as the central orchestration layer.
- Introduced MovieContext as the shared playback model.
- PlaybackSession now owns the active playback context.
- Runtime responsibilities have been simplified.
- Managers are being standardised around the `analyse(context)` pattern.
- Improved modular architecture throughout the application.
- Reduced duplicated application state.

---

### Fixed

- Playback pipeline stability
- Movie detection workflow
- TMDb metadata integration
- Technical metadata processing
- Display recommendation workflow
- Runtime architecture consistency

---

## Current Workflow

Playback Detection

↓

Movie Selection

↓

TMDb Metadata

↓

Technical Analysis

↓

Cinema Analysis

↓

Display Recommendation

↓

Playback End

↓

Display Restore

---

## Known Limitations

- Technical metadata currently uses placeholder values.
- Frame-rate detection is currently hard-coded to 23.976 fps.
- TV episode metadata requires additional handling.
- Playback recovery after Orion starts mid-playback is not yet implemented.
- Automatic Windows refresh-rate switching has not yet been enabled.

---

## Upcoming (0.9.0)

### Planned

- Playback recovery
- MediaInfo integration
- FFprobe integration
- Accurate FPS detection
- Automatic Windows refresh-rate switching
- HDR and Dolby Vision detection
- Audio codec detection
- TV episode support
- Live playback dashboard

---

## [0.9.0] - 2026-08-05

### Added

- Orion Engine introduced as the central orchestration layer
- Local Orion REST API
- Playback API endpoint (`POST /playback`)
- API controller architecture
- Playback request model
- API routing framework
- Engine package structure

### Changed

- Refactored runtime to use Orion Engine
- Simplified playback pipeline
- Consolidated engine architecture
- Prepared playback providers for API-driven integration

### Fixed

- Runtime engine duplication
- Package import structure
- Playback session flow

**Project Status**

Foundation Complete ✅
