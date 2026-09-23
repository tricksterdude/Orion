# MPC-HC playback

## Status

MPC-HC 2.8.2 support is implemented on the `codex/mpc-hc-support`
feature branch. Automated coverage is part of the Windows safe suite. A
controlled playback/display/audio/receiver test on the designated cinema PC
is still required before this player is described as live-proven.

MPC-BE is not covered by this implementation. Although the products share
history and similar names, its web interface and returned fields must be
checked independently before reusing this adapter.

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
- Working tree after the implementation commit: clean
- Automated result: Python compilation, all 92 Windows safe-suite scripts and
  the Git whitespace check passed
- Live result: not run; Richard must explicitly approve the start and be
  present before MPC-HC is launched, media is opened, or display/audio settings
  are changed for this test
- Installer: intentionally unchanged
- Remaining risks: the real MPC-HC 2.8.2 status payload, selected-track mapping,
  FFprobe access to the playing file, display switch/restore, LAV Audio
  bitstreaming, audible output and receiver observations still need controlled
  confirmation on the cinema PC
- Next action: with Richard present and explicitly ready, enable MPC-HC's web
  interface on port 13579 with **localhost only**, then run the numbered live
  gate above one observation at a time
