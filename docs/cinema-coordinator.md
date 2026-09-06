# Cinema Session Coordinator

The Cinema Session Coordinator prepares explicitly supported equipment for a
playback session and restores it afterwards. It is local, optional and disabled
by default.

## Denon/Marantz first version

Setup offers three independent actions:

- Power the receiver on when it is confirmed to be in standby
- Select one configured cinema input
- Unmute the receiver when it is confirmed to be muted

Orion does not change volume or listening mode. Windows spatial-audio
selection remains a separate opt-in system with its own checkpoint.

## Safety and restoration

Before sending the first command, Orion atomically records the receiver's
confirmed power, input and mute state in `data/receiver_recovery.json`. Every
command is followed by a status query and must be confirmed. A partially
completed preparation is rolled back when possible.

At playback end, Orion restores only values it changed and only if the current
value still equals Orion's target. This means a manual input, mute or power
change made during playback is preserved. An unfinished checkpoint is retried
at the next Orion startup and is surfaced by Cinema Checkup.

For standby power-on and recovery, Denon/Marantz Network Control should be set
to **Always On**. The receiver address and cinema input remain explicit Setup
choices; network discovery and additional receiver vendors are later adapter
work.

The first adapter uses Denon's documented `PW`, `SI` and `MU` network commands.
See the [Denon control protocol](https://assets.denon.com/DocumentMaster/UK/AVR4311CI_AVR4311_PROTOCOL_V720.pdf)
and the [AVR-X1700H Network Control setting](https://manuals.denon.com/avrx1700h/eu/en/OBAOSYixgozmlg.php).
