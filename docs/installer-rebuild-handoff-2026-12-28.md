# StreamGaffer installer rebuild handoff — 28 December 2026

Rebuilt the Windows installer from `main` with **no code changes**, and confirmed
the new package is the same product as the one already installed.

## What was built

| Item | Value |
| --- | --- |
| Source commit | `a73fc7988ca4fc96c379396cedd0be4d5ae187ad` (`a73fc79`) — "Detect Stremio playback when StreamGaffer launches it" |
| Version | `0.7.0` (unchanged — deliberately **not** bumped) |
| Product code | `{D4C33347-3C01-556E-90B8-D0B34AFFC18B}` (unchanged) |
| Installer | `build\wix-output\StreamGaffer.msi` |
| Size | 56,823,182 bytes (54.2 MB) — previous build was 56,827,278 |
| SHA256 | `89ab93b53996093d30c5779257448fa0ce8f9bba9cdd3307e511325171937c99` |
| Built | 2026-12-28 19:23:20 UTC |
| Signed | No (unsigned, same as before) |

The size differs by about 4 KB from the previous build. That is expected: the
commit changes `app\stremio_controller.py` and `app\system_diagnostics.py`, so
the compiled payload changes slightly. The **identity** is unchanged — same
version, same product code, same file count (225 rows in the MSI file table).

## How it was built

Three steps, all exit code 0, run detached via `build\chat5-driver.ps1`:

| Step | Result | Time |
| --- | --- | --- |
| `prepare-nuitka-build-environment.ps1 -VerifyOnly` | exit 0 | 19:15:51 → 19:15:53 |
| `build-nuitka-standalone.ps1` | exit 0 | 19:15:53 → 19:19:42 (~3 m 49 s, mostly cached) |
| `build-wix-installer.ps1` | exit 0 | 19:19:42 → 19:23:28 (~3 m 46 s) |

Total wall clock: 7 m 37 s.

Notes:

- The full `prepare-nuitka-build-environment.ps1` was **skipped**: the pinned
  virtual environment in `build\nuitka-build\venv` was already intact
  (Python 3.12.10, Nuitka 4.2.1, hash-locked packages). Only the read-only
  `-VerifyOnly` guard was run.
- `build-wix-installer.ps1` re-runs Nuitka internally (it has no
  `-SkipNuitka`), so all four programs were genuinely recompiled:
  `background.exe` 48.5 MB (19:21:29), `desktop_window.exe` 18.9 MB (19:22:37),
  `tray_app.exe` 6.3 MB (19:22:44), `mpv_elevation_helper.exe` 6.6 MB (19:22:53).
- `DOTNET_ROOT` was pinned to `C:\Users\young\AppData\Local\Microsoft\dotnet`
  (SDK 8.0.428 present) because the ambient machine install is SDK 10 and the
  WiX tooling needs 8.0.x.
- `source_dirty: True` in the manifest is expected — the working tree has
  untracked helper files (`.clineignore`, earlier handoff docs,
  `scripts\tmp_run_test.cmd`, `build\chat5-*.ps1`). No tracked file was modified.

## Why it installs over the existing copy

The version was left at `0.7.0`, so the product code is derived as the same
`d4c33347-3c01-556e-90b8-d0b34affc18b` as the installed build. Windows
therefore sees the new package as the *same* product and repairs it in place
(`REINSTALLMODE="amus"`), rather than creating a second copy.

Verified on this PC:

- Installed entry: **StreamGaffer 0.7.0**, product code
  `{D4C33347-3C01-556E-90B8-D0B34AFFC18B}` under
  `HKLM\SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall` — identical to the
  new MSI.
- The app itself lives in `%LOCALAPPDATA%\Programs\StreamGaffer`
  (50 items, files dated 16:42 / 17:02 on 28 Dec).
- `C:\Program Files\StreamGaffer` contains only an unrelated `mpv-helper`
  folder — not the application.
- Settings are untouched by this change: `data\media_profile.json` in the
  installed folder is byte-identical to the repo copy
  (SHA256 `B0CAB987…8E508E`, 786 bytes), so even a repair rewrite is a no-op.

## Live test — passed

The rebuilt installer was installed over the existing 0.7.0 copy and confirmed
working by the user on 28 December 2026.

Observed on the real machine after starting Stremio through StreamGaffer:

- the display refresh rate changed, and
- audio switched (AVR handoff).

Both are the downstream actions that only happen once playback has been
detected, so this confirms the `a73fc79` fix end to end: launch -> playback
detected -> media analysis -> AVR handoff and refresh-rate switch. The app no
longer reports "automatic playback detection isn't available" for
StreamGaffer-launched Stremio.

Automated check (exit codes, product code, version, file inventory) plus this
real-world check both passed, so the rebuild is complete.

Task state at handoff:

- Branch `main`, HEAD `a73fc79` before this commit.
- No tracked file modified before this commit; only untracked helper docs and
  `build\` scripts.
- No automated test run during this task (by request). The checks recorded in
  the `a73fc79` commit itself — `tests\test_stremio_controller.py`,
  `tests\test_stremio_close_other_players.py`, `tests\test_system_diagnostics.py`
  — were not re-run tonight; the rebuild's own checks (step exit codes, product
  code, version, file inventory) and the live install/playback check both passed.

## Tonight's record — 28 December 2026

Published to `main` on `https://github.com/tricksterdude/Orion`:

| Commit | What it does |
| --- | --- |
| `2636814` | Review leftovers and a green suite: ruff lint in CI, dependencies synced with the code, probes moved out of tests |
| `7fc92e4` | Nuvio detection no longer needs a verified-version list; every installed version is attempted and the first playback seen confirms it |
| `a73fc79` | Detect Stremio playback when StreamGaffer launches it — the change verified live tonight |

Notes left in the repository alongside this one:

- `docs\installer-env-handoff-2026-12-28.md` — chat 1, build environment.
- `docs\installer-build-handoff-2026-12-28.md` — chat 2, MSI build.
- `docs\installer-tests-handoff-2026-12-28.md` — chat 3, full automated suite.
- `docs\installer-live-handoff-2026-12-28.md` — chat 4, live install checks.
- `docs\installer-rebuild-handoff-2026-12-28.md` — this file: tonight's rebuild
  and its live result.

Left untracked on purpose (local helpers, not part of the product):
`.clineignore` and `scripts\tmp_run_test.cmd`.

Nothing outstanding for this task. Start a fresh task for the next piece of work.

## Open item

`config/version.py` still says `0.7.0`. That was intentional for this rebuild
(it is what keeps the product code identical). Bump it only when a real release
is intended — bumping it changes the product code and would install as a new
product instead of repairing the existing one.

## Not done (by request)

No code changes, no commits, no pushes, and no automated test run. The project
has 193 pytest test files under `tests\` (configured in `pyproject.toml`); they
were left untouched for this task. Run them separately if a release is planned.