# Installer-plan chat 1 handoff — 28 December 2026 (build environment)

## Purpose of this chat

Chat 1 of 4 in the installer plan. Job: confirm the build environment is ready,
nothing else. No code changes, no commits, no pushes, no full test suite
(that is chat 3's job).

## Repo state

- Branch: `main`, 2 commits ahead of `origin/main`. Latest commit `7fc92e4`
  (Nuvio detection rework). Nothing pushed.
- Working tree: clean. The only untracked file is `.clineignore`, which was
  pre-existing and left untouched. All temporary helper files created during
  this chat (`.env*_out.txt`, `.vs_watch*.ps1`, watcher output) were deleted.
- Baseline confirmed green earlier in this chat: ruff lint + syntax pass.
  Full test suite intentionally NOT run here.

## Visual Studio 2022 Build Tools — CONFIRMED INSTALLED

- Path: `C:\Program Files (x86)\Microsoft Visual Studio\2022\BuildTools`
- vswhere reports: Build Tools 17.14.47+38010.16, `isComplete: 1`,
  `isLaunchable: 1`, `isRebootRequired: 0`.
- VCTools component requirement
  (`Microsoft.VisualStudio.Component.VC.Tools.x86.x64`) is satisfied.
- `VC\Auxiliary\Build\vcvars64.bat` present.
- MSVC toolset 14.44.35207 installed; `cl.exe` present for Hostx64/x64,
  Hostx64/x86 and Hostx86/x64.
- MSBuild present at `MSBuild\Current\bin\MSBuild.exe`.
- Windows SDK 10.0.26100.0 present (headers + `bin\10.0.26100.0\x64`).
- Installer log closed with `Exit Code: 0`. No reboot required.

### Installer flag gotcha (important for any future repair run)

Earlier attempts failed because this `setup.exe` strictly parses double-dash
options and forwards arguments verbatim:

- `/quiet` is silently ignored (telemetry shows `quiet : False`), so
  `--norestart` then errors: "--norestart requires either --quiet or
  --passive to also be specified."
- `--nologo` is rejected outright.
- The working command line was:
  `vs_BuildTools.exe --quiet --wait --add Microsoft.VisualStudio.Workload.VCTools --includeRecommended --norestart`
  (no `--nologo`). If a repair is ever needed, use double-dash forms only.

## .NET SDK — CONFIRMED INSTALLED (private, .NET 8)

- Location: `C:\Users\young\AppData\Local\Microsoft\dotnet`
- SDK version: **8.0.428**. `dotnet --version` returns `8.0.428`.
- There is NO machine-wide install (`C:\Program Files\dotnet` does not exist)
  and `dotnet` is NOT on PATH.
- Gotcha: without `DOTNET_ROOT` set, the private `dotnet.exe` reports
  "No .NET SDKs were found" even when invoked by full path. A persistent
  **user-level** `DOTNET_ROOT` was set to
  `C:\Users\young\AppData\Local\Microsoft\dotnet` during this chat.
- Consequence for later chats: open a NEW shell (so the user env var is
  picked up), or set `$env:DOTNET_ROOT` in-session before calling
  `%LOCALAPPDATA%\Microsoft\dotnet\dotnet.exe`.

## Verification evidence

- vswhere product dump, VCTools requirement check, vcvars/MSBuild/SDK/cl.exe
  path checks, installer log tails, and dotnet version probe all passed at
  ~15:55–15:56 local time on 28/12/2026. Raw outputs are in
  `%TEMP%\orion_verify1.txt`, `orion_verify2.txt`, `orion_dotnet_probe.txt`,
  `orion_final.txt`, `orion_reco.txt` (temp only, not in the repo).
- No installer or watcher processes remain running.

## Remaining risks / notes

- `devenv.exe` is absent — expected for Build Tools; not a fault.
- vswhere's `properties_includeRecommended: 0` property is misleading; the
  actual recommended-component artifacts (Windows SDK, MSBuild, VCTools) are
  all present and verified by path.
- If a future build needs an extra component, repair via `setup.exe` using
  the double-dash flag forms noted above (requires UAC click by the user).
- Full test suite has not been run — that is chat 3's job.

## Next concrete action

Continue the installer plan in the next chat. The environment is ready:
Build Tools with VCTools + MSBuild + Windows SDK 10.0.26100.0, and .NET SDK
8.0.428 (private, `DOTNET_ROOT` set at user level). Do not push anything;
run the full suite only in chat 3.