# Cinema Checkup

Cinema Checkup is StreamGaffer's one-button readiness preflight. It gathers the
existing system checks into one clear result before a film starts.

## What it checks

- The local system profile has been reviewed and confirmed
- StreamGaffer configuration, Docker, FFprobe and single-instance protection
- Configured cinema services and supported player detection
- The current Windows display matches the saved desktop restoration baseline
- No display, spatial-audio or AVR recovery checkpoint is still pending
- Automatic spatial-audio helpers are available when automatic mode is enabled
- The most recent completed playback confirmed display, spatial-audio and any
  automatic AVR session cleanup
- The most recent source picture format matches the configured HDR capability
- The latest session contains independently observed picture and received-audio
  facts where configured adapters explicitly support them
- Source audio and receiver listening-mode labels are kept as separate context,
  never treated as received-signal proof
- The configured Windows audio output and optional AVR monitor are available
- The optional LG television monitor is paired and reachable

## Safety

The checkup is read-only. It does not start a title, switch refresh rate,
change the Windows spatial format, control the AVR, or modify Docker. StreamGaffer
does not change television power, inputs or picture settings. StreamGaffer
refuses to run it during active playback so that the temporary cinema state is
never mistaken for the normal desktop baseline.

Only the latest result is saved locally in `data/cinema_checkup.json`. The file
is excluded from Git and contains no credentials or playback URLs.

## Result meanings

- **Ready** means every check passed.
- **Ready with notes** means playback can usually proceed, but StreamGaffer has advice
  such as confirming setup or completing a first playback proof.
- **Needs attention** means a required component or recovery guarantee could
  not be verified. Follow the guidance shown for that check before playback.

The independent-output note is deliberately persistent: marking ordinary notes
as read cannot hide missing signal proof. With today's supported LG and
Denon/Marantz adapters, Cinema Checkup remains **Ready with notes** even when all
operational checks pass. This does not block playback or ask StreamGaffer to change any
device; it prevents an unsupported **Ready** claim.
