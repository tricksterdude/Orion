import os
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from app.docker_cli import docker_executable


print("=" * 60)
print("DOCKER CLI RESOLUTION TEST")
print("=" * 60)
print()


original_override = os.environ.get(
    "ORION_DOCKER_CLI"
)

try:

    with TemporaryDirectory() as directory:

        docker_path = (
            Path(directory)
            / "docker.exe"
        )

        docker_path.write_bytes(b"")

        os.environ["ORION_DOCKER_CLI"] = (
            str(docker_path)
        )

        docker_executable.cache_clear()

        assert (
            Path(docker_executable())
            == docker_path.resolve()
        )

        print("✓ Explicit Docker CLI path resolved")

        os.environ["STREAMGAFFER_DOCKER_CLI"] = (
            str(docker_path)
        )
        os.environ["ORION_DOCKER_CLI"] = str(
            Path(directory) / "legacy-docker.exe"
        )

        docker_executable.cache_clear()

        assert (
            Path(docker_executable())
            == docker_path.resolve()
        )

        print("✓ STREAMGAFFER_DOCKER_CLI wins over ORION_DOCKER_CLI")

finally:

    os.environ.pop(
        "STREAMGAFFER_DOCKER_CLI",
        None,
    )

    if original_override is None:

        os.environ.pop(
            "ORION_DOCKER_CLI",
            None,
        )

    else:

        os.environ["ORION_DOCKER_CLI"] = (
            original_override
        )

    docker_executable.cache_clear()


original_local_app_data = os.environ.get(
    "LOCALAPPDATA"
)
original_streamgaffer_docker = os.environ.get(
    "STREAMGAFFER_DOCKER_CLI"
)
original_orion_docker = os.environ.get(
    "ORION_DOCKER_CLI"
)

try:

    os.environ.pop("STREAMGAFFER_DOCKER_CLI", None)
    os.environ.pop("ORION_DOCKER_CLI", None)

    with TemporaryDirectory() as directory:

        local_docker_path = (
            Path(directory)
            / "Programs"
            / "DockerDesktop"
            / "resources"
            / "bin"
            / "docker.exe"
        )

        local_docker_path.parent.mkdir(
            parents=True,
        )

        local_docker_path.write_bytes(b"")

        os.environ["LOCALAPPDATA"] = directory

        docker_executable.cache_clear()

        with patch(
            "app.docker_cli.shutil.which",
            return_value=None,
        ):

            assert (
                Path(docker_executable())
                == local_docker_path.resolve()
            )

        print("✓ Per-user Docker Desktop path resolved")

finally:

    if original_local_app_data is None:

        os.environ.pop(
            "LOCALAPPDATA",
            None,
        )

    else:

        os.environ["LOCALAPPDATA"] = (
            original_local_app_data
        )

    if original_streamgaffer_docker is None:
        os.environ.pop("STREAMGAFFER_DOCKER_CLI", None)
    else:
        os.environ["STREAMGAFFER_DOCKER_CLI"] = original_streamgaffer_docker

    if original_orion_docker is None:
        os.environ.pop("ORION_DOCKER_CLI", None)
    else:
        os.environ["ORION_DOCKER_CLI"] = original_orion_docker

    docker_executable.cache_clear()


try:

    os.environ.pop("STREAMGAFFER_DOCKER_CLI", None)
    os.environ.pop("ORION_DOCKER_CLI", None)

    with TemporaryDirectory() as directory:

        home_docker_path = (
            Path(directory)
            / "AppData"
            / "Local"
            / "Programs"
            / "DockerDesktop"
            / "resources"
            / "bin"
            / "docker.exe"
        )

        home_docker_path.parent.mkdir(
            parents=True,
        )

        home_docker_path.write_bytes(b"")

        os.environ.pop(
            "LOCALAPPDATA",
            None,
        )

        docker_executable.cache_clear()

        with (
            patch(
                "app.docker_cli.Path.home",
                return_value=Path(directory),
            ),
            patch(
                "app.docker_cli.shutil.which",
                return_value=None,
            ),
        ):

            assert (
                Path(docker_executable())
                == home_docker_path.resolve()
            )

        print("✓ Docker path resolved without LOCALAPPDATA")

finally:

    if original_local_app_data is not None:

        os.environ["LOCALAPPDATA"] = (
            original_local_app_data
        )

    if original_streamgaffer_docker is None:
        os.environ.pop("STREAMGAFFER_DOCKER_CLI", None)
    else:
        os.environ["STREAMGAFFER_DOCKER_CLI"] = original_streamgaffer_docker

    if original_orion_docker is None:
        os.environ.pop("ORION_DOCKER_CLI", None)
    else:
        os.environ["ORION_DOCKER_CLI"] = original_orion_docker

    docker_executable.cache_clear()


assert docker_executable()

print("✓ Docker CLI fallback remains available")

tester_script = (
    Path(__file__).resolve().parents[1]
    / "scripts"
    / "tester-wait-for-docker.cmd"
)
tester_text = tester_script.read_text(encoding="utf-8")
assert tester_script.is_file()
assert "dockerDesktopLinuxEngine" in tester_text
assert "switch to Linux containers" in tester_text
assert "tray_app.exe" in tester_text
assert "docker ps -a" in tester_text

print("✓ Tester Docker wait script targets the Linux engine StreamGaffer uses")
print()
print("✓ Docker CLI resolution test passed")
