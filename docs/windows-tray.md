# Windows tray controller

Orion includes a small Windows notification-area controller that remains
available when the local web server is stopped. Its high-DPI-aware native menu
uses Segoe UI Variable Text when available, comfortable spacing, subtle hover
colours, rounded corners and an inline startup indicator to match Orion's
browser interface and modern Windows. Start it silently from the repository
root with:

```powershell
wscript.exe //B //Nologo ".\scripts\orion-launch.vbs"
```

The tray is `scripts/orion-tray.ps1`, which uses Windows' own notification-area
and menu code. The installed program starts it from `tray_app.exe`; a source
checkout starts it with the command above. No third-party tray library is
involved (the earlier Python fallback built on pystray was removed on
7 October 2026, so that LGPL library is no longer in the program).

While a film is playing, the tray shows StreamGaffer's guided spatial-audio
advice as a notification, once per playback session.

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
required. The unsigned private-test MSI uses that same `OrionHomeCinema` value
for new testers. If a source-install cinema launcher is already registered,
the MSI and the packaged tray leave it alone.
