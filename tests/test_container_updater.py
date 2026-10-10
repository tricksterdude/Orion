import tempfile
import zipfile
from pathlib import Path

from app.api.container_updater import (
    ContainerUpdater,
)


print("=" * 60)
print("CONTROLLED CONTAINER UPDATE TEST")
print("=" * 60)
print()


class StatusChecker:

    def __init__(self):

        self.cleared = False

    def clear_cache(self):

        self.cleared = True


with tempfile.TemporaryDirectory() as temporary:

    root = Path(temporary)
    compose_folder = root / "stack"
    config_folder = compose_folder / "app-data"
    backup_folder = root / "backups"

    config_folder.mkdir(parents=True)

    (
        config_folder / "settings.json"
    ).write_text(
        '{"api_key": "preserved"}',
        encoding="utf-8",
    )

    (
        compose_folder / "compose.yml"
    ).write_text(
        "services:\n  example:\n",
        encoding="utf-8",
    )

    (
        compose_folder / ".env"
    ).write_text(
        "SECRET=preserved\n",
        encoding="utf-8",
    )

    definitions = {
        "example": {
            "name": "Example",
            "slug": "example",
            "container": "example",
            "service": "example",
            "image": "example/image:latest",
            "compose_folder": compose_folder,
            "config_folder": config_folder,
        }
    }

    commands = []

    def _is_docker_command(command, subcommand):

        return (
            bool(command)
            and Path(command[0]).stem.lower() == "docker"
            and len(command) > 1
            and command[1] == subcommand
        )

    def successful_runner(
        command,
        timeout,
        cwd=None,
    ):

        commands.append(list(command))

        if (
            _is_docker_command(command, "inspect")
            and "{{.Image}}" in command[-1]
        ):

            return (
                "sha256:"
                + ("a" * 64)
            )

        if (
            _is_docker_command(command, "inspect")
            and "{{json .State}}" in command[-1]
        ):

            return (
                '{"Running": true, '
                '"Status": "running", '
                '"Health": {'
                '"Status": "healthy"}}'
            )

        if _is_docker_command(command, "compose"):

            return ""

        raise AssertionError(
            f"Unexpected command: {command}"
        )

    status_checker = StatusChecker()

    updater = ContainerUpdater(
        command_runner=successful_runner,
        backup_root=backup_folder,
        status_checker=status_checker,
        containers=definitions,
    )

    result = updater.update("example")

    assert result["ok"] is True
    assert result["status"] == "updated"
    assert status_checker.cleared is True

    print("✓ Selected container updated")

    backup_path = Path(
        result["backup_path"]
    )

    assert backup_path.is_file()

    with zipfile.ZipFile(
        backup_path,
        mode="r",
    ) as archive:

        archived_files = set(
            archive.namelist()
        )

    assert "config/settings.json" in archived_files
    assert "compose/compose.yml" in archived_files
    assert "compose/.env" in archived_files

    print("✓ Configuration and environment backed up")

    assert any(
        command[-2:] == [
            "pull",
            "example",
        ]
        for command in commands
    )

    assert any(
        "up" in command
        and "--no-deps" in command
        and "--force-recreate" in command
        for command in commands
    )

    print("✓ Compose updated only the selected service")


with tempfile.TemporaryDirectory() as temporary:

    root = Path(temporary)
    compose_folder = root / "stack"
    config_folder = compose_folder / "app-data"

    config_folder.mkdir(parents=True)

    (
        config_folder / "settings.json"
    ).write_text(
        "{}",
        encoding="utf-8",
    )

    (
        compose_folder / "compose.yml"
    ).write_text(
        "services:\n  example:\n",
        encoding="utf-8",
    )

    definitions = {
        "example": {
            "name": "Example",
            "slug": "example",
            "container": "example",
            "service": "example",
            "image": "example/image:latest",
            "compose_folder": compose_folder,
            "config_folder": config_folder,
        }
    }

    commands = []
    state_checks = 0

    def rollback_runner(
        command,
        timeout,
        cwd=None,
    ):

        nonlocal_state = None
        commands.append(list(command))

        if (
            _is_docker_command(command, "inspect")
            and "{{.Image}}" in command[-1]
        ):

            return (
                "sha256:"
                + ("d" * 64)
            )

        if (
            _is_docker_command(command, "inspect")
            and "{{json .State}}" in command[-1]
        ):

            nonlocal_state = sum(
                1
                for recorded in commands
                if (
                    _is_docker_command(recorded, "inspect")
                    and "{{json .State}}"
                    in recorded[-1]
                )
            )

            if nonlocal_state == 1:

                return (
                    '{"Running": false, '
                    '"Status": "exited"}'
                )

            return (
                '{"Running": true, '
                '"Status": "running", '
                '"Health": {'
                '"Status": "healthy"}}'
            )

        if _is_docker_command(command, "image") and (
            len(command) > 2 and command[2] == "tag"
        ):

            return ""

        if _is_docker_command(command, "compose"):

            return ""

        raise AssertionError(
            f"Unexpected command: {command}"
        )

    updater = ContainerUpdater(
        command_runner=rollback_runner,
        backup_root=root / "backups",
        containers=definitions,
    )

    result = updater.update("example")

    assert result["ok"] is False
    assert result["status"] == "failed"
    assert result["rollback_succeeded"] is True

    assert any(
        _is_docker_command(command, "image")
        and len(command) > 2
        and command[2] == "tag"
        for command in commands
    )

    print("✓ Previous image restored after failure")


with tempfile.TemporaryDirectory() as directory:

    root = Path(directory)
    compose_folder = root / "compose"
    config_folder = root / "config"
    compose_folder.mkdir()
    config_folder.mkdir()
    (compose_folder / "compose.yaml").write_text("services: {}\n")
    (config_folder / "settings.txt").write_text("keep me\n")

    failed_recreate_commands = []
    up_calls = 0

    def failed_recreate_runner(command, timeout, cwd=None):

        global up_calls
        failed_recreate_commands.append(list(command))

        if (
            _is_docker_command(command, "inspect")
            and "{{.Image}}" in command[-1]
        ):
            return "sha256:" + ("d" * 64)

        if (
            _is_docker_command(command, "inspect")
            and "{{json .State}}" in command[-1]
        ):
            return (
                '{"Running": true, "Status": "running", '
                '"Health": {"Status": "healthy"}}'
            )

        if _is_docker_command(command, "image") and command[2] == "tag":
            return ""

        if _is_docker_command(command, "compose"):
            if "up" in command:
                up_calls += 1
                if up_calls == 1:
                    raise RuntimeError("compose up timed out")
            return ""

        raise AssertionError(f"Unexpected command: {command}")

    failed_recreate = ContainerUpdater(
        command_runner=failed_recreate_runner,
        backup_root=root / "backups",
        containers={
            "example": {
                "name": "Example",
                "slug": "example",
                "container": "example",
                "service": "example",
                "image": "example/image:latest",
                "compose_folder": compose_folder,
                "config_folder": config_folder,
            }
        },
    ).update("example")

    assert failed_recreate["ok"] is False
    assert failed_recreate["rollback_succeeded"] is True
    assert up_calls == 2
    assert any(
        _is_docker_command(command, "image") and command[2] == "tag"
        for command in failed_recreate_commands
    )

    print("✓ A recreate that fails after a successful pull is rolled back")

    pull_failed_commands = []

    def pull_failed_runner(command, timeout, cwd=None):

        pull_failed_commands.append(list(command))

        if (
            _is_docker_command(command, "inspect")
            and "{{.Image}}" in command[-1]
        ):
            return "sha256:" + ("d" * 64)

        if _is_docker_command(command, "compose") and "pull" in command:
            raise RuntimeError("network down")

        raise AssertionError(f"Unexpected command: {command}")

    pull_failed = ContainerUpdater(
        command_runner=pull_failed_runner,
        backup_root=root / "backups2",
        containers={
            "example": {
                "name": "Example",
                "slug": "example",
                "container": "example",
                "service": "example",
                "image": "example/image:latest",
                "compose_folder": compose_folder,
                "config_folder": config_folder,
            }
        },
    ).update("example")

    assert pull_failed["ok"] is False
    assert pull_failed["rollback_succeeded"] is False
    assert not any(
        "up" in command for command in pull_failed_commands
    )

    print("✓ A failed pull changes nothing, so nothing is rolled back")

unknown_result = updater.update(
    "not-allowed"
)

assert unknown_result["ok"] is False
assert unknown_result["status"] == "unknown"

print("✓ Unknown container rejected safely")

print()
print("✓ Controlled container update test passed")