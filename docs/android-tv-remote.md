# Android TV monitoring

## Status

**Implemented and live-tested, awaiting Richard's own live check and
go-ahead before merging.** This is read-only monitoring, not active control.
Richard originally asked for active power control (see "Design decision" and
the sections below for that now-superseded plan and research). After
live-testing pairing and a `SLEEP` command against his real TV (2026-09-23,
see "Live test results"), he decided against active control: `SLEEP` didn't
visibly turn the screen off, and he doesn't want power control badly enough
to chase that further right now. His instruction: "let's just set it up the
same way as the LG for now" - i.e. build this the same read-only way
`app/televisions/lg_webos.py` monitors the LG TV, with no `set_power`/control
path wired up.

Richard separately asked for the pairing code entry to be a real part of
Setup rather than a one-off terminal command (see "Pairing UX decision"
below), since the Android TV Remote protocol needs a typed code where LG's
pairing is a single on-screen approval. `app/televisions/android_tv.py`,
`app/televisions/manager.py`, and the Setup route/page were built and
live-tested against Richard's real TV - see "Implementation" and "Live test
results" below.

The design-decision and protocol-research sections below are kept for
context (the library and pairing flow are still exactly what gets used, just
for `status()` only).

## Live test results (2026-09-23)

Prototyped against Richard's real TV (TCL "Smart TV Pro", Android TV OS,
`192.168.1.185`) using a throwaway script driving `androidtvremote2` v0.3.2
directly (not part of the Orion app).

- **Pairing works**, using the same on-screen-code flow described below, but
  the on-screen pairing code is time-sensitive and tied to Richard staying on
  that TV screen - stepping away to reach a keyboard cost him the first
  attempt (`ConnectionClosed: Connection has been lost`), and the second
  attempt succeeded. This is a real UX constraint worth designing Setup's
  pairing screen around: whatever asks the user to type the code needs to be
  reachable without leaving the TV's field of view, or needs to accept the
  code within a short window. The existing LG pairing flow likely has the
  same constraint already, since it also shows an on-screen code, so this is
  not a new problem Setup has to solve for the first time - but confirm the
  timing budget instead of assuming it's identical.
- Pairing happened while the TV was already on (`is_on: True` both before and
  after) - pairing itself did not need to wake it in this case, unlike what
  the library's own demo script warns ("this will turn on the Android TV").
- **`SLEEP` did not visibly turn the screen off.** The script reported
  `Sent. is_on is now True` - note `is_on` only updates from a
  `remote_start` push from the device, so this log line does not by itself
  prove the command had no effect, but Richard was watching the actual
  screen and it did not turn off. Not re-tested with `WAKEUP` or the plain
  `POWER` toggle, since the decision was made to drop active control before
  further live testing.

**Second pass (same day): the real `app/televisions/android_tv.py`
adapter**, not the throwaway script, tested against the same TV using the
credentials from the pairing test above:

- `AndroidTVTelevision.status()` correctly reported `model: "Smart TV Pro"`
  and `power: "on"`, matching ground truth (the TV was on at the time).
  `capabilities.control` was `False` as expected.
- `foreground_app` came back `null` rather than the actual foreground app.
  `current_app` in the underlying library is only populated by a
  `remote_ime_key_inject` push from the device, which doesn't necessarily
  arrive within a single `async_connect()` call the way `remote_start` does
  - the status check may need to wait slightly longer or trigger IME
    explicitly to reliably capture it. Not a blocker (LG's foreground-app
    read isn't guaranteed either, and Setup already treats this as
    best-effort), but worth knowing this field is often empty on this
    hardware rather than assuming something is broken.
- The two-step Setup pairing flow (`start_pairing()`/`finish_pairing()`,
  wired through new Setup routes and a conditional code-entry field) was
  exercised with a fake device in `tests/test_android_tv_television.py` and
  `tests/test_television_routes.py`, but **not yet re-tested against the
  real TV through the actual Setup web page** - the live pairing test above
  used the standalone script's own pairing call, not the new two-step
  adapter methods. Richard's own live check (see "Status" at the top) should
  include pairing through Setup itself, not just the status read.

## Design decision (superseded by the scope change above - kept for context)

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

Concretely, next implementation steps **as originally planned before the
scope change** (superseded - see "Current plan" near the bottom of this
document for what's actually being built):

1. ~~Add non-abstract `set_power(self, on: bool)` to `TelevisionAdapter`~~ -
   dropped, no control method being added.
2. New `app/televisions/android_tv.py` adapter implementing `status()` and
   `pair()` only, against the Android TV Remote protocol v2, with
   `CAPABILITIES.control` staying `False` - same shape as this step
   originally, minus `set_power()`.
3. Register it in `TelevisionManager.ADAPTERS` alongside LG. (Unchanged.)
4. ~~Add an off-by-default `television_power_control` checkbox to Setup~~ -
   dropped, no control checkbox needed since there's no control method.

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

## Pairing UX decision (2026-09-23)

LG's pairing is a single on-screen Yes/No approval - `pair()` is one call,
no typing. The Android TV Remote protocol needs a human to read a 6-digit
code off the TV and type it in, which doesn't fit that one-shot shape.
Asked Richard whether to build a real two-step "start pairing, then enter
the code" flow into Setup, or have him link the TV once via a one-off
command outside the app (closer to "the same way as LG" literally, less new
code). He chose the in-Setup flow. That's what got built - see
"Implementation" below for how the two-step handshake stays alive across
the two separate HTTP requests that a web form needs for this.

## Implementation

Built as planned, with the two-step pairing addition above:

1. `TelevisionAdapter` (`app/televisions/base.py`) gained a
   `PAIRING_REQUIRES_CODE` class flag (`False` by default, so LG needed no
   changes) and non-abstract `start_pairing()`/`finish_pairing(code)`/
   `cancel_pairing()` methods that raise by default - same "optional
   capability, raises unless overridden" pattern `ReceiverAdapter` already
   established, just without a `set_power()` for this adapter since
   `control` stays `False`.
2. `app/televisions/android_tv.py`'s `AndroidTVTelevision`:
   - `status(client_key)` parses the stored `{"cert": ..., "key": ...}` JSON,
     writes both PEM blocks to temp files, runs `androidtvremote2`'s async
     `async_connect()` via `asyncio.run(...)`, reads `is_on`/`device_info`/
     `current_app`, disconnects, and always deletes the temp files
     afterward - no key material left on disk between requests.
   - `pair()` is intentionally unusable (raises `TelevisionPairingError`
     pointing at the two-step methods) - `TelevisionManager` never calls it
     for this adapter, since `PAIRING_REQUIRES_CODE` is `True`.
   - `start_pairing()`/`finish_pairing(code)` run the real handshake
     (`async_get_name_and_mac`, `async_start_pairing`, then a wait, then
     `async_finish_pairing`) on a background thread with its own event loop,
     bridged to the calling (Flask request) thread via two `queue.Queue`s -
     one carries the typed code in, the other carries the outcome back. The
     background thread self-terminates via `queue.get(timeout=...)` if
     nobody ever finishes pairing, so an abandoned attempt doesn't leak a
     thread forever. `TelevisionManager.start_pairing()` cancels any prior
     in-progress attempt before starting a new one, for the same reason.
   - `CAPABILITIES` sets `control=False`.
3. `SecureSettingsStore` gained `ANDROID_TV_CLIENT_CREDENTIALS`, storing the
   cert/key pair as one JSON string (each PEM block pattern-checked) rather
   than the single-token shape `LG_WEBOS_CLIENT_KEY` uses - a deliberate
   choice over materializing persistent PEM files on disk (see the original
   "certificate storage shape" question this resolves).
4. `TelevisionManager` no longer hardcodes `LG_WEBOS_CLIENT_KEY` - it reads
   `adapter.SECURE_SETTINGS_KEY`, so each adapter owns its own storage key.
   Gained `pairing_requires_code()`, `start_pairing()`, `finish_pairing()`,
   and `cancel_pairing()`, routing to the in-progress adapter instance it
   holds between the two HTTP requests.
5. Two Setup routes in `app/api/routes.py`: the existing
   `/setup/television/pair` now branches on `pairing_requires_code()` -
   unchanged one-shot behavior for LG, or `start_pairing()` plus a redirect
   carrying a new `pairing_code` status for Android TV. A new
   `/setup/television/pair/code` route finishes pairing and cancels the
   attempt (freeing the background thread) if the code is rejected.
6. `setup.html` shows a code-entry field and "Finish pairing" button only
   when `television_pairing_code_pending` is set (derived from the
   `pairing_code` status), inside the same form LG's pairing button already
   lives in.
7. Tests: `tests/test_android_tv_television.py` (mirrors
   `test_lg_television.py`'s style, with a fake `AndroidTVRemote` swapped in
   at the module level since the real library has no dependency-injection
   point for its network layer), plus new cases in
   `tests/test_television_routes.py` (the two-step HTTP flow) and
   `tests/test_secure_settings.py` (the new credentials key's validation).
   Added to `.github/workflows/windows-tests.yml`'s regression list.

Dropped from the original active-control plan: `set_power()`, the
`TelevisionControlError` exception, and the Setup power-control checkbox -
see "Design decision" above for why they were planned and "Live test
results" for why they were dropped.

## Handoff

- Branch: `claude/android-tv-remote-control`
- Baseline: `18dbd0c` (`main`, same baseline the MPC-BE work started from;
  PR #131/MPC-BE is still open, not merged, so this branch does not include
  it)
- Research consulted: cloned `tronikos/androidtvremote2` v0.3.2 and read its
  actual source - see "What the library's real source shows" above.
- Live tests against Richard's real TCL "Smart TV Pro" at `192.168.1.185`
  (2026-09-23, see "Live test results" above for detail):
  - Pairing and a `SLEEP` command, via a throwaway script - confirmed the
    protocol works on his hardware and that `SLEEP` doesn't visibly turn
    the screen off (why active control was dropped).
  - The real `AndroidTVTelevision.status()` - confirmed correct `model` and
    `power`, with `foreground_app` coming back empty (a real but non-blocking
    gap, noted above).
  - **Not yet live-tested: pairing through the actual Setup web page** (the
    new two-step `start_pairing()`/`finish_pairing()` flow, exercised so far
    only against a fake device in the automated tests). This is the one
    piece of what's shipping on this branch that hasn't been proven against
    real hardware, and should be the first thing Richard tries.
- Automated tests: `tests/test_android_tv_television.py` (new),
  `tests/test_television_routes.py` and `tests/test_secure_settings.py`
  (both extended), added to `.github/workflows/windows-tests.yml`. Full
  local regression suite (100 tests) passes.
- Working tree: implementation complete, not yet pushed as of writing this
  line - see the commit history for what landed.
- Remaining risks / open questions:
  1. ~~Confirm with Richard why the LG integration is explicitly read-only~~
     - resolved 2026-09-23, see "Design decision" above.
  2. ~~Read `tronikos/androidtvremote2`'s actual source~~ - resolved
     2026-09-23, see "What the library's real source shows" above.
  3. ~~Decide whether to build active power control~~ - resolved 2026-09-23:
     no, read-only only. See "Live test results" above.
  4. ~~Decide the pairing UX (in-Setup two-step vs. one-off command)~~ -
     resolved 2026-09-23, see "Pairing UX decision" above: built into Setup.
  5. Live-test pairing through Setup itself against Richard's real TV (see
     above) before merging.
  6. `foreground_app` often comes back empty on this hardware (see "Live
     test results") - not a blocker, but worth deciding whether to leave it
     as best-effort (matches LG's own foreground-app read, which isn't
     guaranteed either) or to investigate the IME timing further, if it
     turns out to matter to Richard once he's using it.
- Next concrete action: open the PR, wait for CI, then Richard live-tests
  pairing through Setup and gives the go-ahead to merge - per standing
  project rules, this branch does not get merged on CI passing alone.
