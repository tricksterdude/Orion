# StreamGaffer first-release compatibility

The public product name is StreamGaffer. Persistent Windows identities stay
on the Orion names so current installations keep working. Installation
receipts, shortcuts and `data\` profiles are not moved. The optional
SoundVolume helpers are the one exception: if they already exist under the
legacy Orion tools folder, StreamGaffer copies them into its own tools
folder once so automatic spatial audio keeps working.

## AppData folder

StreamGaffer still uses `%LOCALAPPDATA%\Orion` for installation receipts
written by `install-orion.cmd` / `orion-setup.ps1`.

The optional local tools (SoundVolumeView / SoundVolumeCommandLine) default
to `%LOCALAPPDATA%\StreamGaffer\tools\`. On startup, and again when the
audio helpers are first used, StreamGaffer copies those two tool folders
from `%LOCALAPPDATA%\Orion\tools\` when the StreamGaffer copies are missing.
Existing files at the destination are never overwritten. The installer
status check looks at the StreamGaffer folder first, then the Orion folder.

The installer always writes its receipt to the Orion folder. It does not
read `STREAMGAFFER_DATA_DIR`.

Source-tree profiles, encrypted settings, pairing keys, history and recovery
files remain beside the application in `data\`. Those files are not AppData
and are not relocated by this change.

The unsigned private-test MSI is different: the program stays in the chosen
Programs folder (or a Browse location), and that packaged copy stores its
live profile under `%LOCALAPPDATA%\Orion`. Uninstall removes the program
and this MSI's registry values; it leaves the Orion AppData profile in
place so a reinstall keeps the previous setup.

### Optional tools-folder override

`STREAMGAFFER_DATA_DIR` (legacy alias `ORION_DATA_DIR`) changes where
StreamGaffer looks for the optional SoundVolume tools, away from the
`%LOCALAPPDATA%\StreamGaffer` default - including pointing it back at an
existing `%LOCALAPPDATA%\Orion\tools\` folder from before this change, if
that's where a user already has them. It does **not** move installation
receipts, shortcuts, startup registration, or `data\profile`.

If both variables are set, the StreamGaffer name wins. Empty values are
ignored. An override also skips the automatic Orion-to-StreamGaffer copy.

### Packaged-app AppData shadow copies

Some packaged Windows apps virtualize `%LOCALAPPDATA%`. Writes from those
processes can land under `Packages\<app>\LocalCache\Local\` instead of the
real user folder, while their own directory listings still look successful.
StreamGaffer's running copy is not packaged that way, so it only sees
`%LOCALAPPDATA%\StreamGaffer\tools\` on disk. Confirm the helpers exist at
that real path, not only inside a `LocalCache` shadow copy.

## Command overrides

| Purpose | Preferred variable | Legacy alias |
|---|---|---|
| Docker CLI path | `STREAMGAFFER_DOCKER_CLI` | `ORION_DOCKER_CLI` |
| FFprobe path | `STREAMGAFFER_FFPROBE` | `ORION_FFPROBE` |
| Dashboard URL | `STREAMGAFFER_URL` | `ORION_URL` |
| Optional SoundVolume tools folder | `STREAMGAFFER_DATA_DIR` | `ORION_DATA_DIR` |

Empty values are ignored. The StreamGaffer name is checked first.

## Single-instance lock

The running copy still takes the existing `Local\OrionHomeCinema` mutex so an
older Orion build cannot start beside StreamGaffer. It also takes
`Local\StreamGaffer` so a later renamed lock cannot run beside this build.

Safe stop listens for both `Local\OrionHomeCinemaStop` and
`Local\StreamGafferStop`. Existing tray scripts that signal the Orion event
continue to work.

Startup registration, installer filenames, and launcher scripts are unchanged
in this slice.

## Not in this slice

- Moving AppData to `%LOCALAPPDATA%\StreamGaffer`
- Renaming Python classes or `app/orion*` modules
- Renaming `install-orion.cmd`, tray scripts, or the GitHub repository
