# StreamGaffer first-release compatibility

The public product name is StreamGaffer. This slice does **not** move or
copy existing user data. Persistent Windows identities stay on the Orion
names so current installations keep working.

## Data directory

StreamGaffer still uses `%LOCALAPPDATA%\Orion` for:

- installation receipts
- optional local tools (SoundVolumeView / SoundVolumeCommandLine)
- any other files already stored in that folder

Source-tree profiles remain in `data/profile` beside the application. Those
files are not AppData and are not relocated by this change.

Override only when you intentionally want a different folder:

- `STREAMGAFFER_DATA_DIR` (preferred)
- `ORION_DATA_DIR` (legacy alias)

If both are set, the StreamGaffer variable wins. The override is used as-is;
this release does not copy a legacy folder into a new StreamGaffer folder.

## Command overrides

| Purpose | Preferred variable | Legacy alias |
|---|---|---|
| Docker CLI path | `STREAMGAFFER_DOCKER_CLI` | `ORION_DOCKER_CLI` |
| FFprobe path | `STREAMGAFFER_FFPROBE` | `ORION_FFPROBE` |
| Dashboard URL | `STREAMGAFFER_URL` | `ORION_URL` |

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
