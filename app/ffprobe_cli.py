import os
import shutil
import subprocess
import sys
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


def _existing_candidates():

    configured = ffprobe_override()

    if configured:

        yield Path(configured)

    bundled = bundled_ffprobe_path()

    if bundled is not None:

        yield bundled

    resolved = (
        shutil.which("ffprobe.exe")
        or shutil.which("ffprobe")
    )

    if resolved:

        yield Path(resolved)

    yield from _candidate_paths()


def _runs(path):

    # A file can exist and still be unusable, such as a stale app
    # execution alias stub. A timeout is not treated as broken: the
    # first launch of a new executable can be held up by antivirus
    # inspection, and Diagnostics has its own retry for that.
    try:

        result = subprocess.run(
            [str(path), "-version"],
            capture_output=True,
            timeout=5,
            creationflags=getattr(
                subprocess,
                "CREATE_NO_WINDOW",
                0,
            ),
        )

    except subprocess.TimeoutExpired:

        return True

    except (OSError, subprocess.SubprocessError):

        return False

    return result.returncode == 0


def _resolve_ffprobe():

    first_existing = None

    for candidate in _existing_candidates():

        try:

            if not candidate.is_file():

                continue

            resolved = str(candidate.resolve())

        except OSError:

            continue

        if first_existing is None:

            first_existing = resolved

        if _runs(resolved):

            return resolved, True

    # Nothing verified. Hand back the first real file so Diagnostics
    # reports its actual failure, but do not remember it.
    return first_existing or "ffprobe", False


_resolved_ffprobe = None


def ffprobe_executable():

    # A resolved path is reused only while its file still exists. An
    # upgrade, repair or antivirus quarantine can remove it mid-run, so
    # it is looked up again instead of staying pointed at a dead path.
    # Only a copy that actually ran is remembered, so a broken one is
    # skipped and a working copy installed later is found without a
    # restart.
    global _resolved_ffprobe

    if _resolved_ffprobe is not None:

        try:

            if Path(_resolved_ffprobe).is_file():

                return _resolved_ffprobe

        except OSError:

            pass

        _resolved_ffprobe = None

    resolved, verified = _resolve_ffprobe()

    if verified:

        _resolved_ffprobe = resolved

    return resolved


def _clear_ffprobe_cache():

    global _resolved_ffprobe

    _resolved_ffprobe = None


ffprobe_executable.cache_clear = _clear_ffprobe_cache
