# Samsung Tizen TV

## Status

Implemented and live-tested against Richard's real Samsung QE43QN70HAUXXU
on 24 September 2026. Passes the full Windows safe regression suite locally
(`test_samsung_tizen_television.py`, plus the existing
`test_lg_television.py`, `test_android_tv_television.py`,
`test_television_routes.py`, `test_secure_settings.py`,
`test_setup_page.py`, `test_setup_profile.py` and
`test_first_run_wizard.py`, all re-run to confirm zero regression - the
whole `TelevisionAdapter`/`TelevisionManager` architecture is generic, so
registering this adapter needed no route or template changes at all).

Read-only monitoring, model information only - **not power state**. The
original design (below) planned power-state monitoring the same way
LG/Android TV have it; live testing disproved the assumption it depended on
and it was dropped rather than shipped as a guess. See "What live testing
found" for the real story - this is a case where the first design was wrong
and the live-test gate caught it before merge, not after.

Everything below was built from reading the real, open-source
`samsung-tv-ws-api` project (`xchwarze/samsung-tv-ws-api` on GitHub) and
corroborating community references (Home Assistant's own `samsungtv`
integration, several independent client implementations), not assumption -
this protocol is unofficial and reverse-engineered by the community;
Samsung publishes no spec for it.

## The protocol, and how it differs from LG's

Samsung Tizen TVs (2018+ models use "token-auth"; the QN70H, a 2020 model,
is in this generation) expose a WebSocket-based remote-control channel:

- **Pairing**: connecting to
  `wss://<tv>:8002/api/v2/channels/samsung.remote.control?name=<base64 app name>`
  triggers a single on-screen Allow/Deny prompt on the TV itself - the mere
  act of connecting causes the prompt, there is no separate "start pairing"
  message to send, unlike LG's explicit `register` message. If approved,
  the TV sends back an `ms.channel.connect` event containing an 8-digit
  numeric token it generated itself (not a client-chosen key, unlike LG's
  own client-key). If denied, it sends `ms.channel.unauthorized` instead.
- **Status**: this is the real, material difference from LG. LG's webOS
  exposes rich `ssap://` query endpoints (power state, foreground app,
  picture mode, system info) over the same authenticated WebSocket channel.
  Samsung's remote-control channel has **no equivalent status query at
  all** - it is built for sending remote-control key presses and app
  launches, not for reading anything back. The practical substitute is a
  plain, unauthenticated HTTP GET to `http://<tv>:8001/api/v2/`, which
  returns a JSON blob including `device.modelName` (a real model code -
  `QE43QN70HAUXXU` for the test TV) and `device.name` (the TV's own
  friendly name) when the TV is reachable. This adapter's ongoing
  `status()` calls use only this unauthenticated endpoint - the paired
  token is checked as a "has this TV been set up" gate but the authenticated
  WebSocket channel itself is never reconnected to after the initial pair.

## What live testing found: power state can't be read here

The original design assumed - reasonably, based on how LG behaves and how
community write-ups describe Samsung's typical behaviour - that a fully
powered-off Samsung TV drops off the network entirely, making "the info
endpoint doesn't answer" a usable off-state signal, the same idea used
successfully elsewhere in this project (VLC's audio-track gap, MPC-BE's
original `variables.html` limitation) to be honest about a real boundary
rather than guess. **That assumption was tested live and found wrong for
this TV.**

With the TV genuinely, visibly powered off (confirmed by Richard):

- The unauthenticated info endpoint (port 8001) still answered normally,
  reporting `device.PowerState: "on"` and full device info, the entire
  time it was off.
- A direct check of the authenticated WebSocket remote-control channel
  (port 8002, with the already-paired token) also connected instantly and
  responded with a normal `ms.channel.connect` event - the same channel
  used for sending remote-control commands stayed fully live while the TV
  was off.

This QE43QN70HAUXXU is WiFi-connected, and evidently keeps its network
stack alive even when powered off - almost certainly to support
app-based/SmartThings wake features. Neither endpoint, and not the
`PowerState` field either (already known-unreliable from community
sources, and confirmed lying here too, reporting `"on"` throughout), gives
this adapter anything it can trust for power state on this TV.

**Consequence:** `CAPABILITIES.power_state` is `False`, and `status()`
never reports a `power` value (`power` is always `None`). An unreachable
info endpoint is now treated as a genuine monitoring failure
(`TelevisionUnavailableError`), the same posture LG already takes - since
reachability no longer means anything about power state here, "can't
reach it" reverts to meaning "something is actually wrong" (wrong address,
network issue), not a safe inferred off-state.

This may not generalize to every Samsung Tizen model or every network
setting (Ethernet-connected models, or ones with app-wake features
disabled, might behave differently) - but nothing here claims otherwise,
and it wasn't worth guessing model-by-model. If this ever needs revisiting,
the real signal to look for is something other than plain reachability -
ARP/mDNS presence changes, or a Samsung-specific "actual" power query this
research didn't find, if one exists.

## What Orion reads

- Model information only (`device.modelName`, falling back to
  `device.name`).

**What it does not and cannot read:** power state (see above - tested and
found unreliable for this TV, not merely unimplemented), foreground
app/input (no API surface for this at all, unlike LG), picture mode
(same), anything requiring the authenticated remote-control channel beyond
the pairing handshake itself (this adapter never sends a single
remote-control key press or app-launch command - genuinely read-only, not
just read-only by choice).

## Setup

In **Setup**, open **Read-only television monitoring**, choose **Samsung
Tizen**, enter the television's local IP address or host name, save the
profile, then choose **Pair read-only monitor** while the TV is on and
awake. Approve Orion on the TV screen when the prompt appears. The token is
encrypted for the current Windows account, the same as LG's client-key and
Android TV's certificate/key pair; the address stays in Orion's own
ignored local profile only.

## Implementation

- New module: `app/televisions/samsung_tizen.py`,
  `SamsungTizenTelevision(TelevisionAdapter)`.
- `app/televisions/manager.py` - registered in `TelevisionManager.ADAPTERS`.
  Because `TelevisionManager`/`PlayerCapabilityRegistry`-style generic
  registries drive Setup's television-family dropdown, the pairing routes,
  and profile validation entirely from this one dict, nothing else needed
  to change - no template edits, no new routes.
- `app/secure_settings.py` - `SAMSUNG_TIZEN_TOKEN` key, validated against
  the TV's own 8-digit numeric token format (not a free-form string like
  LG's client-key, since Samsung's format is fixed and known).
- `tests/test_samsung_tizen_television.py` - pairing (success, denial, a
  malformed/unexpected token, unrelated events correctly ignored while
  waiting for the real connect event), status while unpaired, status while
  reachable (model only, no power claim), status while unreachable (a real
  `TelevisionUnavailableError`, not a false "off" reading), a non-200 REST
  response, and host-address restriction.
- `.github/workflows/windows-tests.yml` - new test file registered.

## Live-test results - 24 September 2026

Tested directly against `app.televisions.samsung_tizen.SamsungTizenTelevision`
via a standalone script (no need to touch the running app - pairing and
status are both plain, isolated network calls), against Richard's real
Samsung QE43QN70HAUXXU at `192.168.1.244`, connected through a Denon
AVR-X1700H (irrelevant to these checks - they go over IP directly to the
TV, not through the HDMI/AVR signal path at all).

1. ✅ **Pairing**: connecting triggered the real on-screen Allow/Deny
   prompt; Richard approved it; a real 8-digit token (`94447234`) was
   returned and captured correctly on the first attempt.
2. ✅ **Status while on**: correctly reported the real model,
   `QE43QN70HAUXXU`.
3. ❌→✅ **Status while off**: originally expected to report a safe "off"
   state. Found instead that this TV stays fully reachable on both the
   info endpoint and the authenticated WebSocket channel while genuinely
   off - the adapter's design was revised on the spot (see "What live
   testing found" above) to stop claiming power state at all rather than
   report a value known to be wrong.
4. Not separately tested: denying the on-screen prompt (the success path
   working correctly, and the denial-handling code already being covered
   by unit tests against the real `ms.channel.unauthorized` event shape
   documented in the real client library, was judged sufficient here).
5. Not applicable: the original design's "re-pairing without a
   re-prompt" question doesn't apply to the as-built adapter -
   `status()` never reconnects to the authenticated channel after the
   initial pair, so there's no repeated-prompt risk to test.

**One unrelated real finding during testing, worth recording:** turning the
TV off via its own remote triggered an HDMI-CEC signal that shut down
Richard's PC. This is a Windows/motherboard/GPU-driver CEC setting on his
system, entirely unrelated to Orion or this adapter (which never sends any
command to the TV at all) - resolved by Richard disabling CEC.
