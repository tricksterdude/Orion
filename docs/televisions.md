# Read-only television monitoring

Orion can optionally monitor an LG OLED or other compatible LG webOS TV on the
same local network. The first tested model is the LG C3.

## Setup

In **Setup**, open **Read-only television monitoring**, choose **LG OLED / webOS**
and enter the TV's local IP address or host name. Save the profile, then choose
**Pair read-only monitor** while the TV is on and approve Orion on the TV.

The approval key is encrypted for the current Windows account. The address is
kept only in Orion's ignored local profile. Neither appears in the safe
diagnostic report or playback history.

## What Orion reads

- Power state
- LG model information
- Foreground TV app or input identifier
- Current picture preset when that webOS version exposes it

The network adapter contains no television control methods and refuses any
request outside those four status endpoints. Orion does not turn the TV on or
off, change inputs, open apps, adjust volume or write picture settings.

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
keeps the TV report separate and continues to say that the HDMI output was not
independently verified.
