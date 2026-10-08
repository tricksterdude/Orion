# The elevated mpv-detection helper - protected-copy install

## The problem this closes

When Stremio hands a video off to a separate, real `mpv.exe` to play it,
that mpv process inherits High (elevated) integrity from Stremio's own
shell - not something StreamGaffer controls (confirmed by reading
Stremio's own compiled manifest and testing the `RUNASINVOKER`
compatibility override, which has no effect). mpv's own named-pipe
control protocol refuses connections from a lower-integrity caller by
design, so StreamGaffer launches its own small elevated helper
(`app/mpv_privilege_bridge.py`, `scripts/mpv_elevation_helper.py`) to
reach it on StreamGaffer's behalf, via a single Windows "Allow this app to
make changes?" (UAC) prompt.

A security review (1 October 2026) found that this helper previously
lived in StreamGaffer's own per-user install folder - an ordinary location
any other software already running as the same Windows user could write
into. Something else on the machine could plant a look-alike file there,
and the next elevation would run whatever was actually sitting at that
path, with no way for the person approving the prompt to tell a
substitute from the real thing.

## The fix

`app/mpv_helper_protection.py` is the core of it:

- `protected_helper_directory()` resolves a location under
  `%ProgramFiles%\StreamGaffer\mpv-helper\` - a directory ordinary,
  non-elevated processes cannot write into (Program Files' own default
  ACL already enforces this; nothing extra needs setting).
- The first time the helper is ever elevated (necessarily still from the
  per-user folder - there's nothing to prefer yet), it is *already running
  elevated*, which is the one moment it can write into that protected
  directory. `scripts/mpv_elevation_helper.py`'s `main()` calls
  `ensure_protected_copy()` right away, which installs or refreshes the
  protected copy if it's missing or stale (a simple content-hash
  comparison against the per-user source - not a cryptographic guarantee;
  see "Not yet code-signed" below).
- `app/mpv_privilege_bridge.py`'s `_helper_command()` (what decides which
  exe `launch_elevated_helper()` actually elevates) now prefers an
  already-installed, current protected copy over the per-user path. Once
  one exists, the per-user file is never elevated again.
- `ElevatedMpvBridge.needs_setup()` / `setup_now()`: the *very first*
  elevation - the only one that ever touches the unprotected per-user
  file - must come from an explicit, explained user action, never fire
  silently in the background mid-playback. `_try_launch()` (the normal
  background path every real mpv request goes through) now refuses to
  launch at all until a protected copy already exists; `setup_now()` is
  the one path that's allowed to perform that first elevation, wired to a
  real Setup page action (`POST /setup/mpv-bridge/enable`,
  `setup.html`'s "Turn on Stremio/mpv detection" button).

## The explanation screen

Setup's own panel (not a native dialog - this is a normal Flask/HTML
page) explains what's about to happen *before* the person clicks the
button that triggers the real Windows prompt, and tells them precisely
what that prompt should show so a substitute would actually be
noticeable, not just normalise the scary-looking parts:

- **Program name:** `StreamGaffer Playback Detection Helper` - this needs
  to actually be set as the compiled helper exe's `FileDescription`
  version-resource field (Nuitka build flag, not yet wired into the build
  pipeline - packaging/wix and the Nuitka compile scripts currently have
  no reference to `mpv_elevation_helper` at all, confirmed by searching
  the repo; this gap needs closing before this protection is meaningful
  on a real shipped build, see "Not yet verified" below). `CompanyName`
  is worth setting too but does not appear on either UAC line, only in
  the file's Properties window - don't rely on it for this purpose.
- **Verified publisher:** `Unknown publisher` - genuinely expected right
  now, not a sign of a problem, since StreamGaffer has no code-signing
  certificate yet (see "Not yet code-signed" below). The panel says this
  explicitly rather than leaving it unexplained.
- Explicit instruction: if the program name reads anything else, decline
  the prompt.

## Not yet code-signed

Richard asked three external AI reviewers (Gemini, Codex, Cursor) to
check this plan; their combined, corrected position (two earlier
drafts of this doc - and of Richard's own understanding - overclaimed in
different ways, corrected in conversation 1 October 2026):

- Moving the file to a protected directory stops a same-user process
  from swapping it. It does **not** make Windows remember the `runas`
  approval - every launch of the *protected* copy still shows the same
  UAC prompt as before. StreamGaffer already only elevates once per
  running session (the bridge holds the helper process open and reuses
  it), and that cadence is unchanged by this work. A genuinely
  "once-ever" prompt would need a background service or scheduled task
  with standing elevated privilege - a separate, larger decision, not
  done here.
- A standard (OV) code-signing certificate clears "Unknown publisher"
  immediately once applied, same as EV - EV is not required for that
  specific UAC line (current Microsoft guidance, confirmed since 2023
  both tiers require hardware- or cloud-backed key storage, not just
  EV). The separate SmartScreen "unrecognized app" warning on a freshly
  downloaded installer is a different screen that still builds
  reputation over time regardless of tier; it does not appear inside
  this UAC prompt.
- Until a certificate exists, no real signature verification is
  implemented anywhere in this module - freshness is checked by content
  hash only
  (`protected_copy_is_current()`), which detects "a newer build shipped"
  but is not a tamper-detection mechanism on its own. The protected
  directory's own ACL is what actually prevents tampering; the hash check
  is purely for keeping the protected copy up to date.
- When a certificate is obtained: sign the helper with
  `signtool /d "StreamGaffer Playback Detection Helper" ...` (the same
  description passed to Nuitka's build flags, since the signed file's
  display name comes from that description once signed) and consider
  providers that include Microsoft Artifact Signing alongside the more
  familiar Sectigo/SSL.com/DigiCert - it's built for this exact case, no
  physical USB hardware token required, billed monthly. Check current
  pricing before choosing; rough order of magnitude discussed with
  Richard was $70-400/year for a standard certificate.

## Update, 8 October 2026

The build gap below is closed. The helper is compiled as its own folder
(`mpv_elevation_helper`, program name "StreamGaffer Playback Detection
Helper"), the MSI installs it, the installer build fails if it is missing, and
the protected copy under Program Files is the helper's whole folder (the exe
alone does not start). Confirmed on the test PC with 0.7.5: the button gave
"Permission granted" and the copy appeared in
`C:\Program Files\StreamGaffer\mpv-helper`. Still not code-signed.

## Not yet verified (as written before the update above)

This was built and unit-tested (`tests/test_mpv_helper_protection.py`,
`tests/test_mpv_privilege_bridge.py`, `tests/test_setup_page.py`) but
**not** tested against an actual packaged, Nuitka-compiled build:

- The Nuitka build pipeline does not currently reference
  `mpv_elevation_helper.py`/`.exe` at all (confirmed: no match anywhere
  under `packaging/` or any build script) - it's unclear whether a real
  packaged install even produces this helper exe today. This needs
  checking/wiring up before any of this protection matters for a real
  release build.
- Real UAC prompt behaviour, the actual Program Files write permissions
  in context of a real installed app, and whether the compiled helper
  has its own DLL dependencies that would also need copying (not just the
  single exe `install_protected_copy()` currently copies) are all
  unverified - this needs a real signed-or-unsigned packaged build and a
  live Windows test, the same bar every other install-location-sensitive
  change in this project has been held to.

## Files touched

`app/mpv_helper_protection.py` (new), `app/mpv_privilege_bridge.py`,
`scripts/mpv_elevation_helper.py`, `app/api/routes.py` (new route
`POST /setup/mpv-bridge/enable`), `app/api/templates/setup.html` (new
panel in the mpv player-card), `tests/test_mpv_helper_protection.py`
(new), `tests/test_mpv_privilege_bridge.py`, `tests/test_setup_page.py`.
