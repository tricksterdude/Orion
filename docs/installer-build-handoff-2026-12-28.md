# Installer-plan chat 2 handoff — 28 December 2026 (MSI build)

## Purpose of this chat

Chat 2 of 4 in the installer plan. Job: run the three build scripts and
produce the unsigned private-test MSI. No code changes, no commits, no
pushes, no full test suite (that is chat 3's job), no install test
(that is a later chat).

## Repo state

- Branch: `main`, 2 commits ahead of `origin/main`. Latest commit `7fc92e4`
  (Nuvio detection rework). Nothing pushed.
- Working tree: clean except untracked `.clineignore` (pre-existing) and the
  two handoff docs in `docs\` (chat 1 and chat 2). Nothing committed.
- Build outputs live in the git-ignored `build\` directory.

## Build result — SUCCESS

All three scripts ran in order, each exit code 0 (28 Dec 2026, 16:31–16:45 UTC):

1. `scripts\prepare-nuitka-build-environment.ps1` — exit 0
   (Python 3.12.10 runtime + hash-locked Nuitka 4.2.1 packages installed
   into `build\nuitka-build\venv`).
2. `scripts\build-nuitka-standalone.ps1` — exit 0 (about 8 minutes).
3. `scripts\build-wix-installer.ps1` — exit 0. Note: this script re-runs
   Nuitka itself (no `-SkipNuitka` was passed), so the four executables were
   compiled twice. That is normal for this script, just slow.

### Artifact

- MSI: `H:\streamgaffer\Orion\build\wix-output\StreamGaffer.msi`
  - 56,827,278 bytes (54.2 MB)
  - SHA256: `72f7197515a15a83a008c22a95f2f09e2a66739c1d4e16fa2f66dfbf3702fed7`
- Manifest: `H:\streamgaffer\Orion\build\wix-output\release-manifest.json`
  - Version 0.7.0, ProductCode `d4c33347-3c01-556e-90b8-d0b34affc18b`
    (matches the version-derived code the script computes and asserts).
  - `source_dirty: true` only because untracked files exist; the commit is
    `7fc92e4`.

### Verification evidence (all passed)

- Four compiled executables present and sized:
  - `background.exe` 48.5 MB, `desktop_window.exe` 18.9 MB,
    `tray_app.exe` 6.3 MB, `mpv_elevation_helper.exe` 6.6 MB.
  - `mpv_elevation_helper.exe` is over the 5 MB guard the code enforces.
- MSI File table: 225 rows; `mpv_elevation_helper.exe`, `tray_app.exe` and
  `ffprobe.exe` all present; no first-party `.py` source leaked in.
- FFprobe LGPL bundle: 11 files, 37,863,231 bytes, pinned to
  `n9.0.2-20261006` from the StreamGaffer third-party-source release.
- Build script's own internal checks (product identity, licence policy,
  forbidden executables) all passed since the script exited 0.
- WiX build: 0 errors, 226 warnings — every one is WIX1076/ICE91, the
  standard "per-user directory does not vary with ALLUSERS" notice, expected
  for this per-user package and not a fault.

## Environment notes (carry forward)

- A machine-wide `C:\Program Files\dotnet` host now exists (no SDK inside)
  and comes before the private SDK on PATH. Bare `dotnet` would fail with
  "No .NET SDKs were found". The build driver pinned
  `DOTNET_ROOT=C:\Users\young\AppData\Local\Microsoft\dotnet` and prepended
  that directory to PATH. Any future `dotnet build` must do the same or use
  the full path in a shell where the user-level `DOTNET_ROOT` is picked up.
- Helper scripts from this chat are in the git-ignored `build\` folder
  (`orion-driver.ps1`, `orion-alive.ps1`, `orion-dist-check.ps1`,
  `orion-verify-final.ps1`, etc.) and can be reused or deleted freely.
- Full build log: `%TEMP%\orion_build.log` (temp only, not in the repo).

## Remaining risks / notes

- The MSI has NOT been installed or run yet — install and live-test checks
  are still outstanding (chat 4 territory).
- The MSI is unsigned, so SmartScreen warnings are expected on install.
- Nuitka 4.2.1 is pinned but older than the latest stable (4.4.4); Nuitka
  warns about this. Not a blocker.
- Full test suite has not been run — that is chat 3's job.

## Next concrete action

Chat 3: run the full automated test suite (ruff lint + pytest) on `main` at
commit `7fc92e4`. Afterwards, install
`build\wix-output\StreamGaffer.msi` on the test PC and complete the live
checks (app starts, tray icon works, Stremio/mpv detection helper present)
before treating the installer work as complete. Do not push anything yet.