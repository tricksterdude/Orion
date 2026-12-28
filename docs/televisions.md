# Read-only television monitoring

Orion can optionally monitor an LG OLED or other compatible LG webOS TV, an
Android TV / Google TV set, or a Samsung Tizen TV (2018+ token-auth models),
on the same local network. The first tested models are the LG C3, a TCL
Android TV, and a Samsung QE43QN70HAUXXU.

## Setup

In **Setup**, open **Read-only television monitoring**, choose the
television's family and enter its local IP address or host name. Save the
profile, then choose **Pair read-only monitor**:

- **LG OLED / webOS**: approve Orion directly on the TV while it's on - a
  single on-screen Yes/No prompt, nothing to type.
- **Android TV / Google TV**: the TV shows a 6-digit code. Setup will show a
  field for it right after you start pairing - enter the code there as soon
  as you can read it off the screen, since it expires quickly.
- **Samsung Tizen**: like LG, a single on-screen Allow/Deny prompt while the
  TV is on - nothing to type. The TV itself generates the approval token, an
  8-digit number, rather than Orion choosing one.

The approval key is encrypted for the current Windows account. The address is
kept only in Orion's ignored local profile. Neither appears in the safe
diagnostic report or playback history.

## What Orion reads

- Power state (LG and Android TV only - see below)
- Model information (all three)
- Foreground TV app or input identifier (LG only; Android TV may not always
  report this; Samsung's API has no equivalent at all)
- Current picture preset when that webOS version exposes it (LG only)

**Samsung reports no power state at all**, unlike LG and Android TV. The
original design assumed a powered-off Samsung TV drops off the network the
way an off Android TV or LG standby doesn't - live testing against a real
QE43QN70HAUXXU disproved this: the TV stayed fully network-reachable, on
every endpoint checked, the entire time it was genuinely off. Rather than
report a power reading known to be wrong, this adapter reports none - see
`docs/samsung-tizen-tv.md` for the full live-test finding.

None of the three adapters has any television control method, and all three
refuse any request outside their own status read. Orion does not turn the TV
on or off, change inputs, open apps, adjust volume or write picture settings.

## 120 Hz, QMS and output verification

The LG C3's normal 120 Hz desktop mode can be saved as Orion's recovery
baseline. During playback, Orion still asks Windows for the stream's native
rate: 23.976, 24, 25, 29.97, 30, 50, 59.94 or 60 fps maps to Windows' matching
23, 24, 25, 29, 30, 50, 59 or 60 Hz mode. Orion does not keep film content at
120 Hz merely because 120 is an even multiple of some film rates.

The request preserves the current resolution and bit depth and changes only
the refresh rate. That is the kind of transition QMS can make seamless when
the GPU, driver, HDMI path and television all support and enable it. Orion
does not turn QMS on, and a mode change still proceeds safely if QMS is absent.
Unknown or unclear source frame rates are left unchanged rather than rounded
to the nearest known film rate. The saved 120 Hz desktop baseline is restored
when playback ends.

The LG status API does not provide enough trustworthy evidence to claim that
the GPU-to-HDMI path used QMS or that the panel rendered a particular HDR
format. Orion therefore labels a refresh-only change only as a QMS candidate,
keeps the TV report separate and never presents the HDMI output as
independently verified.

## Motion smoothing ("the soap opera effect") is not something Orion controls

The 120 Hz/QMS handling above only fixes **judder** - matching the screen's
refresh rate to the film's own frame rate. It has nothing to do with
**motion smoothing** (frame interpolation, sometimes called the "soap opera
effect"), which is an entirely separate picture setting that lives on the
television itself: LG calls it **TruMotion**, Samsung calls it **Auto
Motion Plus**, and on Android TV/Google TV sets the name varies by
manufacturer (often "Motion Smoothing" or "Motionflow"). Orion never reads,
sets, or reports this setting on any television family, and cannot warn a
user about it.

This isn't a scope choice - a live investigation (2026-09-28, see
`scripts/explore_lg_picture_settings.py` and
`C:\SharedFolder\lg-picture-settings-motion-probe-2026-09-28.md`) confirmed
it's a real limitation of the LG's own read API, not a missing feature:
LG's `getSystemSettings` call can genuinely return real picture values
(`realCinema`, `motionEyeCare`, `smoothGradation`, `dynamicColor`,
`superResolution` were all confirmed readable and correct on a real C3),
but TruMotion and its related keys (`truMotionMode`, `truMotionJudder`,
`truMotionBlur`, `motionPro`, `motionProOLED` - all confirmed genuine,
settable LG webOS keys via a third-party source, not guesses) returned
nothing on every read attempt. LG's own developer forum confirms
`getSystemSettings` officially only reads back contrast, backlight,
brightness and color - other picture settings, including motion controls,
appear to be exposed for writing but not reading via this API.

Motion smoothing typically defaults off in a Cinema or Filmmaker picture
mode (which is designed, industry-wide, to disable exactly this kind of
processing) and can default on in Vivid or Standard modes - but Orion
cannot verify either state on any TV family, so it never claims to.
