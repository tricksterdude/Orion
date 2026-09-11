# Cinema Session Coordinator

The Cinema Session Coordinator prepares explicitly supported equipment for a
playback session and safely cleans up reversible changes afterwards. It is
local, optional and disabled by default.

When Stremio is launched from Orion's homepage, receiver preparation happens
before the player opens. This gives power-on and HDMI input handshaking time to
settle before a title starts.

## Denon/Marantz first version

Setup offers three independent actions:

- Power the receiver on when it is confirmed to be in standby
- Select one configured cinema input
- Unmute the receiver when it is confirmed to be muted

Orion does not change volume or listening mode. Windows spatial-audio
selection remains a separate opt-in system with its own checkpoint.

Power-on is a persistent preparation action: Orion checks the receiver first,
powers it on only when it is in standby, and leaves it on after playback so the
next title can start without another power cycle.

## Safety and restoration

Before sending the first command, Orion atomically records the receiver's
confirmed power, input and mute state in `data/receiver_recovery.json`. Every
command is followed by a status query and must be confirmed. A partially
completed preparation is rolled back when possible.

At playback end, Orion restores reversible input and mute values only when the
current value still equals Orion's target. Power is not switched back to
standby. A manual input, mute or power change made during playback is
preserved. An unfinished checkpoint is retried at the next Orion startup and
is surfaced by Cinema Checkup.

An active session also has state monitoring. It periodically observes
the configured receiver and compares only the automatic power, input and
unmute outcomes that the user enabled. Read-only mode is the default. With the
separate bounded self-healing opt-in, a newly prepared target can be reapplied
only after three identical observations, only from its exact checkpointed prior
value, and only twice per session with a cooldown. Once a prepared target has
been observed healthy, any later change is authoritative and never reversed.
Observe-only AVR mode receives no target and never runs correction. Monitoring
stops before this coordinator begins restoration; correction reads but never
writes or clears its checkpoint.

For standby power-on and recovery, Denon/Marantz Network Control should be set
to **Always On**. The receiver address and cinema input remain explicit Setup
choices; network discovery and additional receiver vendors are later adapter
work.

The first adapter uses Denon's documented `PW`, `SI` and `MU` network commands.
See the [Denon control protocol](https://assets.denon.com/DocumentMaster/UK/AVR4311CI_AVR4311_PROTOCOL_V720.pdf)
and the [AVR-X1700H Network Control setting](https://manuals.denon.com/avrx1700h/eu/en/OBAOSYixgozmlg.php).
