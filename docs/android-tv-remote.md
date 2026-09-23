# Android TV active control (power)

## Status

**Design decided, implementation starting.** Richard asked for StreamGaffer to
actively control his Android TV (not just monitor it) and confirmed his real
setup below. The design question below has been resolved - see "Design
decision" - so this is no longer blocking implementation.

## Design decision

Asked Richard directly (2026-09-23) why the LG integration was made
read-only. His answer: he doesn't remember and it doesn't matter now - decide
based on what fits the codebase. Asked him to also pick between the two
architecture options below; he deferred that too ("pick whichever fits
better").

Decision: **Android TV control extends `TelevisionAdapter`**, not a
receiver-style separate module. Reasoning, from reading the actual code
(not just the docs) before deciding:

- `app/televisions/models.py`'s `TelevisionCapabilities` dataclass already
  has a `control: bool = False` field, unused by the LG adapter (which
  always sets it `False`) but clearly anticipating a control-capable
  adapter arriving later. That is a stronger signal than the docs, which
  only describe the LG adapter's own limits.
- `app/receivers/base.py`'s `ReceiverAdapter` already shows the exact
  pattern needed to add optional control to an ABC without breaking
  existing adapters: `status()` stays `@abstractmethod`, and `set_power()` /
  `select_input()` / `set_muted()` are ordinary (non-abstract) methods that
  raise a `*ControlError` by default. Adding an equivalent non-abstract
  `set_power()` to `TelevisionAdapter` costs the LG adapter nothing - it
  inherits the "not supported" behavior automatically, no LG code changes
  needed, and its read-only contract stays intact and enforced by default
  rather than by convention.
- The Android TV *is* conceptually a television with its own pairing UX
  (mDNS discovery, on-screen code, remembered client cert) that closely
  mirrors the LG pairing flow already built in `TelevisionManager.pair()` -
  same shape of problem, same module makes more sense than inventing a
  parallel one.

Still following the receiver module's safety precedent though: control
should be **off by default with an explicit Setup toggle**, the same as
`receiver_power_control` in `app/setup_profile.py`'s `_display`/`_media`
validation, gated on the adapter's own `CAPABILITIES.control` flag (see how
`_media` already zeroes out `receiver_power_control` when
`adapter_capabilities.power` is `False` - the television side should gate
the same way off `TelevisionCapabilities.control`).

Concretely, next implementation steps:

1. Add non-abstract `set_power(self, on: bool)` to `TelevisionAdapter`
   (`app/televisions/base.py`) raising a new `TelevisionControlError` by
   default, parallel to `ReceiverControlError`.
2. New `app/televisions/android_tv.py` adapter implementing `status()`,
   `pair()`, and `set_power()` against the Android TV Remote protocol v2,
   with `CAPABILITIES.control = True`.
3. Register it in `TelevisionManager.ADAPTERS` alongside LG.
4. Add an off-by-default `television_power_control` checkbox to Setup,
   validated in `app/setup_profile.py`, gated on `CAPABILITIES.control`
   exactly like the receiver checkboxes are gated on the receiver's own
   capability flags.

## Why this needed its own research and its own design decision (historical)

This section is kept for context on why the question was raised at all;
see "Design decision" above for the resolution.

## Richard's confirmed setup

- The PC's HDMI output goes into the **Denon AVR-X1700H** receiver, not
  directly into the television. The Denon already has an active adapter
  (`denon_marantz`) in `app/receivers/` with real power/input/mute control -
  see `app/receivers/manager.py`'s `ReceiverManager.capabilities()`.
- The television is a **smart TV where Android TV OS is the set's own
  firmware** - there is no separate streaming box/puck. One HDMI cable runs
  from the Denon to the TV.
- Because of that signal chain, **HDMI input switching on the TV is very
  likely not needed** - the TV only has the one active source (the Denon),
  and the Denon side is already StreamGaffer's job. Confirm this assumption
  live rather than building input-switching speculatively; do not treat it as
  settled just because it's written here.
- What's actually wanted: turning the **television itself** on/off (and
  possibly waking it from standby) as part of a cinema session, the same
  active-control idea the Denon adapter already provides for the receiver,
  now extended to the display.

## Why this needs its own research and its own design decision

`docs/televisions.md` (the existing LG webOS integration) is explicit and
deliberate about scope:

> The network adapter contains no television control methods and refuses any
> request outside those four status endpoints. Orion does not turn the TV on
> or off, change inputs, open apps, adjust volume or write picture settings.

`app/televisions/base.py`'s `TelevisionAdapter` ABC only defines `status()`
and `pair()` - there is no control method to implement against. This was a
deliberate boundary (see the phrasing above), not an oversight, and nothing
in the current codebase or docs explains *why* it was drawn there beyond the
lines quoted - worth asking Richard directly before assuming it was purely
about the LG-specific API's own limits vs. a general policy about StreamGaffer
not touching TV power state at all. Whichever it was, active TV control is new
scope, not a natural extension, and deserves an explicit decision on:

1. Does an Android TV adapter get a genuinely new "control" capability on
   `TelevisionAdapter` (a new abstract method, e.g. `set_power(on: bool)`),
   kept separate from `status()`/`pair()` so the LG adapter's read-only
   contract is untouched and unbroken by the ABC change? Almost certainly
   yes - but confirm before writing code that touches the shared base class.
2. Or does this belong closer to how `ReceiverManager` already models active
   control (power/input/mute capabilities, an explicit opt-in switch in
   Setup, off by default) rather than folding into the television module at
   all? The receiver pattern is the closer precedent for "StreamGaffer
   actively changes real hardware state," and is worth reading first:
   `app/receivers/manager.py`, `app/receivers/base.py`, and how Setup exposes
   `receiver_power_control` as an explicit, off-by-default checkbox
   (`app/setup_profile.py`'s `_media()`).

## What the Android TV Remote protocol offers (researched, not assumed)

Google's real remote-control protocol is **Android TV Remote protocol v2** -
the same protocol the official Google TV / Android TV Remote mobile app uses.
It does **not** need ADB or Developer Options enabled; it only needs the
"Android TV Remote Service" that ships pre-installed on Android TV devices.

- **Discovery:** mDNS/Bonjour service type `_androidtvremote2._tcp.local.`.
- **Pairing:** TLS mutual-auth handshake on **port 6467**. The client
  presents a self-signed certificate; the TV shows a 6-character code on
  screen that the user types once into the pairing client - the same UX
  shape StreamGaffer's existing LG pairing flow already uses. The TV then
  remembers that client certificate going forward - no password is stored
  by StreamGaffer beyond the cert/key pair itself.
- **Remote session:** a second TLS connection on **port 6466**, once paired,
  carries length-prefixed protobuf messages (one-byte length prefix + the
  protobuf message) for sending key-code commands.
- **Confirmed available command:** `POWER` is a real, named key code in the
  common command set. It behaves like a physical remote's power button - not
  yet confirmed live whether it's a toggle only, or whether the protocol
  distinguishes "turn on" from "turn off"/standby. This needs a live check,
  the same way MPC-BE's idle-state assumption needed a live check before
  being trusted.
- **Not confirmed:** any HDMI-input-switching key code in the common set
  (`TvKeys.txt` in the reference library below lists `POWER`, `HOME`,
  `BACK`, volume, media transport, numeric/navigation and TV/channel keys,
  but nothing named `TV_INPUT` or `HDMI`). Given Richard's setup (one HDMI
  cable from the Denon, no other source), this is very likely a non-issue
  rather than a real gap - but do not build for it either way without
  confirming.

**Recommended library, not a from-scratch protocol implementation:**
[`androidtvremote2`](https://github.com/tronikos/androidtvremote2) (PyPI) is
a maintained Python implementation of exactly this protocol, written by the
same author whose integration Home Assistant ships officially for Android TV
control. Unlike MPC-HC/MPC-BE/VLC (custom local web protocols with no
trustworthy existing Python client), a real, widely-relied-on library already
exists here - reuse it for the TLS/protobuf/pairing plumbing rather than
reimplementing that by hand.

## What the library's real source shows (read, not just the README)

Cloned `tronikos/androidtvremote2` (v0.3.2) and read the actual
implementation - `androidtv_remote.py`, `pairing.py`, `remote.py`, `base.py`,
`exceptions.py`, `model.py`, and `remotemessage.proto` - not just the README
and `TvKeys.txt` the earlier research pass used. Three things that change the
implementation plan:

1. **The `POWER` toggle-vs-distinct-state question is answered.**
   `remotemessage.proto` defines `KEYCODE_SLEEP` (223) and `KEYCODE_WAKEUP`
   (224) separately from `KEYCODE_POWER` (26), with explicit comments:
   `KEYCODE_SLEEP` "has no effect if the device is already asleep" and
   `KEYCODE_WAKEUP` "has no effect if the device is already awake" - i.e.
   idempotent, unlike the plain toggle `KEYCODE_POWER`. `set_power(on: bool)`
   should send `KEYCODE_WAKEUP` for on and `KEYCODE_SLEEP` for off, not the
   ambiguous toggle key. Still needs a live check for whether the TV actually
   implements these two meaningfully versus just acting like `POWER` - some
   devices only honor the toggle - and whether either can wake the panel from
   a genuinely hard-off state rather than just network standby (the known,
   protocol-general limitation flagged in the original research still
   applies and needs its own live check regardless of which key is used).

2. **The library is fully `asyncio`-based**, not a synchronous socket client
   like `websocket-client` (which the LG adapter uses). `AndroidTVRemote`
   requires a running event loop for its whole lifecycle - pairing and the
   remote session are both `asyncio.Protocol` subclasses driven by
   `asyncio.Future`s and a background idle-disconnect task, not simple
   blocking `send`/`recv` calls. To fit Orion's synchronous adapter pattern
   (`TelevisionAdapter.status()`/`.pair()` are plain sync methods, called
   from Flask's sync request handlers), the new adapter needs to wrap each
   call in its own `asyncio.run(...)`, opening a connection, doing the one
   thing it needs, and tearing the loop down again - there's no ambient loop
   to reuse in Orion's request-handling threads, so this is safe, just
   different in shape from the LG adapter's plain socket code.

3. **The client certificate and key are files on disk, not an in-memory
   blob.** `AndroidTVRemote.__init__` takes `certfile`/`keyfile` paths and
   `async_generate_cert_if_missing()` writes a self-signed PEM cert/key pair
   to those paths if they don't exist yet; the pairing handshake and every
   later connection read from those files. `SecureSettingsStore` (used for
   the LG client key) stores a single encrypted string, not a pair of PEM
   files, so this needs an explicit choice: store the PEM contents as two
   encrypted strings and materialize them to a temp file per call (matches
   `SecureSettingsStore`'s existing model, costs a small amount of temp-file
   plumbing per connection), or keep the PEM files themselves under Orion's
   local `data/` directory the way the library expects natively (matches the
   library's own model, but is a new storage shape for Orion to protect and
   clean up). Pick this before writing `android_tv.py`, not while writing it.

Also confirmed from the demo script (`src/demo.py`): the CLI's own pairing
flow prompts "this will turn on the Android TV" before starting pairing -
i.e. even starting a fresh pairing handshake appears to wake the display,
which is useful context for what to expect live. Runtime dependencies are
just `aiofiles`, `cryptography`, and `protobuf` (`zeroconf` is a demo-only
extra for the CLI's mDNS scan; Richard will enter the TV's IP directly, the
same as the LG flow, so mDNS discovery isn't needed).

## What Richard already knows and approved

He confirmed: the Android TV is the smart TV itself (not a separate box), the
PC's video path runs PC → Denon X1700H → TV, and he wants active control
(starting with power), not just the existing read-only monitoring. He was
asked (2026-09-23) about the read-only-by-design boundary and the
architecture choice; he deferred both to implementer judgment - see "Design
decision" above for what was decided and why.

## Handoff

- Branch: `claude/android-tv-remote-control`
- Baseline: `18dbd0c` (`main`, same baseline the MPC-BE work started from;
  PR #131/MPC-BE is still open, not merged, so this branch does not include
  it)
- Research consulted: cloned `tronikos/androidtvremote2` v0.3.2 and read its
  actual source (`androidtv_remote.py`, `pairing.py`, `remote.py`, `base.py`,
  `exceptions.py`, `model.py`, `remotemessage.proto`, `demo.py`) - see "What
  the library's real source shows" above for what changed versus the
  earlier README-only pass. No live Android TV has been tested against yet
  this session.
- Automated tests: none written yet.
- Live test: not started.
- Working tree: clean, no implementation files created yet as of this
  handoff - this commit is the research doc only.
- Remaining risks / open questions for the next session, in priority order:
  1. ~~Confirm with Richard why the LG integration is explicitly read-only~~
     - resolved 2026-09-23, see "Design decision" above.
  2. ~~Read `tronikos/androidtvremote2`'s actual source~~ - resolved
     2026-09-23, see "What the library's real source shows" above.
  3. Confirm live whether `KEYCODE_WAKEUP`/`KEYCODE_SLEEP` behave as
     documented (idempotent) versus just acting like the `POWER` toggle on
     this specific TV, and whether the TV can be woken from a fully-off
     state at all over this protocol (many Android TV sets only respond
     once already in a low-power "quick start"/standby state, not from a
     hard power-off - this is a real, common limitation of TV network-remote
     protocols generally, not specific to this library, and needs live
     confirmation either way).
  4. Confirm HDMI input switching is genuinely unnecessary for Richard's
     setup (one Denon HDMI feed) rather than assuming it from this doc.
  5. Decide the certificate storage shape (PEM strings in
     `SecureSettingsStore` materialized to a temp file per call, vs. PEM
     files kept directly under `data/`) - see point 3 under "What the
     library's real source shows" - before writing `android_tv.py`.
- Next concrete action: prototype pairing + a single power command against
  Richard's real TV before building the full StreamGaffer integration around
  it - confirm the protocol works for his actual hardware first, the same
  order MPC-BE's research-before-build approach followed.
