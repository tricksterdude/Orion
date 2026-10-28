# Windows installation foundation

## Internal packaged-build plumbing

`scripts/build-windows-release.ps1` prepares the private-runtime payload used
to test future installer work. It copies only an explicit allowlist of tracked
runtime files, adds the official CPython 3.12 embeddable runtime, installs
hash-pinned Windows wheels, verifies dependency imports and produces a
deterministic ZIP with `SHA256SUMS.txt`.

The build is deliberately marked **internal-only** and **unsigned**. It is not
the private-test installer. Native-window, first-run walkthrough, privacy-safe
diagnostics and the complete installed new-user test remain release gates.
Normal builds require a clean Git tree; `-AllowDirty` is only for local
development previews. Downloaded inputs stay under ignored `build/` folders.

The packaged runtime lives under `runtime/`. The tray prefers that private
runtime when present and otherwise keeps using the source checkout's `.venv`,
so existing developer/source installs continue to work unchanged.

Build an internal payload on x64 Windows with Python 3.12 available to the
build machine:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\build-windows-release.ps1"
```

The resulting application does not require Python on the computer where it is
run. The build-machine requirement is separate from the packaged runtime.

## Existing source-install workflow

Orion includes a per-user source-install workflow while a signed packaged
installer is being developed. It does not require administrator access and it
does not place private settings in the repository.

From an extracted or cloned Orion folder, double-click `install-orion.cmd`.
The setup process:

1. finds Python 3.12 or newer;
2. creates Orion's private `.venv` environment when needed;
3. installs and verifies the Python requirements;
4. creates a **StreamGaffer** Start Menu shortcut (and removes the old
   **Orion Home Cinema** one if an earlier setup made it);
5. installs Orion's multi-resolution application and tray icon;
6. enables the reversible per-user **Start with Windows** entry by default;
7. records a non-secret installation receipt under `%LOCALAPPDATA%\Orion`;
8. starts the notification-area controller.

StreamGaffer's first renamed release still uses that same `%LOCALAPPDATA%\Orion`
folder. See [legacy compatibility](legacy-compatibility.md). Do not move that
folder by hand. `STREAMGAFFER_DATA_DIR` does not change this receipt path; it
only relocates the optional SoundVolume tools lookup, which itself now
defaults to `%LOCALAPPDATA%\StreamGaffer\tools\` rather than the Orion
folder. Existing helpers under `%LOCALAPPDATA%\Orion\tools\` are copied
there once if the StreamGaffer copies are missing. Installer status checks
look at the StreamGaffer folder first, then the Orion folder.

The Start Menu, optional Desktop and Windows-startup entries use a silent
Windows launcher, so opening Orion does not flash a console window. Repair
automatically migrates an enabled legacy startup entry to the silent launcher.
Interactive shortcuts open the homepage on their first launch; automatic
Windows startup keeps Orion available in the tray without opening a browser.

No activation command is required. PowerShell execution-policy restrictions
are handled by the small command wrapper for this Orion script only.

## Repair

Double-click `repair-orion.cmd` after a damaged environment or dependency
change. Repair recreates missing pieces and verifies requirements while
preserving the current startup preference, local profile, encrypted settings,
playback history and recovery data.

The equivalent explicit command is:

```powershell
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\orion-setup.ps1" -Action Repair
```

## Removal

Exit Orion from its tray icon, then double-click `uninstall-orion.cmd`.
Removal deletes Orion's Start Menu/Desktop shortcuts, startup registration and
non-secret installation receipt. It deliberately preserves the source folder,
private Python environment and all local Orion data. This prevents a removal
or repair attempt from silently deleting profiles or encrypted credentials.

## Optional choices

Advanced source installs can use:

```powershell
# Install without automatic Windows startup
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\orion-setup.ps1" -Action Install -Startup Disabled

# Add an optional Desktop shortcut
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\orion-setup.ps1" -Action Install -CreateDesktopShortcut

# Report installation readiness without changing anything
powershell.exe -NoProfile -ExecutionPolicy Bypass -File ".\scripts\orion-setup.ps1" -Action Check
```

Docker, FFprobe, SoundVolumeView and SoundVolumeCommandLine are reported as
optional integration dependencies. Setup does not silently download or accept
third-party licences on the user's behalf.

This workflow is the safe installation foundation. A later signed package can
call the same contracts while adding release downloads, application icons,
upgrade rollback and a conventional Windows uninstaller.

## Private-test MSI (unsigned)

Run `scripts/prepare-nuitka-build-environment.ps1` before the first MSI
build. It verifies the pinned official Python installer, creates an isolated
Python 3.12.10 environment under the ignored `build` directory, and installs
only the exact hash-locked dependencies in
`packaging/windows/nuitka-requirements.lock`. If a different Python 3.12 patch
is already registered for the Windows account, preparation stops instead of
upgrading or replacing it. Use a clean dedicated build account in that case.
Later builds verify this environment and refuse to use the project's mutable
`.venv`.

The MSI product code is worked out by `scripts/build-wix-installer.ps1` from
the version in `config/version.py` (and the fixed upgrade code), so every new
version gets a new product code and rebuilding the same version always gives
the same one. This matters: Windows Installer only upgrades a product whose
product code differs from the installed one. With a fixed code, 0.7.0 refused
to install over 0.6.2 ("Another version of this product is already
installed"), found on the test PC on 5 October 2026. An issued MSI keeps its
identity permanently, and only that exact MSI should be used for its normal
**Repair** path. If the payload or package must change after a candidate has
been installed, advance the MSI product version. Windows can refuse a changed
same-version package, or require an elevated command-line recache that does
not represent the normal user experience.

`scripts/build-wix-installer.ps1` then builds the per-user
`StreamGaffer.msi`. The release manifest records the build Python version,
Nuitka version and lock-file hash as well as the source and MSI hashes.
It is deliberately unsigned. Windows SmartScreen warnings are expected.
The installer shows the private-test licence, lets the user keep the
default folder (`%LOCALAPPDATA%\Programs\StreamGaffer`) or **Browse**
to another folder on the Windows drive, then shows progress and launches
StreamGaffer when it finishes. Running the same MSI while StreamGaffer
is already installed offers **Repair** or **Remove**, then launches
the app after a repair.

A folder on a **different drive** is refused with a short message before
anything is changed. The installer is per-user with no administrator
prompt, and on another drive Windows Installer keeps its rollback files in
a `Config.Msi` folder it cannot secure without administrator rights.
Tester PC evidence: uninstalling from `D:` finished but showed about 159
"Could not set file security" error boxes, one per file. The check is
skipped for repair and uninstall of an existing copy, so an earlier
install on another drive is never blocked from being removed.

Repair and uninstall stop the packaged tray, native window and runtime
in **that install folder** before files are changed, so Windows should
not show a Files in Use prompt. It does not stop a source-install
cinema tray. The notification icon should disappear
with uninstall, then come back after a repair when StreamGaffer launches.

First-run answers, the local profile, encrypted settings, history,
recovery files and tray logs stay under `%LOCALAPPDATA%\Orion`, even
when the program is installed in a different folder. Uninstall removes the
program folder, Start Menu shortcut, `HKCU\Software\StreamGaffer`
values this MSI wrote, and **Start with Windows** only when this MSI
created it. It does **not** delete that Orion AppData folder, so a
reinstall keeps the previous setup. Delete that folder only if you
want a clean first-run on that PC. It also does not delete
`%LOCALAPPDATA%\StreamGaffer\tools\` or a cinema source checkout.

The native window looks for the Microsoft WebView2 Runtime when it
starts. The MSI does **not** run Microsoft's WebView2 setup during
install: that bootstrapper is itself an installer, and Windows cannot
run one MSI inside another. If WebView2 is missing, StreamGaffer still
installs and the dashboard opens in an ordinary browser until WebView2
is installed from Microsoft.

Every installer upgrade increments one of the first three MSI version fields;
same-version replacement is disabled. During a detected major upgrade the MSI
forces every payload file to be written before the earlier product is removed.
This prevents Windows Installer from keeping an older product's
higher-file-version Python runtime registered during costing, skipping the new
runtime, and then deleting the only copy when it removes the old product.

The MSI turns **Start with Windows** on for a new tester (tray only, no
dashboard). If `OrionHomeCinema` is already in the current-user Run key —
as on this cinema PC's source install — the MSI leaves that command
alone. Uninstall removes the Run value only when this MSI created it.
The packaged tray will not overwrite or delete a cinema `wscript`
startup command if someone later uses the tray toggle.
