# Stremio built-in probe revival — handoff (2026-12-28)

Goal: restore StreamGaffer's automatic playback detection for Stremio's built-in
player on the currently installed Stremio 5.0.31 (stremio-shell-ng).

## Already done — do NOT redo these checks

Live state on this PC (verified 2026-12-28):
- Stremio running: `stremio-shell-ng.exe` + `stremio-runtime.exe`, installed at
  `C:\Users\young\AppData\Local\Programs\Stremio`. Shell version **5.0.31**.
- Install dir also contains `libmpv-2.dll`, `server.js`, `stremio-service.exe`,
  ffmpeg — playback is in-process libmpv, no `<video>` element, no mpv.exe.
- Port **9222 closed** (nothing listening; probe times out). Runtime listens on
  11470 (serves Stremio's own Web UI, not a playback hook) and 12470 (internal).
- `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS` is **not set** (User or Machine).
- Registry `HKCU\Software\Policies\Microsoft\Edge\WebView2\AdditionalBrowserArguments`
  **not present**.
- `StremioProbe().debugger_available()` → False (run via `py -3`).

Repo history (why detection is gone):
- `d1ab421` (13 Sep 2026): shell-ng rewrite removed all hooks.
- `ce2f581` (13 Sep 2026): debug port briefly re-opened on Stremio's own side;
  live-verified; Stremio-controlled, could regress.
- `ee12ac0` (25 Sep 2026): removed debug-flag injection. Injecting
  `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9222
  --remote-allow-origins=*` into the child process env **hung the shell twice**
  and the port never opened. Launch is now plain — see the comment in
  `app/stremio_controller.py` launch(). NOTE: that launch also used
  `CREATE_NO_WINDOW` + forced STARTUPINFO; the community approach below uses a
  plain launch. The hang cause was never isolated.
- Also tried back then: `input-ipc-server` in mpv.conf → hung, reverted.
  Never retested via a direct (non-StreamGaffer) launch.

Environment quirks:
- `python` is the Microsoft Store alias and fails. Use **`py -3`** (3.12.10).
- Terminal output capture is flaky here: write important output to a temp file
  and read it back, or expect truncated echoes.
- Repo root `h:\streamgaffer\Orion`. `main` is 2 commits ahead of `origin/main`
  (`2636814`, `7fc92e4`). **Do not push without the user's explicit answer.**
- Untracked: `.clineignore` + four `docs/installer-*-handoff-2026-12-28.md`.

## The workaround found online (the reason this handoff exists)

Two live third-party projects read Stremio 5 playback through the WebView2
Chrome DevTools port, contradicting the September "impossible" conclusion:

1. **Codeptor/stremio-presence** (Stremio 5, MIT). README setup, one time,
   then fully quit + relaunch Stremio:
   ```powershell
   [Environment]::SetEnvironmentVariable('WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS','--remote-debugging-port=9222 --remote-allow-origins=*','User')
   ```
   - Both flags required (`--remote-allow-origins=*` avoids an Edge WebSocket 403).
   - Port binds 127.0.0.1 only — no network exposure.
   - Stremio-only scoping alternative (no global env var): REG_SZ value named
     `stremio-shell-ng.exe` under
     `HKCU\Software\Policies\Microsoft\Edge\WebView2\AdditionalBrowserArguments`.
   - Their `src/cdp.js` proves the read path on Stremio 5:
     - GET `http://127.0.0.1:9222/json`, pick target `type == "page"` whose url
       matches `/web\.stremio\.com/`, connect its `webSocketDebuggerUrl`
       (WebSocket origin `http://localhost`).
     - Setup JS hooks `window.chrome.webview` "message" events; the shell pushes
       raw mpv property changes there (`mpv-prop-change`: time-pos, pause,
       duration, eof-reached, paused-for-cache, seeking). Latch into `window.__rpc`.
     - Read JS parses `location.hash`: player route is
       `#/player/<streamBlob>/.../<type>/<imdbId>/<videoId>` — **same route shape
       and same deflate+base64 stream-blob encoding that
       `app/technical/stremio_probe.py` already decodes**. Blob decodes to
       `{source, quality}`.
     - cdp.js comment: "Stremio 5 plays through libmpv (no <video> element;
       stremio-core getState is empty)".
2. **ilysay/stremio-watch-together** (42 stars, updated Nov 2026). Its
   `src/Stremio/StremioApp.cs` launches Stremio with
   `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS=--remote-debugging-port=9333` in its
   own process env + `Process.Start(... UseShellExecute = true)` — plain
   inherited env, **no CREATE_NO_WINDOW / STARTUPINFO hacks** — plus an
   "OpenElevatedDebugPolicy" step. Works on Stremio 4 and 5. Injected JS
   observes `chrome.webview.postMessage` mpv commands for play/pause/seek.

Official shell source (`Stremio/stremio-shell-ng`, `src/main.rs`): clap flags
include `--dev-tools` ("Deprecated: dev tools are always available from the
context menu"), `--development`, `--server-ipc-key`; `dev_tools =
opt.development || opt.dev_tools`. The exe contains `dev_tools` and `WEBVIEW2`
strings but not `WEBVIEW2_ADDITIONAL...` (the WebView2 loader/runtime reads it).

Hypothesis for the September hang: env injection combined with
CREATE_NO_WINDOW/STARTUPINFO, and/or an older build. Unproven — the live test
below isolates it.

## Live test plan (NOT yet run — this is the next concrete action)

1. Fully quit Stremio (exit from the tray; confirm both stremio-shell-ng and
   stremio-runtime processes are gone).
2. Temporary single-launch test (nothing permanent; closest to StremioWT):
   ```powershell
   $env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = '--remote-debugging-port=9222 --remote-allow-origins=*';
   Start-Process 'C:\Users\young\AppData\Local\Programs\Stremio\stremio-shell-ng.exe'
   ```
   Then clear it: `$env:WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS = $null`.
   Watch for a hang (unresponsive shell). If hung: kill both processes, report.
3. If it launches, probe the port (write output to a temp file if capture fails):
   `py -3` + `urllib.request.urlopen('http://127.0.0.1:9222/json', timeout=3)`
   — expect a page target for web.stremio.com with a webSocketDebuggerUrl.
4. If the port is open: press play in Stremio on any title, then via CDP
   Runtime.evaluate read `location.href`, parse `#/player/<blob>`, and confirm
   the blob decodes with the repo's existing base64+zlib logic. Also check the
   `window.chrome.webview` mpv property events for play/pause state.
5. Report the verdict to the user in plain language. If it fails or hangs,
   revert everything (just delete the env var) and keep the external-player
   route as the supported path.

## Live test result — PASSED (run 2026-12-28 ~18:00)

Executed by a fresh chat per the plan above. Nothing permanent was changed:
the env var was set only in the launching shell, cleared immediately, and the
registry was not touched. No repo code was modified.

- Stremio was not running before the test (0 processes) — step 1 satisfied
  without a quit.
- Plain `Start-Process` launch with `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`
  set for that one launch: **no hang**. `stremio-shell-ng` and
  `stremio-runtime` both ran and reported `Responding=True`.
- Port 9222 **opened**: HTTP 200, page target for `web.stremio.com` with a
  `webSocketDebuggerUrl` (plus one worker target).
- Real playback verified (user pressed play on Dune Part One 2021 4K Remux):
  - `location.href` moved to `#/player/<blob>/...` — same route shape the
    repo decoder expects.
  - Blob decoded with the existing urlsafe-b64 + zlib logic:
    `{url, name, behaviorHints}` with filename
    `Dune.Part.One.2021...WiLDCAT.mkv`, `video_size` 75973665026.
  - `chrome.webview` message hook captured continuous `mpv-prop-change`
    events (`time-pos` advancing 1.54 → 2.13 s) while playing.
  - Repo's own `StremioProbe` (via `py -3`, repo root on sys.path):
    `debugger_available()` → **True** (was False), `selected_stream()` →
    full stream dict, `playback_active()` → **True** — the old check still
    returns True on Stremio 5 (likely via `navigator.mediaSession.
    playbackState`); the rebuild should re-verify rather than assume.
- September hang hypothesis (CREATE_NO_WINDOW/STARTUPINFO and/or older build)
  not contradicted: plain launch works.
- Stremio is still running with the debug port open from this test launch;
  a normal restart closes it again.
- Test artifacts in `%TEMP%`: `sg_live_test.ps1`, `sg_check.ps1`,
  `sg_cdp_verify.py`, `sg_blob_decode.py`, `sg_probe_run.py` + `sg_*out*.txt`.

Next concrete action: the rebuild path below (now unblocked).

## If the test succeeds — rebuild path (separate task, bigger)

- `app/technical/stremio_probe.py`: keep the existing hash/blob decoding (still
  valid); optionally add a CDP Runtime.evaluate of the mpv-property latch for
  live play/pause/position (pattern: stremio-presence `src/cdp.js`).
- `app/stremio_controller.py`: launch() must pass the debug env var (or set the
  scoped registry policy) with a PLAIN launch — no CREATE_NO_WINDOW /
  STARTUPINFO overrides — and re-verify no hang. Prefer the HKCU registry
  policy so the setting is scoped to `stremio-shell-ng.exe` only.
- Update `tests/test_stremio_controller.py` (the "env not in launch" assertion
  from ee12ac0 must change) and docs (`docs/playback.md`,
  `docs/player-setup/stremio-setup-guide.md`, `app/system_diagnostics.py`
  ~line 1328 message).
- Per AGENTS.md: run the Windows regression checks AND a controlled real-world
  test before calling it done.

## Prompt for a fresh chat

"Read docs/stremio-probe-revival-handoff-2026-12-28.md in h:\streamgaffer\Orion
first. Do not redo any check listed under 'Already done'. Run the 'Live test
plan' section now: restart Stremio with the debug-port env var set for one
launch, check whether port 9222 opens or the app hangs, and report the verdict
## Prompt for a fresh chat

"Read docs/stremio-probe-revival-handoff-2026-12-28.md in h:\streamgaffer\Orion
first. Do not redo any check listed under 'Already done'. Run the 'Live test
plan' section now: restart Stremio with the debug-port env var set for one
launch, check whether port 9222 opens or the app hangs, and report the verdict
in plain language. Only proceed to the rebuild path if the test succeeds."

## Rebuild status — implemented 2026-12-28 (uncommitted)

Code changes in the working tree (repo runs straight from h:\streamgaffer\Orion,
so a StreamGaffer restart picks them up; nothing to reinstall):

- `app/stremio_controller.py`: new `DEBUG_BROWSER_ARGUMENTS` constant;
  `launch()` now passes `WEBVIEW2_ADDITIONAL_BROWSER_ARGUMENTS`
  (`--remote-debugging-port=9222 --remote-allow-origins=*`) on an otherwise
  PLAIN launch — no CREATE_NO_WINDOW, no STARTUPINFO (the shape live-tested
  above; env var only, not the registry policy, so nothing machine-wide
  changes). `status()`/launch messages no longer claim detection is
  unavailable.
- `tests/test_stremio_controller.py`: launch assertion updated — env var
  present with the constant's value, no creationflags/startupinfo.
- `app/system_diagnostics.py` (~line 1326): fallback message rewritten —
  detection works for StreamGaffer-launched Stremio; external player remains
  the fallback for Stremio opened another way.

Automated checks (all pass): compileall (app, tests), ruff (app, tests,
scripts, main.py untouched files clean), `tests/test_stremio_controller.py`,
`tests/test_stremio_close_other_players.py`, `tests/test_system_diagnostics.py`.

## Resolution — live-verified 2026-12-28 (later in the day)

- The user confirmed the full chain works live: Stremio launched from
  StreamGaffer → playback detected by the AIOStreams provider → the film is
  read → AVR handoff and refresh-rate switching fire.
- Cause of the earlier "nothing happened": `data\profile\providers.json` only
  had Nuvio ticked. AIOStreams (the provider that watches Stremio playback)
  was not enabled. Ticking it in Setup's Playback monitoring section fixed it;
  the saved list is now `["AIOStreams", "Nuvio"]` (Nuvio kept — harmless).
- The working StreamGaffer instance at the time was started from
  `scripts\tmp_run_test.cmd` (background, port 8765) so it picked up the
  working-tree changes; FFprobe came from a temporary env override
  (`SG_FFPROBE_PATH` pointing at the bundled binary under the C-drive install
  dir). **The permanent FFprobe fix is still open** — see below.

Automated re-run before committing: `tests/test_stremio_controller.py`,
`tests/test_stremio_close_other_players.py`, `tests/test_system_diagnostics.py`
(all exit 0), ruff clean on the changed files. Run from repo root with
`PYTHONPATH` set to the repo root and `py -3`.

Remaining before this is fully "done":
1. Permanent FFprobe resolution (stop relying on the temporary env override;
   make `system_diagnostics`/`media_probes` find FFprobe on its own or record
   the path in config).
2. Rebuild + reinstall the installed C-drive app so the Start-menu version
   carries the launch fix (user chose to defer).
3. Push when the user says so (`main` is now 3 commits ahead of origin/main).

Known limitation (unchanged): detection only works when StreamGaffer launches
Stremio (the env var rides on that child process). Stremio opened from the Start
menu has no debug port — the diagnostics message now says so.
in plain language. Only proceed to the rebuild path if the test succeeds."