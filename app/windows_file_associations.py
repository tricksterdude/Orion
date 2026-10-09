import subprocess
from pathlib import Path

try:  # Windows only; tests pass their own stand-in.
    import winreg
except ImportError:  # pragma: no cover
    winreg = None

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


# Newer Windows 11 builds keep the choice the person made in "Open with"
# under UserChoiceLatest and leave the old UserChoice record behind with its
# old program (test PC, 8 October 2026: Windows showed VLC, UserChoice still
# said mpv). The newer record wins when it exists.
_M3U_CHOICE_KEYS = (
    # Windows 11 puts the value one level down: a key called ProgId inside
    # UserChoiceLatest, holding a value also called ProgId (seen on the test PC).
    r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts"
    r"\.m3u\UserChoiceLatest\ProgId",
    r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts"
    r"\.m3u\UserChoiceLatest",
    r"Software\Microsoft\Windows\CurrentVersion\Explorer\FileExts"
    r"\.m3u\UserChoice",
)


def m3u_default_application(registry=None):
    """What Windows opens .m3u files with, as the text Windows records for
    it (for a program chosen with "Open with" this is
    "Applications\\mpc-hc64.exe"), or None if it cannot be read.

    Read-only. Stremio hands its films to whatever this names, so a guide
    can tell whether the choice a person made in Windows' own dialog really
    took (the Windows 11 dialog sometimes offers only "Just once").
    """

    registry = registry if registry is not None else winreg

    if registry is None:
        return None

    for key_path in _M3U_CHOICE_KEYS:
        try:
            with registry.OpenKey(
                registry.HKEY_CURRENT_USER, key_path
            ) as key:
                value, _kind = registry.QueryValueEx(key, "ProgId")
        except OSError:
            continue

        text = str(value).strip()

        if text:
            return text

    return None