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

The LG C3's normal 120 Hz desktop mode can already be saved as Orion's recovery
baseline. Current playback switching still asks Windows for a direct film rate
such as 23/24, 50 or 59/60 Hz. Orion does not yet optimise that choice around
120 Hz or deliberately engage QMS.

The LG status API does not provide enough trustworthy evidence to claim that
the GPU-to-HDMI path used QMS or that the panel rendered a particular HDR
format. Orion therefore labels the TV report separately and continues to say
that the HDMI output was not independently verified.
