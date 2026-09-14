import os
from pathlib import Path


# First renamed release keeps the existing per-user AppData folder so
# installation receipts and optional SoundVolume tools stay where Orion
# already put them. STREAMGAFFER_DATA_DIR only relocates that tools
# lookup; it does not change installer receipts, Start Menu, or
# source-tree profiles.
LEGACY_APPDATA_NAME = "Orion"
APPDATA_NAME = LEGACY_APPDATA_NAME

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


def local_data_directory():

    override = environment_value(*DATA_DIRECTORY_VARIABLES)

    if override:
        return Path(override)

    return legacy_appdata_directory()


def legacy_appdata_present():

    try:
        return legacy_appdata_directory().is_dir()
    except OSError:
        return False


def using_legacy_appdata_location():

    return local_data_directory() == legacy_appdata_directory()


def compatibility_status():

    data_directory = local_data_directory()

    return {
        "policy": "retain_legacy_appdata",
        "data_directory": str(data_directory),
        "legacy_directory": str(legacy_appdata_directory()),
        "legacy_directory_present": legacy_appdata_present(),
        "using_legacy_location": using_legacy_appdata_location(),
        "instance_mutex_names": list(INSTANCE_MUTEX_NAMES),
        "stop_event_names": list(STOP_EVENT_NAMES),
    }
