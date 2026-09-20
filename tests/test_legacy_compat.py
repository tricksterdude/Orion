import os
from pathlib import Path
from tempfile import TemporaryDirectory

from app.docker_cli import docker_executable
from app.ffprobe_cli import ffprobe_executable
from app.product_identity import (
    DEFAULT_DATA_DIRECTORY_NAME,
    INSTANCE_MUTEX_NAMES,
    LEGACY_APPDATA_NAME,
    LEGACY_INSTANCE_MUTEX,
    SOUND_VOLUME_HELPERS,
    STOP_EVENT_NAMES,
    compatibility_status,
    dashboard_url,
    docker_cli_override,
    environment_value,
    ffprobe_override,
    local_data_directory,
    migrate_legacy_sound_volume_tools,
    user_data_root,
    migrate_install_folder_user_data,
)
from app.single_instance import (
    acquire_single_instance,
    release_single_instance,
)


print("=" * 60)
print("STREAMGAFFER LEGACY COMPATIBILITY TEST")
print("=" * 60)
print()


original_environment = os.environ.copy()


def restore_environment():

    os.environ.clear()
    os.environ.update(original_environment)
    docker_executable.cache_clear()
    ffprobe_executable.cache_clear()


class FakeKernel:

    ERROR_ALREADY_EXISTS = 183

    def __init__(self, busy_names=()):

        self.busy_names = set(busy_names)
        self.created = []
        self.closed = []
        self.last_error = 0
        self.next_handle = 1

    def CreateMutexW(self, _security, _owner, name):

        handle = self.next_handle
        self.next_handle += 1
        self.created.append(name)

        if name in self.busy_names:
            self.last_error = self.ERROR_ALREADY_EXISTS
        else:
            self.last_error = 0
            self.busy_names.add(name)

        return handle

    def GetLastError(self):

        return self.last_error

    def CloseHandle(self, handle):

        self.closed.append(handle)
        return True


try:

    restore_environment()

    os.environ.pop("STREAMGAFFER_DOCKER_CLI", None)
    os.environ["ORION_DOCKER_CLI"] = r"C:\legacy\docker.exe"

    assert docker_cli_override() == r"C:\legacy\docker.exe"

    os.environ["STREAMGAFFER_DOCKER_CLI"] = r"C:\new\docker.exe"

    assert docker_cli_override() == r"C:\new\docker.exe"

    os.environ["STREAMGAFFER_DOCKER_CLI"] = "   "

    assert docker_cli_override() == r"C:\legacy\docker.exe"

    print("✓ Docker CLI prefers STREAMGAFFER_* then ORION_*")

    os.environ.pop("STREAMGAFFER_FFPROBE", None)
    os.environ["ORION_FFPROBE"] = r"C:\legacy\ffprobe.exe"

    assert ffprobe_override() == r"C:\legacy\ffprobe.exe"

    os.environ["STREAMGAFFER_FFPROBE"] = r"C:\new\ffprobe.exe"

    assert ffprobe_override() == r"C:\new\ffprobe.exe"

    print("✓ FFprobe prefers STREAMGAFFER_* then ORION_*")

    os.environ.pop("STREAMGAFFER_URL", None)
    os.environ.pop("ORION_URL", None)

    assert dashboard_url() == "http://127.0.0.1:8765"

    os.environ["ORION_URL"] = "http://127.0.0.1:9000"
    os.environ["STREAMGAFFER_URL"] = "http://127.0.0.1:9100"

    assert dashboard_url() == "http://127.0.0.1:9100"

    print("✓ Dashboard URL aliases keep the default port")

    with TemporaryDirectory() as directory:

        local_app_data = Path(directory) / "Local"
        local_app_data.mkdir()
        legacy = local_app_data / LEGACY_APPDATA_NAME
        legacy.mkdir()
        (legacy / "tools").mkdir()
        default_tools_directory = (
            local_app_data / DEFAULT_DATA_DIRECTORY_NAME
        )

        os.environ["LOCALAPPDATA"] = str(local_app_data)
        os.environ.pop("STREAMGAFFER_DATA_DIR", None)
        os.environ.pop("ORION_DATA_DIR", None)

        assert local_data_directory() == default_tools_directory

        status = compatibility_status()

        assert status["policy"] == "streamgaffer_tools_default"
        assert status["using_legacy_location"] is False
        assert status["legacy_directory_present"] is True
        assert Path(status["data_directory"]) == default_tools_directory

        print(
            "✓ SoundVolume tools default to "
            "%LOCALAPPDATA%\\StreamGaffer unless overridden"
        )

        override = Path(directory) / "custom-data"
        os.environ["ORION_DATA_DIR"] = str(legacy)
        os.environ["STREAMGAFFER_DATA_DIR"] = str(override)

        assert local_data_directory() == override
        assert compatibility_status()["using_legacy_location"] is False

        os.environ.pop("STREAMGAFFER_DATA_DIR", None)

        assert local_data_directory() == legacy
        assert compatibility_status()["using_legacy_location"] is True

        print(
            "✓ STREAMGAFFER_DATA_DIR then ORION_DATA_DIR can still "
            "point the tools lookup back at the legacy Orion folder"
        )

        assert legacy.is_dir()
        assert (legacy / "tools").is_dir()

        print("✓ Legacy AppData folder is detected and left in place")

        os.environ.pop("ORION_DATA_DIR", None)
        os.environ.pop("STREAMGAFFER_DATA_DIR", None)

        view_source = (
            legacy / "tools" / "SoundVolumeView" / "SoundVolumeView.exe"
        )
        command_source = (
            legacy
            / "tools"
            / "SoundVolumeCommandLine"
            / "svcl.exe"
        )
        view_source.parent.mkdir(parents=True)
        command_source.parent.mkdir(parents=True)
        view_source.write_bytes(b"view-helper")
        command_source.write_bytes(b"command-helper")
        (view_source.parent / "readme.txt").write_text("keep me")

        copied = migrate_legacy_sound_volume_tools()

        view_destination = (
            default_tools_directory
            / "tools"
            / "SoundVolumeView"
            / "SoundVolumeView.exe"
        )
        command_destination = (
            default_tools_directory
            / "tools"
            / "SoundVolumeCommandLine"
            / "svcl.exe"
        )

        assert view_destination.read_bytes() == b"view-helper"
        assert command_destination.read_bytes() == b"command-helper"
        assert (
            view_destination.parent / "readme.txt"
        ).read_text() == "keep me"
        assert SOUND_VOLUME_HELPERS[0].name == "SoundVolumeView.exe"
        assert {path.name for path in copied} >= {
            "SoundVolumeView.exe",
            "svcl.exe",
            "readme.txt",
        }

        view_destination.write_bytes(b"already-present")
        second_copy = migrate_legacy_sound_volume_tools()

        assert view_destination.read_bytes() == b"already-present"
        assert second_copy == []

        print(
            "✓ Missing StreamGaffer SoundVolume helpers are copied "
            "from Orion tools and never overwritten"
        )

        os.environ["STREAMGAFFER_DATA_DIR"] = str(
            Path(directory) / "custom-tools"
        )
        skipped = migrate_legacy_sound_volume_tools()
        os.environ.pop("STREAMGAFFER_DATA_DIR", None)

        assert skipped == []

        print("✓ An explicit tools-folder override skips the automatic copy")

    assert INSTANCE_MUTEX_NAMES[0] == LEGACY_INSTANCE_MUTEX
    assert "Local\\StreamGaffer" in INSTANCE_MUTEX_NAMES
    assert "Local\\OrionHomeCinemaStop" in STOP_EVENT_NAMES
    assert "Local\\StreamGafferStop" in STOP_EVENT_NAMES

    print("✓ New and legacy instance locks are both registered")

    kernel = FakeKernel()
    handles = acquire_single_instance(kernel32=kernel)

    assert handles == [1, 2]
    assert kernel.created == list(INSTANCE_MUTEX_NAMES)

    release_single_instance(handles, kernel32=kernel)

    assert kernel.closed == [1, 2]

    print("✓ Fresh start acquires both mutex names")

    busy_legacy = FakeKernel(busy_names={LEGACY_INSTANCE_MUTEX})
    rejected = acquire_single_instance(kernel32=busy_legacy)

    assert rejected is None
    assert busy_legacy.created[0] == LEGACY_INSTANCE_MUTEX

    print("✓ A running Orion build still blocks StreamGaffer")

    busy_new = FakeKernel(busy_names={"Local\\StreamGaffer"})
    rejected_new = acquire_single_instance(kernel32=busy_new)

    assert rejected_new is None
    assert busy_new.closed

    print("✓ A StreamGaffer lock also blocks a second copy")

    assert environment_value("MISSING") is None

    with TemporaryDirectory() as directory:

        local_app_data = Path(directory) / "Local"
        os.environ["LOCALAPPDATA"] = str(local_app_data)
        source = Path(directory) / "repo"
        assert user_data_root(
            project_root=source,
            packaged=False,
        ) == source
        assert user_data_root(
            project_root=source,
            packaged=True,
        ) == local_app_data / LEGACY_APPDATA_NAME

        install = Path(directory) / "Programs" / "StreamGaffer"
        profile = install / "data" / "profile"
        profile.mkdir(parents=True)
        (profile / "setup.json").write_text("{}", encoding="utf-8")
        (install / "logs").mkdir()
        (install / "logs" / "orion.log").write_text(
            "old",
            encoding="utf-8",
        )
        user = local_app_data / LEGACY_APPDATA_NAME
        copied = migrate_install_folder_user_data(install, user)
        assert (user / "data" / "profile" / "setup.json").read_text(
            encoding="utf-8"
        ) == "{}"
        assert (user / "logs" / "orion.log").read_text(
            encoding="utf-8"
        ) == "old"
        assert copied
        (user / "data" / "profile" / "setup.json").write_text(
            "kept",
            encoding="utf-8",
        )
        (profile / "setup.json").write_text("newer", encoding="utf-8")
        migrate_install_folder_user_data(install, user)
        assert (user / "data" / "profile" / "setup.json").read_text(
            encoding="utf-8"
        ) == "kept"

    print("✓ Packaged user data lives in AppData and migrates once")

    docs = (
        Path(__file__).resolve().parents[1]
        / "docs"
        / "legacy-compatibility.md"
    ).read_text(encoding="utf-8")
    assert "STREAMGAFFER_DATA_DIR" in docs
    assert "does not" in docs
    assert "SoundVolume" in docs
    assert "install-orion.cmd" in docs
    assert "LocalCache" in docs
    assert "copies them into its own tools" in docs
    assert "%LOCALAPPDATA%\\Orion" in docs or "`%LOCALAPPDATA%\\Orion`" in docs
    assert "unsigned private-test MSI" in docs

    routes = (
        Path(__file__).resolve().parents[1]
        / "app"
        / "api"
        / "routes.py"
    ).read_text(encoding="utf-8")
    assert "Choose a StreamGaffer profile JSON file." in routes
    assert "Choose an StreamGaffer" not in routes

    print("✓ Tools-folder override is documented as narrower than the installer")
    print("✓ Profile picker grammar uses a StreamGaffer")

finally:

    restore_environment()

print()
print("✓ StreamGaffer legacy compatibility test passed")
