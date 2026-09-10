# Read-only cinema state monitoring

During an active playback session, Orion continuously compares the state it
intends to keep with state that the existing Windows and AVR adapters can
safely observe. The live **Cinema state** panel on the local homepage reports
the current result for:

- the Windows display resolution and refresh rate;
- the default Windows multimedia output and, when Orion selected it, the
  endpoint spatial-audio format; and
- the configured AVR's power, input and mute values that the user explicitly
  allowed Orion to prepare.

At session start, the current display mode and default audio endpoint become
the safe baseline. A successfully confirmed cinema display switch or automatic
spatial-audio selection replaces the corresponding baseline. In observe-only
AVR mode Orion reports availability and observed state without inventing a
target. In automatic AVR mode only the individually enabled power, input and
unmute targets are compared.

The observer runs independently of the playback loop at a bounded interval.
Read failures and network timeouts become an **Observation incomplete** result;
they do not escape into playback control. A mismatch becomes **Attention
needed**, identifies the affected component, and explicitly says that no
change was made. Monitoring ends before normal session restoration begins.

## Safety and privacy boundary

This milestone is reporting only. The monitor does not call display switching,
spatial-audio setters or AVR control methods. It does not retry preparation,
self-heal, fight a manual change, alter provider behavior, touch recovery
checkpoints or perform the intentional Nuvio next-episode HDMI reconnect.

The local status document contains only concise user-facing display modes,
audio/receiver names and relevant AVR state. It excludes stream URLs, device
IDs, receiver addresses, credentials and raw adapter errors. The local API is
served only through Orion's loopback server with `Cache-Control: no-store`.

Bounded self-healing remains a separate roadmap item and must preserve these
read-only and manual-change boundaries when it is designed.
