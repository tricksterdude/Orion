import os
import shutil
from pathlib import Path


# First renamed release keeps the existing per-user AppData folder for
# installation receipts, so those stay where Orion already put them.
# The optional SoundVolume tools lookup defaults to a StreamGaffer-named
# folder. If that folder is empty and %LOCALAPPDATA%\Orion\tools\ still
# has the helpers, the running app copies those files across once and
# never overwrites files that are already there. STREAMGAFFER_DATA_DIR
# (or legacy ORION_DATA_DIR) still overrides the lookup to any path;
# neither touches installer receipts, Start Menu, or source-tree profiles.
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
