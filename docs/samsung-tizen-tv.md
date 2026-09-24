# Samsung Tizen TV

## Status

Implemented, passing the full Windows safe regression suite locally
(`test_samsung_tizen_television.py`, plus the existing `test_lg_television.py`,
`test_android_tv_television.py`, `test_television_routes.py`,
`test_secure_settings.py`, `test_setup_page.py`, `test_setup_profile.py`
and `test_first_run_wizard.py`, all re-run to confirm zero regression - the
whole `TelevisionAdapter`/`TelevisionManager` architecture is generic, so
registering this adapter needed no route or template changes at all).
**Not yet live-tested against a real television.** Richard has a Samsung
QN70H connected; this document will be updated with real results once that
test happens.

Read-only monitoring only (power state and model), matching the posture LG
and Android TV both settled on. Everything below was built from reading the
real, open-source `samsung-tv-ws-api` project
(`xchwarze/samsung-tv-ws-api` on GitHub) and corroborating community
references (Home Assistant's own `samsungtv` integration, several
independent client implementations), not assumption - this protocol is
unofficial and reverse-engineered by the community; Samsung publishes no
spec for it.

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
  Once a token is known, later connections add `&token=<token>` to the same
  URL and skip the prompt.
- **Status**: this is the real, material difference from LG. LG's webOS
  exposes rich `ssap://` query endpoints (power state, foreground app,
  picture mode, system info) over the same authenticated WebSocket channel.
  Samsung's remote-control channel has **no equivalent status query at
  all** - it is built for sending remote-control key presses and app
  launches, not for reading anything back. The practical, community-proven
  substitute is a plain, unauthenticated HTTP GET to
  `http://<tv>:8001/api/v2/`, which returns a JSON blob including
  `device.modelName` (a real model code, e.g. `UE40HU6900`-style) and
  `device.name` (the TV's own friendly name) when the TV is reachable.

## Why "unreachable" means something different here than for LG

LG's webOS TVs stay reachable on the network in their own standby/quick-start
mode, so the LG adapter treats an unreachable connection as a genuine
monitoring failure (`TelevisionUnavailableError`) - if it can't reach the
TV, something is actually wrong (wrong address, TV unplugged, network
issue).

Samsung TVs generally do not work this way: a fully powered-off Samsung TV
typically drops off the network entirely, so the same "can't reach it"
signal is the **expected, normal off state**, not an error. This adapter's
`status()` reflects that: an unreachable info endpoint returns
`TelevisionStatus(power="off", available=True, ...)`, not an exception - the
adapter itself is working correctly; the TV is simply off (as far as it can
tell).

**The real limitation this creates, stated plainly rather than hidden:**
"unreachable" cannot be told apart from "the configured address is simply
wrong" (a typo, a DHCP lease change, the TV moved to a different network).
Both look identical from this adapter's point of view - a genuinely wrong
address will be silently reported as "the TV is off" forever, not flagged as
a configuration problem. This is a known, accepted tradeoff of using
reachability as the power signal, not a bug to fix later; a future
improvement (if it ever matters) could cross-check against ARP/mDNS
presence on the LAN, but that's out of scope here.

## What Orion reads

- Power state (`on` when the info endpoint answers, `off` when it doesn't -
  see above for what "off" actually means here)
- Model information (`device.modelName`, falling back to `device.name`)

**What it does not and cannot read:** foreground app/input (no API surface
for this at all, unlike LG), picture mode (same), anything requiring the
authenticated remote-control channel beyond the pairing handshake itself
(this adapter never sends a single remote-control key press or app-launch
command - genuinely read-only, not just read-only by choice).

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
- `tests/test_samsung_tizen_television.py` (new) - pairing (success,
  denial, a malformed/unexpected token, unrelated events correctly
  ignored while waiting for the real connect event), status while
  unpaired, status while reachable (on + model), status while unreachable
  (off, not an error), a non-200 REST response, and host-address
  restriction - mirroring `test_lg_television.py`'s and
  `test_android_tv_television.py`'s existing coverage shape.
- `.github/workflows/windows-tests.yml` - new test file registered.

## Live-test gate

Before calling Samsung Tizen support complete:

1. Pair against the real QN70H from Setup - confirm the on-screen prompt
   appears, approving it completes pairing, and the token is saved.
2. Confirm `status()` reports `power: "on"` and the real model while the TV
   is genuinely on.
3. Turn the TV off and confirm `status()` reports `power: "off"` within a
   reasonable time, and that this doesn't get treated as a monitoring
   error anywhere in Setup/Diagnostics.
4. Confirm denying the on-screen prompt (or letting it time out) is
   reported as a real pairing failure, not silently treated as success.
5. Confirm re-pairing (token already saved, TV re-approached with
   `&token=` in the URL) does not re-trigger the on-screen prompt.

None of this has been exercised on real hardware yet.
