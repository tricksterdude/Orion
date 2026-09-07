# Windows tray controller

Orion includes a small Windows notification-area controller that remains
available when the local web server is stopped. Start it from the repository
root with:

```powershell
Start-Process powershell.exe -ArgumentList '-NoProfile -WindowStyle Hidden -ExecutionPolicy Bypass -File ".\scripts\orion-tray.ps1"' -WorkingDirectory (Get-Location) -WindowStyle Hidden
```

Left-clicking the icon opens Orion. Right-clicking provides a compact menu:

- Open Orion
- Launch Stremio (when installed)
- Launch Nuvio (when installed)
- Start or restart Orion
- Stop Orion
- Start with Windows
- Exit Orion

Stop, restart and exit are cooperative operations. The tray signals the
running Orion process and waits while Orion restores any active display mode,
Windows spatial-audio format and reversible AVR state. It does not terminate
Python forcibly.

`Stop Orion` leaves the tray controller available, so Orion can be started
again without a terminal. `Exit Orion` safely stops Orion and removes the tray
controller. Starting a second tray controller opens the existing Orion
dashboard instead of creating a duplicate icon.

Player actions are sent back through the running Orion service. This preserves
Stremio's required monitoring flags, Nuvio's local playback bridge and Orion's
safe AVR preparation. The current menu supports Stremio and Nuvio; the player
catalog is deliberately structured so more adapters can be added later.

The optional Start with Windows item creates only a per-user Run entry under
`HKEY_CURRENT_USER`. Clearing the item removes it. Administrator access is not
required.
