import os
import shutil
import sys
from pathlib import Path


# First renamed release keeps the existing per-user AppData folder for
# installation receipts, so those stay where Orion already put them.
# Packaged MSI installs also keep live profile, encrypted settings,
# history, recovery files and logs there so the program folder only
# holds the application. Source-tree installs still use data\ beside
# the repo. The optional SoundVolume tools lookup defaults to a
# StreamGaffer-named folder. If that folder is empty and
# %LOCALAPPDATA%\Orion\tools\ still has the helpers, the running app
# copies those files across once and never overwrites files that are
# already there. STREAMGAFFER_DATA_DIR (or legacy ORION_DATA_DIR) still
# overrides the tools lookup to any path; it does not move receipts,
# Start Menu, or profiles.
LEGACY_APPDATA_NAME = "Orion"
APPDATA_NAME = LEGACY_APPDATA_NAME
DEFAULT_DATA_DIRECTORY_NAME = "StreamGaffer"

DEFAULT_DASHBOARD_URL = "http://127.0.0.1:8765"

LEGACY_INSTANCE_MUTEX = "Local\\OrionHomeCinema"
INSTANCE_MUTEX = "Local\\StreamGaffer"
INSTANCE_MUTEX_NAMES = (
    LEGACY_INSTANCE_MUTEX,
    INSTANCE_MUTEX,
)

LEGACY_STOP_EVENT = "Local\\OrionHomeCinemaStop"
STOP_EVENT = "Local\\StreamGafferStop"
STOP_EVENT_NAMES = (
    LEGACY_STOP_EVENT,
    STOP_EVENT,
)

LEGACY_TRAY_MUTEX = "Local\\OrionHomeCinemaTray"
TRAY_MUTEX = "Local\\StreamGafferTray"
TRAY_MUTEX_NAMES = (
    LEGACY_TRAY_MUTEX,
    TRAY_MUTEX,
)

# Signalled by the restart helper once a replacement runtime is
# confirmed actually answering requests, so a native window left open
# through a dashboard or phone restart (see keep_window_through_restart
# in app/lifecycle.py) reloads itself instead of sitting on a dead page.
# New in this version - no legacy name needed.
WINDOW_RELOAD_EVENT = "Local\\StreamGafferWindowReload"

DOCKER_CLI_VARIABLES = (
    "STREAMGAFFER_DOCKER_CLI",
    "ORION_DOCKER_CLI",
)
FFPROBE_VARIABLES = (
    "STREAMGAFFER_FFPROBE",
    "ORION_FFPROBE",
)
DASHBOARD_URL_VARIABLES = (
    "STREAMGAFFER_URL",
    "ORION_URL",
)
DATA_DIRECTORY_VARIABLES = (
    "STREAMGAFFER_DATA_DIR",
    "ORION_DATA_DIR",
)
FIREBASE_SERVICE_ACCOUNT_VARIABLES = (
    "STREAMGAFFER_FIREBASE_CREDENTIALS",
    "ORION_FIREBASE_CREDENTIALS",
)
SOUND_VOLUME_TOOL_DIRECTORIES = (
    Path("tools") / "SoundVolumeView",
    Path("tools") / "SoundVolumeCommandLine",
)
SOUND_VOLUME_HELPERS = (
    Path("tools") / "SoundVolumeView" / "SoundVolumeView.exe",
    Path("tools") / "SoundVolumeCommandLine" / "svcl.exe",
)


def environment_value(*names):

    for name in names:

        raw = os.environ.get(name)

        if raw is None:
            continue

        value = str(raw).strip().strip('"')

        if value:
            return value

    return None


def docker_cli_override():

    return environment_value(*DOCKER_CLI_VARIABLES)


def ffprobe_override():

    return environment_value(*FFPROBE_VARIABLES)


def firebase_service_account_path():

    return environment_value(*FIREBASE_SERVICE_ACCOUNT_VARIABLES)


def dashboard_url():

    return (
        environment_value(*DASHBOARD_URL_VARIABLES)
        or DEFAULT_DASHBOARD_URL
    )


def _local_app_data_root():

    configured = os.environ.get("LOCALAPPDATA")

    if configured:

        return Path(configured)

    return Path.home() / "AppData" / "Local"


def legacy_appdata_directory():

    return _local_app_data_root() / LEGACY_APPDATA_NAME


def default_data_directory():

    return _local_app_data_root() / DEFAULT_DATA_DIRECTORY_NAME


def local_data_directory():

    override = environment_value(*DATA_DIRECTORY_VARIABLES)

    if override:
        return Path(override)

    return default_data_directory()


def legacy_appdata_present():

    try:
        return legacy_appdata_directory().is_dir()
    except OSError:
        return False


def using_legacy_appdata_location():

    return local_data_directory() == legacy_appdata_directory()


def running_packaged_install(argv0=None, packaged=None):

    if packaged is not None:
        return bool(packaged)

    if getattr(sys, "frozen", False):
        return True

    return Path(argv0 or sys.argv[0]).suffix.casefold() == ".exe"


def user_data_root(project_root=None, packaged=None, argv0=None):

    source_root = Path(
        project_root
        if project_root is not None
        else Path(__file__).resolve().parents[1]
    )

    if running_packaged_install(argv0=argv0, packaged=packaged):
        return legacy_appdata_directory()

    return source_root


def prepare_user_data_root(project_root=None, packaged=None, argv0=None):

    root = user_data_root(
        project_root=project_root,
        packaged=packaged,
        argv0=argv0,
    )

    try:
        root.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass

    return root


def migrate_install_folder_user_data(install_root, user_root):

    source_root = Path(install_root)
    destination_root = Path(user_root)
    copied = []

    try:
        if source_root.resolve() == destination_root.resolve():
            return copied
    except OSError:
        return copied

    for name in ("data", "logs"):
        source = source_root / name

        try:
            if not source.is_dir():
                continue
        except OSError:
            continue

        copied.extend(
            _copy_missing_files(source, destination_root / name)
        )

    return copied


def _copy_missing_files(source, destination):

    copied = []

    try:
        destination.mkdir(parents=True, exist_ok=True)
        children = list(source.iterdir())
    except OSError:
        return copied

    for item in children:

        target = destination / item.name

        try:
            if item.is_dir():
                copied.extend(_copy_missing_files(item, target))
                continue

            if not item.is_file() or target.exists():
                continue

            shutil.copy2(item, target)
        except OSError:
            continue

        copied.append(target)

    return copied


def migrate_legacy_sound_volume_tools():

    # Only the default StreamGaffer tools folder is filled from an
    # existing Orion\tools copy. An explicit STREAMGAFFER_DATA_DIR or
    # ORION_DATA_DIR override is left alone. Files already at the
    # destination are never overwritten. This must run in the real
    # StreamGaffer process: packaged-app LOCALAPPDATA virtualization
    # can hide a private shadow copy from other tools.

    if environment_value(*DATA_DIRECTORY_VARIABLES):
        return []

    source_root = legacy_appdata_directory()
    destination_root = default_data_directory()
    copied = []

    for relative_directory in SOUND_VOLUME_TOOL_DIRECTORIES:

        source_directory = source_root / relative_directory
        destination_directory = destination_root / relative_directory

        try:
            if not source_directory.is_dir():
                continue
        except OSError:
            continue

        try:
            destination_directory.mkdir(parents=True, exist_ok=True)
        except OSError:
            continue

        try:
            children = list(source_directory.iterdir())
        except OSError:
            continue

        for source in children:

            if not source.is_file():
                continue

            destination = destination_directory / source.name

            try:
                if destination.exists():
                    continue
                shutil.copy2(source, destination)
            except OSError:
                continue

            copied.append(destination)

    return copied


def compatibility_status():

    data_directory = local_data_directory()

    return {
        "policy": "streamgaffer_tools_default",
        "data_directory": str(data_directory),
        "legacy_directory": str(legacy_appdata_directory()),
        "legacy_directory_present": legacy_appdata_present(),
        "using_legacy_location": using_legacy_appdata_location(),
        "instance_mutex_names": list(INSTANCE_MUTEX_NAMES),
        "stop_event_names": list(STOP_EVENT_NAMES),
    }
