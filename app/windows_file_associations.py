import subprocess
from pathlib import Path

DUMMY_FILENAME = "streamgaffer-player-association.m3u"

# A playlist with no real entries - exists only so Windows has a real
# .m3u file to open the native "Open with" dialog against. Nothing in
# StreamGaffer ever reads this file back.
_PLACEHOLDER_CONTENT = (
    "#EXTM3U\n"
    "# StreamGaffer placeholder file, used only to open Windows' own "
    "\"Open with\" dialog so a player can be chosen for .m3u files. "
    "Safe to delete - StreamGaffer recreates it if it's needed again.\n"
)


class FileAssociationPickerError(RuntimeError):
    pass


def open_m3u_player_picker(user_data_root, runner=None):
    """Opens Windows' own "Open with" dialog for a .m3u file.

    This is the exact same dialog a person gets by right-clicking a
    .m3u file in File Explorer and choosing "Open with" - Richard did
    this by hand 2026-10-01 to make MPC-HC handle Stremio's playlist
    handoff, after finding Windows' Default Apps settings page only
    ever offered mpv as a choice (most media players, MPC-HC/MPC-BE
    included, never register themselves as able to open .m3u files,
    even though they can play one if handed it directly - only the
    "Open with -> choose another app -> browse" path gets around that).

    StreamGaffer deliberately never writes the file-association
    registry itself. Windows has protected the per-user "UserChoice"
    key with a hash specifically to stop programs silently hijacking a
    file association since Windows 8, and that protection has only
    gotten stricter since (Windows 10 1703+ and Windows 11 largely
    ignore a UserChoice entry a program writes itself, even with a
    correctly-shaped hash) - so a direct registry write would be both
    a step outside what StreamGaffer should be changing unasked and,
    separately, likely just wouldn't work. Opening the real system
    dialog and letting the choice be made there is the only honest,
    reliably-working option.
    """

    runner = runner or subprocess.Popen

    directory = Path(user_data_root) / "file-associations"

    try:
        directory.mkdir(parents=True, exist_ok=True)
        placeholder = directory / DUMMY_FILENAME

        if not placeholder.is_file():
            placeholder.write_text(
                _PLACEHOLDER_CONTENT, encoding="utf-8"
            )
    except OSError as error:
        raise FileAssociationPickerError(
            "StreamGaffer could not create the placeholder file "
            "needed to open Windows' player picker."
        ) from error

    try:
        runner(
            [
                "rundll32.exe",
                "shell32.dll,OpenAs_RunDLL",
                str(placeholder),
            ]
        )
    except (OSError, subprocess.SubprocessError) as error:
        raise FileAssociationPickerError(
            "StreamGaffer could not open Windows' player picker."
        ) from error
