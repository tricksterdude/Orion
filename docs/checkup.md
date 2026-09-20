# Cinema Checkup

Cinema Checkup is StreamGaffer's one-button readiness preflight. It gathers the
existing system checks into one clear result before a film starts.

## What it checks

- The local system profile has been reviewed and confirmed
- StreamGaffer configuration, Docker, FFprobe and single-instance protection
- Configured cinema services and supported player detection
- The current Windows display matches the saved desktop restoration baseline
- No display, spatial-audio or receiver recovery checkpoint is still pending
- Automatic spatial-audio helpers are available when automatic mode is enabled
- The most recent completed playback confirmed display, spatial-audio and any
  automatic receiver session cleanup
- The most recent source picture format matches the HDR support you set for
  your display
- The receiver's listening mode agrees with the source audio (a difference is
  shown as a note to check)
- If the television or receiver you configured can report the signal it
  receives, what it reported for the latest session (see "Signal readings"
  below)
- The configured Windows audio output and optional receiver monitor are available
- The optional LG television monitor is paired and reachable

## Safety

The checkup is read-only. It does not start a title, switch refresh rate,
change the Windows spatial format, control the receiver, or modify Docker. StreamGaffer
does not change television power, inputs or picture settings. StreamGaffer
refuses to run it during active playback so that the temporary cinema state is
never mistaken for the normal desktop baseline.

Only the latest result is saved locally in `data/cinema_checkup.json`. The file
is excluded from Git and contains no credentials or playback URLs.

## Result meanings

- **Ready** means every operational check passed. Equipment that cannot
  measure the incoming signal (every supported television and receiver today)
  never lowers the result and adds no rows, headings or counted notes.
- **Ready with notes** means playback can usually proceed, but there is
  something you could act on, such as confirming setup, or a device that can
  report the signal but did not this time. Those notes can be marked as read.
  The **Mark notes as read** control sits next to **Run Cinema Checkup**.
- **Needs attention** means a required component or recovery guarantee could
  not be verified. Follow the guidance shown for that check before playback.

Before the first title has been played, the list shows a plain **Not yet**
entry ("No playback has been recorded yet") instead of warnings; the
recovery, picture and audio results appear after the first completed playback.

## Signal readings

A missing measurement capability is not a fault, so the checkup does not
mention it. A **Signal reported by your devices** entry appears only when the
television or receiver you configured in Setup declares that it can report the
signal it receives (StreamGaffer does not scan the network for other
equipment). With such a device the entry is **Ready** when its readings were
verified, and **Ready with notes** when the readings were unclear or the
device could not report the signal this time. With today's supported LG and
Denon/Marantz adapters no such entry exists and the checkup can show plain
**Ready**.
