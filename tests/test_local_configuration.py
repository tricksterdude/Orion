import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.local_configuration import (
    LocalConfiguration,
    docker_stack_root,
)


print("=" * 60)
print("LOCAL CONFIGURATION TEST")
print("=" * 60)
print()


with TemporaryDirectory() as directory:

    root = Path(directory)
    (root / "config").mkdir()
    (root / "data").mkdir()

    legacy_services = {
        "services": [
            {
                "name": "Example",
                "container": "example",
                "port": 8080,
                "url": "http://localhost:8080",
            }
        ]
    }
    legacy_providers = {
        "providers": ["AIOStreams"]
    }
    legacy_media = {
        "display": {
            "name": "Cinema display",
            "desktop_refresh_rate": 120,
            "movie_refresh_rate": 23.976,
            "tv_refresh_rate": 50,
            "hdr": True,
            "resolution": "3840x2160",
        },
        "audio": {
            "receiver": "AVR",
            "preferred_format": "Atmos",
        },
        "playback": {
            "player": "Stremio",
            "restore_desktop_after_playback": True,
        },
    }

    (root / "config" / "services.json").write_text(
        json.dumps(legacy_services),
        encoding="utf-8",
    )
    (root / "config" / "providers.json").write_text(
        json.dumps(legacy_providers),
        encoding="utf-8",
    )
    (root / "data" / "media_profile.json").write_text(
        json.dumps(legacy_media),
        encoding="utf-8",
    )

    configuration = LocalConfiguration(
        project_root=root
    )
    migrated = configuration.migrate_all()

    assert all(path.is_file() for path in migrated.values())
    assert configuration.read("services") == legacy_services
    assert configuration.read("providers") == legacy_providers
    assert configuration.read("media") == legacy_media
    assert configuration.read("cinema_scenes") == {
        "version": 1,
        "enabled": False,
        "active_scene": None,
        "scenes": [],
    }

    print("✓ Existing installation copied into a local profile")

    changed = {"services": []}
    configuration.write("services", changed)

    assert configuration.read("services") == changed
    assert json.loads(
        (root / "config" / "services.json").read_text(
            encoding="utf-8"
        )
    ) == legacy_services

    print("✓ Local changes do not modify tracked defaults")

    configuration.write(
        "services",
        legacy_services,
    )
    configuration.prepare_public_defaults()

    assert configuration.read("services") == legacy_services
    assert json.loads(
        (root / "config" / "services.json").read_text(
            encoding="utf-8"
        )
    ) == {"services": []}
    assert json.loads(
        (root / "config" / "providers.json").read_text(
            encoding="utf-8"
        )
    ) == {
        "providers": [],
        "failover": {
            "enabled": False,
            "preferred": "",
            "backup": "",
        },
    }
    assert json.loads(
        (root / "data" / "media_profile.json").read_text(
            encoding="utf-8"
        )
    )["display"]["desktop_refresh_rate"] == 60

    print("✓ Public defaults can be neutralised after migration")

with TemporaryDirectory() as directory:

    configuration = LocalConfiguration(
        project_root=directory
    )
    services = configuration.read("services")
    providers = configuration.read("providers")
    media = configuration.read("media")
    scenes = configuration.read("cinema_scenes")

    assert services == {"services": []}
    assert providers["failover"]["enabled"] is False
    assert media["display"]["desktop_refresh_rate"] == 60
    assert media["audio"]["receiver_adapter"] == "none"
    assert media["audio"]["receiver_host"] == ""
    assert media["audio"]["spatial_control"] == "guided"
    assert media["audio"]["receiver_control"] == "observe"
    assert media["audio"]["receiver_power_control"] is False
    assert media["audio"]["receiver_input_control"] is False
    assert media["audio"]["receiver_input"] == ""
    assert media["audio"]["receiver_unmute_control"] is False
    assert media["playback"]["state_healing_enabled"] is False
    assert "movie_refresh_rate" not in media["display"]
    assert "tv_refresh_rate" not in media["display"]
    assert configuration.local_path("media").is_file()
    assert scenes["enabled"] is False
    assert scenes["scenes"] == []
    assert configuration.local_path("cinema_scenes").is_file()

    docker = configuration.read("docker")

    assert docker["stack_root"] == r"C:\usenet-stack"
    assert configuration.local_path("docker").is_file()

    print("✓ New installations receive neutral safe defaults")

import app.local_configuration as local_configuration_module

original_shared = local_configuration_module.local_configuration

with TemporaryDirectory() as directory:

    local_configuration_module.local_configuration = (
        LocalConfiguration(project_root=directory)
    )

    try:
        # Nothing configured yet - falls back to the same default
        # every existing install already uses on disk.
        assert docker_stack_root() == Path(r"C:\usenet-stack")

        local_configuration_module.local_configuration.write(
            "docker",
            {"stack_root": r"D:\media-stack"},
        )

        assert docker_stack_root() == Path(r"D:\media-stack")
    finally:
        local_configuration_module.local_configuration = (
            original_shared
        )

print(
    "✓ The Docker stack root is configurable per machine, "
    "not hardcoded"
)

with TemporaryDirectory() as directory:

    install = Path(directory) / "install"
    data_home = Path(directory) / "appdata"
    (install / "config").mkdir(parents=True)
    configuration = LocalConfiguration(
        project_root=install,
        user_data_root=data_home,
    )
    path = configuration.ensure("services")
    assert path == data_home / "data" / "profile" / "services.json"
    assert path.is_file()
    assert not (install / "data" / "profile" / "services.json").exists()

print("✓ Packaged profile files can live outside the program folder")

print()
print("✓ Local configuration test passed")
