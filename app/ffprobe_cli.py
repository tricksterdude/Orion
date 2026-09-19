import os
import shutil
import sys
from functools import lru_cache
from pathlib import Path

from app.product_identity import (
    ffprobe_override,
    running_packaged_install,
)

try:

    import winreg

except ImportError:

    winreg = None


def _registry_path():

    if winreg is None:

        return None

    values = []

    locations = (
        (
            winreg.HKEY_LOCAL_MACHINE,
            (
                r"SYSTEM\CurrentControlSet\Control"
                r"\Session Manager\Environment"
            ),
        ),
        (
            winreg.HKEY_CURRENT_USER,
            "Environment",
        ),
    )

    for root, key_path in locations:

        try:

            with winreg.OpenKey(
                root,
                key_path,
            ) as key:

                value, _ = winreg.QueryValueEx(
                    key,
                    "Path",
                )

                values.append(
                    os.path.expandvars(
                        str(value)
                    )
                )

        except OSError:

            continue

    if not values:

        return None

    return os.pathsep.join(values)


FFPROBE_BUNDLE_DIRECTORY = "ffprobe"


def bundled_ffprobe_path(argv0=None, packaged=None):

    executable = argv0 or sys.argv[0]

    if not running_packaged_install(
        argv0=executable,
        packaged=packaged,
    ):

        return None

    return (
        Path(executable).resolve().parent
        / FFPROBE_BUNDLE_DIRECTORY
        / "ffprobe.exe"
    )


def bundled_ffprobe_missing(argv0=None, packaged=None):

    # An explicit override is intentional and must not be described as
    # damage to an otherwise packaged installation.
    if ffprobe_override():

        return False

    candidate = bundled_ffprobe_path(
        argv0=argv0,
        packaged=packaged,
    )

    if candidate is None:

        return False

    try:

        return not candidate.is_file()

    except OSError:

        return True


def _candidate_paths():

    local_app_data_roots = []

    configured_local_app_data = os.environ.get(
        "LOCALAPPDATA"
    )

    if configured_local_app_data:

        local_app_data_roots.append(
            Path(configured_local_app_data)
        )

    local_app_data_roots.append(
        Path.home()
        / "AppData"
        / "Local"
    )

    for local_app_data in dict.fromkeys(
        local_app_data_roots
    ):

        yield (
            local_app_data
            / "Microsoft"
            / "WinGet"
            / "Links"
            / "ffprobe.exe"
        )

    program_files_roots = {
        os.environ.get("ProgramFiles"),
        os.environ.get("ProgramW6432"),
        r"C:\Program Files",
    }

    for root in program_files_roots:

        if root:

            yield (
                Path(root)
                / "ffmpeg"
                / "bin"
                / "ffprobe.exe"
            )

    chocolatey_install = os.environ.get(
        "ChocolateyInstall",
        r"C:\ProgramData\chocolatey",
    )

    yield (
        Path(chocolatey_install)
        / "bin"
        / "ffprobe.exe"
    )

    registry_path = _registry_path()

    if registry_path:

        resolved = shutil.which(
            "ffprobe.exe",
            path=registry_path,
        )

        if resolved:

            yield Path(resolved)


@lru_cache(maxsize=1)
def ffprobe_executable():

    configured = ffprobe_override()

    if configured:

        candidate = Path(configured)

        try:

            if candidate.is_file():

                return str(candidate.resolve())

        except OSError:

            pass

    bundled = bundled_ffprobe_path()

    if bundled is not None:

        try:

            if bundled.is_file():

                return str(bundled.resolve())

        except OSError:

            pass

    resolved = (
        shutil.which("ffprobe.exe")
        or shutil.which("ffprobe")
    )

    if resolved:

        return str(Path(resolved).resolve())

    for candidate in _candidate_paths():

        try:

            if candidate.is_file():

                return str(candidate.resolve())

        except OSError:

            continue

    return "ffprobe"
