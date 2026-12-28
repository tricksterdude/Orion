# Installer-plan chat 4 handoff — 28 December 2026 (live install checks)

## Purpose of this chat

Chat 4 of 4 in the installer plan. Job: complete the live install checks from
chat 3's handoff (app starts, tray icon works, Stremio/mpv detection helper
present). No code changes, no commits, no pushes.

## Repo state

- Branch: `main`, 2 commits ahead of `origin/main`. Latest commit `7fc92e4`
  (Nuvio detection rework). Nothing pushed.
- Working tree: clean except untracked `.clineignore` and the handoff docs in
  `docs\` (chats 1-4). Nothing committed.

## Key finding — the MSI was already installed

Chat 3's handoff said the MSI had not been installed yet, but this chat found
StreamGaffer 0.7.0 **already installed** on the PC, registered in the uninstall
list under HKLM with ProductCode
`{D4C33347-3C01-556E-90B8-D0B34AFFC18B}` — the exact product code the built
MSI carries (per `build\wix-output\release-manifest.json`). Someone ran the
installer between chats (possibly the user double-clicking the MSI).

Because the same product code is already registered, re-running the MSI would
only offer Repair/Remove — it would not install anything new. So this chat
verified the installed copy and ran the live checks against it instead of
reinstalling.

## Live check results — AUTOMATED PARTS ALL GREEN

Verified 28 December 2026, ~17:00-17:05 local:

1. **Install location** — `C:\Users\young\AppData\Local\Programs\StreamGaffer\`
   (HKCU `Software\StreamGaffer\InstallFolder` agrees). Contains the full
   payload: `background.exe`, `tray_app\`, `desktop_window\`,
   `mpv_elevation_helper\`, `ffprobe\`, `stop-packaged-runtime.vbs`,
   `orion-tray.ps1`.
2. **Detection helper present** — `mpv_elevation_helper\mpv_elevation_helper.exe`
   (6,960,640 bytes) plus its runtime DLLs. This is the Stremio/mpv detection
   helper the build script insists must be in the MSI.
3. **Versions** — `tray_app.exe` and `background.exe` both file version
   0.7.0.0, matching `config/version.py`.
4. **Start with Windows** — HKCU Run value `OrionHomeCinema` points at the
   installed `tray_app.exe` (tray only, no dashboard window), as designed.
5. **Start Menu shortcut** — present at
   `%APPDATA%\Microsoft\Windows\Start Menu\Programs\StreamGaffer\StreamGaffer.lnk`.
6. **App starts** — launched `tray_app.exe --open-dashboard` the same way the
   installer's launch action does. All three processes came up within 2 seconds:
   tray_app (PID 13544), background (PID 20612), desktop_window (PID 4380),
   started 17:02:47-17:02:49.
7. **Server answers** — background listens on 0.0.0.0:8765 and :8766;
   `http://127.0.0.1:8765/` returned **HTTP 200**.
8. **FFprobe bundle** — `ffprobe\` holds `ffprobe.exe`, the pinned FFmpeg DLLs,
   `FFPROBE-BUNDLE.json`, and the LGPLv3 license notices.

Note: `C:\Program Files\StreamGaffer\` also exists but contains only
`mpv-helper\` — that is the source-install protected-copy folder documented in
`docs\mpv-helper-protected-install.md`, not part of the MSI install.

## Left for the user (cannot be automated) — ALL CONFIRMED PASSED

The user confirmed all three live checks on 28 December 2026:

- **Tray icon**: present in the taskbar notification area, and the
  right-click menu opens. PASSED.
- **Dashboard window**: the `--open-dashboard` launch showed the
  StreamGaffer window/page. PASSED.
- **App starts** (automated above, confirmed live). PASSED.

The installer plan's live-test gate is therefore **passed**. All four chats of
the installer plan are complete: environment (chat 1), build (chat 2), full
automated suite green at `7fc92e4` (chat 3), and live install checks green
(chat 4).

## Remaining risks

- The MSI is unsigned (SmartScreen warnings expected) — carried forward.
- The installed copy was registered under HKLM rather than HKCU, suggesting it
  was installed elevated even though the package is per-user scope. Not a
  blocker for testing; worth noting if a future per-user upgrade behaves
  differently.
- Deeper live behaviour (actual Stremio playback hand-off through the
  elevation helper) has still not been exercised on this PC.

## Next concrete action

The installer plan is complete — automated suite green (chat 3) and live
install checks confirmed by the user (chat 4). The only outstanding step is
pushing `main` (2 commits: `2636814` and `7fc92e4`) when the user decides to.
Nothing has been committed or pushed by this chat.