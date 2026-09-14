# Windows installation foundation

Orion includes a per-user source-install workflow while a signed packaged
installer is being developed. It does not require administrator access and it
does not place private settings in the repository.

From an extracted or cloned Orion folder, double-click `install-orion.cmd`.
The setup process:

1. finds Python 3.12 or newer;
2. creates Orion's private `.venv` environment when needed;
3. installs and verifies the Python requirements;
4. creates an **Orion Home Cinema** Start Menu shortcut;
5. installs Orion's multi-resolution application and tray icon;
6. enables the reversible per-user **Start with Windows** entry by default;
7. records a non-secret installation receipt under `%LOCALAPPDATA%\Orion`;
8. starts the notification-area controller.

StreamGaffer's first renamed release still uses that same `%LOCALAPPDATA%\Orion`
folder. See [legacy compatibility](legacy-compatibility.md). Do not move that
folder by hand. `STREAMGAFFER_DATA_DIR` does not change this receipt path;
it only relocates the optional SoundVolume tools lookup.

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
