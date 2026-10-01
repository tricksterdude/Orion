# MPC-HC playback

## Status

MPC-HC 2.8.2 support is implemented, reviewed, merged into `main`, and
live-proven. Automated coverage is part of the Windows safe suite, and the
controlled playback/display/audio/receiver test on the designated cinema PC
passed on 23 September 2026.

MPC-BE is not covered by this implementation. Although the products share
history and similar names, its web interface and returned fields were
checked independently rather than reusing this adapter - see `docs/mpc-be.md`
for that separate integration, including its real gap (no audio-track
information at all).

## Safe connection

MPC-HC 2.8.2 has a built-in JSON status page. StreamGaffer reads only:

`http://127.0.0.1:13579/status.json`

The port is configurable, but the address is deliberately fixed to this PC.
StreamGaffer does not expose MPC-HC to the network and does not use its remote
control commands.

In MPC-HC:

1. Open **Options → Player → Web Interface**.
2. Enable the web interface.
3. Leave the port at **13579**, or enter the same custom port in
   StreamGaffer Setup.
4. Enable MPC-HC's option that restricts the web interface to
   **localhost only**.

The localhost restriction matters because MPC-HC's web interface has no
password. File browsing and remote-control pages are part of that interface,
even though StreamGaffer itself uses only the read-only JSON status page.

## Audio Renderer - avoid a startup delay

**Found live 2026-10-01**, on Richard's own Denon setup: with MPC-HC's Audio
Renderer (**Options → Playback → Output**) left on **System Default**, or set
to a specific device via DirectSound, audio could take several seconds to
arrive when playback started or resumed, even moments after the same title
had just been playing audibly. Switching Audio Renderer to **MPC Audio
Renderer** removed the delay reliably across repeated play/stop/resume tests,
including after the display reverted from the cinema refresh rate - the
DirectSound-to-named-device option still occasionally lost audio, MPC Audio
Renderer never did. **Recommend MPC Audio Renderer**, not System Default or a
DirectSound device, and not WASAPI Exclusive (which has its own well-known
re-lock delay after an HDMI re-sync). This is confirmed only against this one
real receiver and one real PC; it is not proven as a universal rule for every
AVR.

This combines with `app/audio/nuvio_keepalive.py`'s own fix the same day: its
background keepalive stream (looped the whole time Stremio/MPC-HC's process
is open, to stop Windows from treating the HDMI link as idle) used to be
genuine digital silence, which some receivers and Windows' own audio stack
can still treat as "no signal." It now plays one smallest-possible non-zero
sample per loop instead, matching the technique dedicated tools for this
class of problem use. The live test that confirmed MPC Audio Renderer above
ran with this fix already in place; which of the two changes matters more
was not isolated further once both together proved reliable.

## What StreamGaffer reads

The status feed supplies the current file path, Playing/Paused/Stopped state,
MPC-HC version and selected audio-track position/name. A Paused file remains
one active cinema session. MPC-HC keeps the last path loaded after Stop, so
StreamGaffer requires the live state as well as a path and ends the session on
Stop.

For a normal local file, StreamGaffer analyses the actual file with FFprobe.
That is the source of frame rate, colour/HDR information and audio properties;
the selected audio-track position from MPC-HC is used so an alternate track is
not silently reported as the default. If the file cannot be analysed, those
properties stay unknown. A filename, MPC-HC track label or receiver sound-mode
label is not presented as proof of the source or final HDMI signal.

## Display and audio ownership

MPC-HC's status feed does not report whether MPC-HC or madVR is configured to
switch refresh rate, and it does not report whether the active audio filter is
bitstreaming. Setup therefore keeps two separate, off-by-default choices:

- **MPC-HC or madVR changes the display refresh rate** — StreamGaffer observes
  playback and receiver/television state but makes no competing display switch.
- **MPC-HC sends compressed audio directly to the receiver** — StreamGaffer
  leaves the Windows spatial-audio setting unchanged.

Do not infer one choice from the other. A player may own audio but not display
switching, or display switching but not audio. The live test must record the
MPC-HC/LAV/madVR settings actually used and keep source metadata, requested
Windows changes, audible sound and receiver observations as separate facts.

## Live verification — 23 September 2026

Richard supervised the test throughout. MPC-HC 2.8.2.0 was installed locally,
its web interface was enabled on port 13579 with **localhost only**, and a
request addressed through this PC's LAN address was blocked. The loopback JSON
feed remained available.

The first idle connection exposed MPC-HC's real `-1` / `N/A` state before any
file has been loaded. StreamGaffer now accepts that as a valid idle player while
still treating it as no playback. The test title was a local 1920×1080 AVC file
at 23.976 fps with selectable Dolby TrueHD/Atmos and DTS-HD Master Audio 7.1
tracks. StreamGaffer read the selected track from MPC-HC and FFprobe confirmed
the corresponding file stream.

With MPC-HC's fullscreen refresh switching disabled and both StreamGaffer
ownership choices off:

- StreamGaffer changed Windows from 3840×2160/120 Hz to 3840×2160/23 Hz and
  restored 120 Hz after Stop.
- The Dolby track played audibly. On the first Dolby-to-DTS track change,
  Windows changed from Dolby Atmos to DTS:X but MPC-HC's active audio renderer
  went silent. This exposed a missing same-rate HDMI reconnect outside the
  existing Nuvio path.
- Commit `c218da9` made that reconnect player-neutral when Windows actually
  changes spatial format and the cinema refresh rate is already correct. On the
  supervised repeat, sound returned after both Dolby-to-DTS and DTS-to-Dolby
  changes; Richard observed the expected brief screen flicker during each HDMI
  reconnect.
- During DTS-HD MA 7.1 playback, Windows was set to DTS:X, the Denon network
  status reported `DTS:X MSTR`, and Richard read `DTS:X MA` on the receiver's
  physical display. These are output observations, not proof that the source
  contains DTS:X objects; FFprobe identified the selected source track as
  DTS-HD Master Audio 7.1 with no immersive-audio metadata.
- After Stop, Windows returned to Dolby Atmos, the display returned to
  3840×2160/120 Hz, the Denon HDMI endpoint remained active, and no display,
  spatial-audio or receiver recovery checkpoint remained.

This test proves the StreamGaffer-owned display and decoded-Windows-audio path.
It does not prove MPC-HC/madVR-owned refresh switching or a direct LAV Audio
bitstreaming configuration; those remain explicit, off-by-default choices.

## Live-test gate

Before calling MPC-HC support complete:

1. Confirm MPC-HC 2.8.2 is detected through the localhost-only status page.
2. Play a known local title and confirm StreamGaffer records the selected
   file and audio track.
3. With MPC-HC/madVR display switching off, confirm StreamGaffer requests the
   expected mode and restores the original desktop mode after Stop.
4. Exercise the saved direct-audio choice that matches the actual LAV Audio
   configuration. Confirm audible sound and record exactly what the receiver
   displays without treating that label as source proof.
5. Repeat with player-owned display switching only if Richard approves that
   controlled change. Confirm StreamGaffer stands aside and does not restore a
   display mode it did not change.
6. Confirm the normal Windows sound and desktop mode are usable after the
   test, and review Playback History for display, audio and receiver recovery.

No installer build is part of this milestone.

## Implementation handoff — 23 September 2026

- Branch: `codex/mpc-hc-support`
- Baseline: `d6611aa` (`main` when this feature branch was created)
- Implementation commit: `c615214` (`Add MPC-HC playback support`)
- Live-fix commits: `a53c3c6` accepts MPC-HC's observed idle state and
  `c218da9` restores sound after a same-rate spatial-audio track change
- Integration commit: `46a678a` (`Merge MPC-HC playback support`)
- Final automated result: Python compilation, all 94 authoritative Windows
  scripts and the Git whitespace check passed on the combined current
  `main` code after the live-discovered fixes
- Live result: passed under Richard's direct supervision, with the evidence and
  limits recorded above
- Installer: intentionally unchanged
- Remaining risks: MPC-HC/madVR-owned refresh switching and direct LAV Audio
  bitstreaming were not enabled in this pass; MPC-BE was kept as its own
  separate integration (`docs/mpc-be.md`), now implemented and awaiting its
  own live test
- Next action: none outstanding for MPC-HC itself
