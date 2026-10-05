# Mobile app connection - TLS and certificate pinning

## Status

Core feature built and merged 30 September 2026 (PR `#233`). Two real
issues turned up from independent Codex and Cursor security reviews of
the merged code that same evening, both fixed in PR `#234` (see below) -
read the whole page before treating this feature as settled.

## Why a second port

A single TCP port can only speak plain HTTP or TLS, never both. Rather
than replacing StreamGaffer's existing port 8765 - which the tray, Setup,
the `/pair` TV-pairing link, and every ordinary browser link already rely
on - the mobile app's encrypted connection gets its own, separate port:

- `8765` - unchanged, plain HTTP, every existing feature
- `8766` - new, TLS-only, serves the exact same Flask app and routes,
  just with an encrypted socket in front

Both ports are opened from the same `OrionAPIServer.start()` call, each on
its own thread; they share one Flask app object, so every route, the
mobile bearer-token check, and the LAN-lockdown `before_request` hooks
behave identically on either port. The TLS listener only starts when the
mobile API is actually switched on (`mobile_api_enabled` and
`network_access_enabled` both true) - the same opt-in the plain mobile
routes already require. A certificate or port problem during startup
never takes the app down - the dashboard and playback carry on - but
since 5 October 2026 it no longer lets the phone in over the plain port
either (see Issue 4 below): the phone apps cannot connect until the
encrypted listener can start, and Diagnostics says why.

## Certificate generation and storage

`app/mobile_tls.py` (`MobileTlsCertificate`) generates a self-signed
2048-bit RSA / SHA-256 certificate once per install, the first time the
TLS listener starts:

- Stored through the same DPAPI-encrypted `SecureSettingsStore` every
  other credential (Plex tokens, Jellyfin/Emby keys, Android TV pairing)
  already uses, as one JSON value holding both the certificate and private
  key PEM blocks (`SecureSettingsStore.MOBILE_TLS_CREDENTIALS`).
- Reused, not regenerated, on every later start - a certificate that
  changed on every restart would lock every already-paired phone out.
- ~10 year validity. There is no certificate authority and the Common
  Name ("StreamGaffer local pairing") is not meaningful - trust comes
  entirely from the pinned fingerprint below, not from the certificate's
  claimed identity.
- `materialize()` writes the PEM files to `data/mobile_tls/` (gitignored)
  once per process start, since Werkzeug's `ssl_context` wants file paths.
  The private key living as a plain file there is an accepted tradeoff,
  not an oversight - it's under the same per-Windows-user trust boundary
  `secure_settings.json` itself relies on, and Werkzeug has no way to read
  a key from anywhere else.

## Pairing payload

The certificate's SHA-256 fingerprint (over its raw DER bytes, lowercase
hex) rides along in the existing pairing QR/JSON payload -
`_mobile_api_pairing_qr()` in `app/api/routes.py` - alongside the fields
that were already there:

```json
{
  "address": "<lan-ip>:8765",
  "token": "<mobile API bearer token>",
  "tls_port": 8766,
  "tls_fingerprint": "<64-char lowercase hex>"
}
```

This is a genuine trust-on-first-use (TOFU) model: the app pins the exact
certificate it sees at pairing time and hard-fails on any later mismatch,
rather than silently falling back to plain HTTP. There is no separate
manual-entry path for the fingerprint - typing 64 hex characters by hand
isn't realistic, so the plain-text address/token fields shown next to the
QR code on `mobile_connect.html` (for someone who can't scan it) stay
exactly as before, over the unchanged plain port.

**The `/pair` TV-pairing success page does NOT show this QR or any mobile
token** - see "Issue 2" below for why.

## Android app side

Built by the companion Android app's own session, pushed directly to
that repo's `main` (commit `3981fbc`), CI-verified:

- `QrPayloadParser` reads the optional `tls_port`/`tls_fingerprint`
  fields; if either is missing or malformed (an older Orion build), it
  falls back to today's plain-HTTP pairing - no behaviour change for
  anyone not on this feature.
- `ConnectViewModel.applyScanned` builds `https://<host>:<tls_port>`
  instead of `http://<address>` when both new fields are present, and
  stores the fingerprint alongside the existing `baseUrl`/token.
- `CertificatePinning` installs a process-wide `HttpsURLConnection`
  default backed by a custom `X509TrustManager`: hostname verification is
  deliberately bypassed (the certificate's CN isn't meaningful), and the
  fingerprint check is the real gate - it throws, with no silent fallback
  to HTTP, on any mismatch against what was pinned at pairing time.

## Issue 1 - the TLS port was rejected by the Host-header check

The DNS-rebinding Host-header check (`app/api/host_guard.py`,
`OrionAPIServer._reject_unexpected_host`) was hardcoded to only accept a
Host header naming port 8765. Any request that genuinely arrived on the
new TLS port 8766 was rejected with `400 Bad Request` before it reached
the route at all - which is why the phone's first pairing attempt
connected but silently did nothing.

Found live during Richard's own pairing test on 30 September. **The fix
was written and tested live at the time (Richard's phone paired
successfully), but was only ever applied to uncommitted working-tree
files - it was never actually committed before PR `#233` was merged.**
The live-tested code and the merged code had silently diverged; this went
unnoticed until independent Codex and Cursor security reviews of `main`
both re-found the exact same bug afterward. Properly fixed, committed and
covered by regression tests in PR `#234`: `host_header_allowed()` now
accepts a set of StreamGaffer's own ports rather than a single one. The
original `test_mobile_tls.py` sent a **port-less** Host header, which
never exercised this check at all - the new tests send a header naming
the real port used, both directly and through the live TLS listener.

## Issue 2 - the TV-pairing success page also leaked the mobile token

Found by a Cursor security review of the merged code: `/pair`'s own
success screen (added in PR `#226`, the same evening) offered the mobile
app's QR code and bearer token as a convenience, whenever no phone had
connected yet. `/pair`'s own secret is a short-lived, single-purpose
TV-pairing token - it was never meant to also hand over a separate,
longer-lived credential to whoever holds that link. Fixed in PR `#234` by
removing the offer entirely (not gating it further); the TV pairing flow
itself - code entry, wrong code, success, expired states, Setup's own
pairing display - is unchanged.

## Issue 3 - the plain port kept answering mobile requests even with TLS available

Found during a Codex review on 1 October 2026: TLS being available never
stopped the plain port (`8765`) from accepting mobile API requests too -
`_require_mobile_api_token()` checked only the bearer token, identically on
either port. A token captured off the LAN, an old app build still pointing
at `http://`, or anyone who simply chose the plain address could use the
mobile API in the clear regardless of whether a phone had ever paired over
TLS.

Fixed by making the mobile routes genuinely TLS-only once the TLS listener
has actually started: `app/mobile_tls.py` now tracks
`mobile_tls_listener_active()`, set once `OrionAPIServer._start_mobile_tls_listener`
has resolved a certificate and started the listener thread.
`_require_mobile_api_token()` rejects any request where that flag is true
but `request.is_secure` is false. While the flag is still false (TLS hasn't
started yet - most commonly a certificate problem) the plain port keeps
answering exactly as before, the same fail-open principle
`_start_mobile_tls_listener` itself already uses - a TLS problem must not
take mobile access down entirely.

This did not change the pairing payload, the QR code, or the plain-text
address/token shown on `mobile_connect.html` for manual entry - those still
point at the plain port's address for display purposes. Manual entry in
each phone app derives the TLS address (same host, port 8766) from
whatever address the user types or pastes, rather than connecting to the
plain one directly, and trusts the certificate it finds on that first
manual connection (the same trust-on-first-use idea QR pairing already
uses, just without a pre-known fingerprint to check against on that one
first handshake).

## Issue 4 - a listener that failed to start sent the phone back to plain HTTP

The "while the flag is still false the plain port keeps answering" rule in
Issue 3 was a deliberate fail-open, so a certificate or port problem did
not lock the phone out. Two independent reviews on 5 October 2026 (Codex
and Cursor) both flagged the cost: whenever the encrypted listener could
not start, the phone's bearer token travelled the LAN in the clear, and
that token now also unlocks the D-pad and pointer when full control is on.
The Android app went along with it, falling back to the plain address when
the secure port was unreachable. The iOS app never did.

Richard chose to close it. `_require_mobile_api_token()` now refuses any
mobile request that is not `request.is_secure`, whatever state the listener
is in. `mobile_tls_listener_active()` is kept for status only.

- A listener that cannot start (port taken or reserved, or the certificate
  cannot be prepared - which used to fail without a word) records a plain
  sentence through `set_mobile_tls_listener_problem()`, and Diagnostics'
  "Player and phone connections" row shows it.
- "Protect my connections" already guards port 8766 against the most
  likely cause, Windows reserving it.
- The route tests drive the mobile API through Flask's plain test client,
  so `app/mobile_tls.py` has a tests-only opt-in,
  `allow_plain_mobile_for_tests()`. Nothing in the running app calls it,
  and no setting or request header can switch it on
  (`tests/test_mobile_tls.py` checks both).
- `/pair` (the 5-minute TV pairing page), Setup and the dashboard are not
  part of the mobile API and are unaffected.

Android needs the matching change: no fallback to the plain address, and a
pairing code without `tls_port` / `tls_fingerprint` refused.

**Status as of 1 October 2026: built on all three sides, none merged yet.**
Orion PR `#245` (this fix, open). Android PR `#18` on
`StreamGaffer-Android-App` (manual entry over TLS with TOFU pinning,
unit-tested against fake certificates, real-device test still needed).
iOS app, committed directly to `StreamGaffer-iOS-App` main (same approach,
Keychain-pinned instead of Android's equivalent store, unit-tested against
a fake local TLS server, real-device test planned for 2 October 2026).
Coordination notes between the three sessions working on this live in
`C:\SharedFolder\mobile-tls-plain-port-enforcement-2026-10-01.md` and
`C:\SharedFolder\orion ios chat\`. **None of the three should be merged
until Richard has tested manual entry on a real phone (Android and iOS
both) against a PC running PR #245** - merging Orion's side first would
lock out anyone still on an old app build, Richard's own test phones
included.

## Live verification - 30 September 2026

Richard tested against his own real StreamGaffer instance, swapped
temporarily onto a feature branch using the safe live-test pattern (real
background service stopped, branch instance run from a worktree on the
same ports with its own isolated data, real service restored afterward):

- First attempt: phone scanned the QR, nothing happened - Issue 1 above,
  confirmed from the live server log (`GET /api/mobile/status` returning
  `400` repeatedly from the phone's real LAN address).
- After the (uncommitted) fix, restarted: pairing succeeded. Richard
  noted the connection took "a second or two longer" than plain-HTTP
  pairing - expected, the one-time TLS handshake cost at connection time.
- PR `#233` merged on the strength of that test, not realising the fix
  behind it hadn't actually been committed - see Issue 1's correction
  above. **A fresh real-phone re-pairing test against PR `#234`'s actual
  committed code is recommended** before this is treated as fully closed.

## Automated coverage

- `tests/test_mobile_tls.py` - certificate generation/reuse/fingerprint/
  materialize, and the live TLS listener end to end (opens, presents the
  right certificate, enforces the bearer token, stays off entirely when
  the mobile API is disabled). Now sends a real, port-bearing Host header.
- `tests/test_host_header_guard.py` - the Host-header fix, covering both
  ports directly.
- `tests/test_television_routes.py` - the `/pair` success page never
  shows the mobile QR/token, in any mobile-API state.
- `tests/test_secure_settings.py` - the new `MOBILE_TLS_CREDENTIALS` key.
- No regressions in `tests/test_mobile_connect_page.py`,
  `tests/test_mobile_tv_pairing_routes.py`,
  `tests/test_television_pairing_access.py`, `tests/test_home_page.py`, or
  `tests/test_local_only_access.py`.

## Implementation handoff - 30 September 2026

- Branches: `claude/mobile-tls-pairing` (PR `#233`, merged, core feature);
  `claude/mobile-tls-host-header-fix` (PR `#234`, the two fixes above)
- New modules: `app/mobile_tls.py`
- Modified (across both PRs): `app/api/server.py`, `app/api/routes.py`,
  `app/api/host_guard.py`, `app/api/templates/tv_pair.html`,
  `app/secure_settings.py`, `requirements.txt` (added
  `cryptography>=42.0.0` as a direct dependency - previously only
  transitive via `androidtvremote2`), `.gitignore` (`data/mobile_tls/`)
- Companion repo: Android app's `main` at commit `3981fbc` (pinning) and
  `aa6a78d` (a separate, unrelated local-address-validation bypass also
  caught by the same Codex review - fixed same evening, no device retest
  needed per that repo's own session)
- Remaining risk: PR `#234` has automated coverage but not yet a fresh
  real-phone re-pairing test against its actual committed code.
