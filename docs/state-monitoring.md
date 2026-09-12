# Cinema state monitoring and bounded self-healing

During an active playback session, Orion continuously compares the state it
intends to keep with state that the existing Windows and AVR adapters can
safely observe. The live **Cinema state** panel on the local homepage reports
the current result for:

- the Windows display resolution and refresh rate;
- the default Windows multimedia output and, when Orion selected it, the
  endpoint spatial-audio format; and
- the configured AVR's power, input and mute values that the user explicitly
  allowed Orion to prepare.

Display, Windows audio, AVR and television state are read by separate observer
components with the same small interface. The session monitor combines those
results and owns the bounded self-healing rules; the observers themselves never
apply corrections. This keeps each hardware path independently testable without
weakening the shared session safeguards.

At session start, the current display mode and default audio endpoint become
the safe baseline. A successfully confirmed cinema display switch or automatic
spatial-audio selection replaces the corresponding baseline. In observe-only
AVR mode Orion reports availability and observed state without inventing a
target. In automatic AVR mode only the individually enabled power, input and
unmute targets are compared.

The observer runs independently of the playback loop at a bounded interval.
Read failures and network timeouts become an **Observation incomplete** result;
they do not escape into playback control. A mismatch becomes **Attention
needed** and identifies the affected component. Monitoring ends before normal
session restoration begins.

Read-only observation remains the default. Setup has one separate, explicit
**Enable bounded active-session self-healing** switch. Its value is captured at
session start and configuration read failures disable healing.

When enabled, Orion requires three consecutive, identical mismatch
observations before considering an action. Each component can receive at most
two correction attempts in one playback session, separated by a 30-second
cooldown. A provider handover clears incomplete debounce evidence but does not
reset the attempt limit. Observation failures never count toward the debounce.

A correction is allowed only while a newly applied automatic target is still
being verified. Once that target has been observed healthy, a later change is
treated as the user's authoritative choice for the rest of the session. The
hardware guard then applies a second, stricter check:

- display correction requires the existing valid desktop recovery checkpoint,
  a Windows-tested supported target, and an observed fallback to that exact
  saved desktop mode;
- Windows audio correction applies only to the allow-listed Atmos or DTS:X
  spatial GUID on the exact endpoint in the existing spatial recovery
  checkpoint, and only when it fell back to the saved pre-session GUID; Orion
  has no verified default-endpoint setter, so an output-device change is
  preserved as manual;
- AVR correction requires automatic AVR mode, the existing checkpoint, the
  same configured local receiver, an advertised control capability and a
  mismatch that exactly equals the checkpointed pre-session value. Only the
  already-enabled power, input and unmute target can be repeated.

Any unfamiliar value, different endpoint/receiver, missing or invalid
checkpoint, unsupported capability, or unverified result stops correction for
that component. Orion never changes volume or listening mode.

## Safety and privacy boundary

The correction methods only read existing recovery checkpoints; they never
create, replace, clear or weaken them. Ordinary restoration remains their sole
owner. Healing does not alter provider selection or playback detection, does
not run for healthy state, and does not replace or duplicate the intentional
Nuvio next-episode HDMI reconnect.

The local status document contains only concise user-facing display modes,
audio/receiver names and relevant AVR state. It excludes stream URLs, device
IDs, receiver addresses, credentials and raw adapter errors. The local API is
served only through Orion's loopback server with `Cache-Control: no-store`.
Correction outcomes use fixed plain-language messages, so raw control errors
and hardware identifiers cannot enter the document.
