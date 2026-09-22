import json
from pathlib import Path
from tempfile import TemporaryDirectory
from urllib.parse import parse_qs, urlsplit

from app.api.monitored_service_removal import (
    MonitoredServiceRemoval,
)
from app.api.service_registry import ServiceRegistry
from app.local_configuration import LocalConfiguration
from app.secure_settings import SecureSettingsStore
from app.setup_profile import (
    SetupProfileError,
    SetupProfileManager,
)


print("=" * 60)
print("MONITORED SERVICE REMOVAL TEST")
print("=" * 60)
print()


class TestProtector:

    def protect(self, value):

        return b"protected:" + value[::-1]

    def unprotect(self, value):

        if not value.startswith(b"protected:"):
            raise ValueError("invalid protected value")

        return value[len(b"protected:") :][::-1]


PROFILE = {
    "version": 1,
    "media": {
        "display": {
            "name": "Cinema display",
            "desktop_refresh_rate": 120,
            "hdr": True,
            "resolution": "3840x2160",
            "television_adapter": "none",
            "television_host": "",
            "monitor_id": "",
        },
        "display_profiles": [],
        "active_display_profile_id": "",
        "audio": {
            "receiver": "Living room AVR",
            "preferred_format": "Automatic",
            "receiver_adapter": "none",
            "receiver_host": "",
            "spatial_control": "guided",
            "receiver_control": "observe",
            "receiver_power_control": False,
            "receiver_input_control": False,
            "receiver_input": "",
            "receiver_unmute_control": False,
        },
        "playback": {
            "player": "Stremio",
            "restore_desktop_after_playback": True,
            "nuvio_audio_keepalive_enabled": False,
            "state_healing_enabled": False,
            "episode_stop_grace_seconds": 30,
            "movie_stop_grace_seconds": 5,
            "unknown_stop_grace_seconds": 8,
            "jellyfin_host": "192.168.1.41:8096",
            "jellyfin_device_name": "Lounge TV",
            "emby_host": "192.168.1.42:8096",
            "emby_device_name": "Cinema",
            "plex_host": "192.168.1.43:32400",
            "plex_device_name": "Chrome",
            "kodi_host": "192.168.1.44:8080",
            "kodi_username": "kodi",
        },
    },
    "services": [
        {
            "name": "Plex",
            "container": "plex",
            "port": 32400,
            "url": "http://localhost:32400",
        },
        {
            "name": "Jellyfin",
            "container": "jellyfin",
            "port": 8096,
            "url": "http://localhost:8096",
        },
        {
            "name": "Emby",
            "container": "emby",
            "port": 8097,
            "url": "http://localhost:8097",
        },
        {
            "name": "Radarr",
            "container": "radarr",
            "port": 7878,
            "url": "http://localhost:7878",
        },
        {
            "name": "AIOStreams",
            "container": "aiostreams",
            "port": 3500,
            "url": "http://localhost:3500",
        },
        {
            "name": "Complex",
            "container": "complex",
            "port": 9090,
            "url": "http://localhost:9090",
        },
    ],
    "providers": ["AIOStreams", "Jellyfin", "Plex"],
    "provider_failover": {
        "enabled": True,
        "preferred": "Plex",
        "backup": "Jellyfin",
    },
}


def build_stack(root):

    configuration = LocalConfiguration(
        project_root=root / "app",
        user_data_root=root / "user",
    )
    registry = ServiceRegistry(configuration=configuration)
    manager = SetupProfileManager(
        configuration=configuration,
        backup_root=root / "profile-backups",
    )
    store = SecureSettingsStore(
        path=root / "user" / "data" / "secure_settings.json",
        protector=TestProtector(),
    )
    manager.save(json.loads(json.dumps(PROFILE)))
    store.set(store.PLEX_TOKEN, "plex-token-1")
    store.set(
        store.JELLYFIN_API_KEY,
        "0123456789abcdef0123456789abcdef",
    )
    store.set(
        store.EMBY_API_KEY,
        "abcdef0123456789abcdef0123456789",
    )
    store.set(store.KODI_PASSWORD, "kodi-secret")
    store.set(
        store.TMDB_API_KEY,
        "fedcba9876543210fedcba9876543210",
    )
    store.set(
        store.LG_WEBOS_CLIENT_KEY,
        "01234567-89ab-cdef-0123-456789abcdef",
    )
    history = root / "user" / "data" / "playback_history.jsonl"
    history.parent.mkdir(parents=True, exist_ok=True)
    history.write_text(
        '{"title":"Kept"}\n',
        encoding="utf-8",
    )
    compose = root / "docker-compose.yml"
    compose.write_text(
        "services:\n  plex:\n    image: plex\n",
        encoding="utf-8",
    )
    removal = MonitoredServiceRemoval(
        registry=registry,
        setup_profile=manager,
        secure_settings=store,
    )
    return removal, manager, registry, store, history, compose


with TemporaryDirectory() as directory:

    root = Path(directory)
    (
        removal,
        manager,
        registry,
        store,
        history,
        compose,
    ) = build_stack(root)
    history_before = history.read_bytes()
    compose_before = compose.read_bytes()
    before = manager.snapshot()
    manager.mark_incomplete()

    result = removal.forget_service("plex")

    assert manager.completed() is False

    assert result["status"] == "removed"
    assert "left in place" in result["message"]
    assert Path(result["backup"]).is_file()
    saved = manager.snapshot()
    names = [service["name"] for service in saved["services"]]

    assert names == [
        "Jellyfin",
        "Emby",
        "Radarr",
        "AIOStreams",
        "Complex",
    ]
    assert saved["media"]["playback"]["plex_host"] == ""
    assert saved["media"]["playback"]["plex_device_name"] == ""
    assert not store.configured(store.PLEX_TOKEN)
    assert saved["media"]["playback"]["jellyfin_host"] == (
        "192.168.1.41:8096"
    )
    assert saved["media"]["playback"]["jellyfin_device_name"] == (
        "Lounge TV"
    )
    assert saved["media"]["playback"]["emby_host"] == (
        "192.168.1.42:8096"
    )
    assert saved["media"]["playback"]["kodi_host"] == (
        "192.168.1.44:8080"
    )
    assert saved["media"]["playback"]["kodi_username"] == "kodi"
    assert store.get(store.JELLYFIN_API_KEY) == (
        "0123456789abcdef0123456789abcdef"
    )
    assert store.configured(store.EMBY_API_KEY)
    assert store.configured(store.KODI_PASSWORD)
    assert store.configured(store.TMDB_API_KEY)
    assert store.configured(store.LG_WEBOS_CLIENT_KEY)
    assert "Plex" not in saved["providers"]
    assert "Jellyfin" in saved["providers"]
    assert "AIOStreams" in saved["providers"]
    assert saved["provider_failover"] == {
        "enabled": False,
        "preferred": "",
        "backup": "Jellyfin",
    }
    assert saved["media"]["display"] == before["media"]["display"]
    assert saved["media"]["audio"] == before["media"]["audio"]
    assert saved["media"]["playback"]["player"] == "Stremio"
    assert history.read_bytes() == history_before
    assert compose.read_bytes() == compose_before
    manager.validate(saved)

    print("✓ Removing Plex forgets only that StreamGaffer record")

    missing = removal.forget_service("plex")
    assert missing["status"] == "missing"
    assert manager.snapshot()["media"]["playback"][
        "jellyfin_host"
    ] == "192.168.1.41:8096"

    print("✓ Removing a service that is already gone still succeeds")

    radarr = removal.forget_service("radarr")
    assert radarr["status"] == "removed"
    after_radarr = manager.snapshot()
    assert [
        service["name"] for service in after_radarr["services"]
    ] == ["Jellyfin", "Emby", "AIOStreams", "Complex"]
    assert after_radarr["media"]["playback"]["jellyfin_host"] == (
        "192.168.1.41:8096"
    )
    assert after_radarr["provider_failover"]["backup"] == (
        "Jellyfin"
    )
    assert store.configured(store.JELLYFIN_API_KEY)

    print("✓ Removing an unrelated service leaves playback connections")

    kodi = removal.forget_connection("kodi")
    assert kodi["status"] == "removed"
    after_kodi = manager.snapshot()
    assert after_kodi["media"]["playback"]["kodi_host"] == ""
    assert after_kodi["media"]["playback"]["kodi_username"] == ""
    assert not store.configured(store.KODI_PASSWORD)
    assert after_kodi["media"]["playback"]["emby_host"] == (
        "192.168.1.42:8096"
    )
    assert store.configured(store.EMBY_API_KEY)
    assert "Kodi" not in after_kodi["providers"]

    print("✓ Removing a Kodi connection clears its saved sign-in")

    emby = removal.forget_service("Emby")
    assert emby["status"] == "removed"
    after_emby = manager.snapshot()
    assert after_emby["media"]["playback"]["emby_host"] == ""
    assert after_emby["media"]["playback"]["emby_device_name"] == ""
    assert not store.configured(store.EMBY_API_KEY)
    assert "Emby" not in [
        service["name"] for service in after_emby["services"]
    ]

    print("✓ Removing Emby clears the service and the saved connection")


with TemporaryDirectory() as directory:

    root = Path(directory)
    removal, manager, registry, store, history, compose = (
        build_stack(root)
    )
    profile = manager.snapshot()
    profile["providers"] = ["AIOStreams", "UsenetStreamer"]
    profile["provider_failover"] = {
        "enabled": True,
        "preferred": "AIOStreams",
        "backup": "UsenetStreamer",
    }
    profile["services"].append(
        {
            "name": "UsenetStreamer",
            "container": "usenetstreamer",
            "port": 5050,
            "url": "http://localhost:5050",
        }
    )
    manager.save(profile, mark_complete=True)
    before = manager.snapshot()

    result = removal.forget_service("aiostreams")

    assert result["status"] == "removed"
    saved = manager.snapshot()
    assert "AIOStreams" not in [
        service["name"] for service in saved["services"]
    ]
    assert "UsenetStreamer" in [
        service["name"] for service in saved["services"]
    ]
    assert "AIOStreams" in saved["providers"]
    assert saved["provider_failover"]["enabled"] is False
    assert saved["provider_failover"]["preferred"] == ""
    assert saved["provider_failover"]["backup"] == (
        "UsenetStreamer"
    )
    assert saved["media"]["playback"] == before["media"]["playback"]
    manager.validate(saved)

    print("✓ Failover stays valid after its preferred service is removed")


with TemporaryDirectory() as directory:

    root = Path(directory)
    removal, manager, registry, store, history, compose = (
        build_stack(root)
    )
    profile = manager.snapshot()

    for service in profile["services"]:
        if service["name"] == "Plex":
            service["name"] = "Plex Media Server"
            service["container"] = "plex-ms"

    profile["provider_failover"] = {
        "enabled": True,
        "preferred": "Jellyfin",
        "backup": "Plex",
    }
    manager.save(profile, mark_complete=True)

    result = removal.forget_service("plexmediaserver")

    assert result["status"] == "removed"
    saved = manager.snapshot()
    assert "Plex Media Server" not in [
        service["name"] for service in saved["services"]
    ]
    assert saved["media"]["playback"]["plex_host"] == ""
    assert saved["media"]["playback"]["plex_device_name"] == ""
    assert not store.configured(store.PLEX_TOKEN)
    assert saved["media"]["playback"]["jellyfin_host"] == (
        "192.168.1.41:8096"
    )
    assert saved["provider_failover"] == {
        "enabled": False,
        "preferred": "Jellyfin",
        "backup": "",
    }
    assert "Jellyfin" in saved["providers"]
    assert "Plex" not in saved["providers"]
    manager.validate(saved)

    print("✓ A Plex Media Server backup connection is cleared safely")


with TemporaryDirectory() as directory:

    root = Path(directory)
    removal, manager, registry, store, history, compose = (
        build_stack(root)
    )
    original = registry.services_config.read_text(encoding="utf-8")
    calls = {"count": 0}
    real_validate = manager.validate

    def reject_second(profile):

        calls["count"] += 1

        if calls["count"] > 1:
            raise SetupProfileError(
                "The profile would be invalid."
            )

        return real_validate(profile)

    manager.validate = reject_second
    failed = removal.forget_service("plex")
    manager.validate = real_validate

    assert failed["status"] == "failed"
    assert (
        registry.services_config.read_text(encoding="utf-8")
        == original
    )
    assert store.configured(store.PLEX_TOKEN)
    assert "Plex" in [
        service["name"]
        for service in manager.snapshot()["services"]
    ]

    print("✓ An invalid profile is not saved")

    real_save = manager.save

    def fail_save(profile, mark_complete=True):

        raise OSError("disk full")

    manager.save = fail_save
    failed_save = removal.forget_service("jellyfin")
    manager.save = real_save

    assert failed_save["status"] == "failed"
    restored = manager.snapshot()
    assert "Jellyfin" in [
        service["name"] for service in restored["services"]
    ]
    assert restored["media"]["playback"]["jellyfin_host"] == (
        "192.168.1.41:8096"
    )
    assert store.configured(store.JELLYFIN_API_KEY)

    print("✓ A failed save restores the previous configuration")


import ctypes
from unittest.mock import MagicMock

if not hasattr(ctypes, "windll"):
    ctypes.windll = MagicMock()

if not hasattr(ctypes, "WINFUNCTYPE"):
    ctypes.WINFUNCTYPE = ctypes.CFUNCTYPE

from app.api import routes
from app.api.server import OrionAPIServer

original_removal = routes.monitored_service_removal
original_manager = routes.setup_profile_manager
original_store = routes.secure_settings_store
original_reload = routes.service_status.reload

with TemporaryDirectory() as directory:

    root = Path(directory)
    removal, manager, registry, store, history, compose = (
        build_stack(root)
    )
    reloaded = []
    routes.monitored_service_removal = removal
    routes.setup_profile_manager = manager
    routes.secure_settings_store = store
    routes.service_status.reload = (
        lambda: reloaded.append(True)
    )

    try:
        server = OrionAPIServer()
        client = server.app.test_client()

        settings_page = client.get("/settings").get_data(
            as_text=True
        )
        assert "Remove Plex from StreamGaffer" in settings_page
        assert "Remove Jellyfin from StreamGaffer" in settings_page
        assert "Remove Emby from StreamGaffer" in settings_page
        assert "Remove Kodi from StreamGaffer" in settings_page
        assert 'class="remove"' in settings_page
        assert routes.monitored_service_token in settings_page
        assert 'action="/connections/plex/forget"' in settings_page
        assert "Remove saved token" in settings_page

        print("✓ Settings shows the same remove control")

        denied = client.post(
            "/services/plex/forget",
            data={"return_to": "operations"},
        )
        assert denied.status_code == 403
        assert "Plex" in [
            service["name"]
            for service in manager.snapshot()["services"]
        ]

        print("✓ Missing security token rejected")

        optional = client.post(
            "/services/plex/remove",
            data={"token": routes.optional_service_token},
        )
        assert optional.status_code == 404
        assert "Plex" in [
            service["name"]
            for service in manager.snapshot()["services"]
        ]

        print("✓ Optional-service uninstall stays separate")

        response = client.post(
            "/services/plex/forget",
            data={
                "token": routes.monitored_service_token,
                "return_to": "operations",
            },
        )
        assert response.status_code == 302
        location = urlsplit(response.headers["Location"])
        query = parse_qs(location.query)
        assert location.path == "/operations"
        assert query["update_status"] == ["updated"]
        assert "removed from StreamGaffer" in query[
            "update_message"
        ][0]
        assert reloaded == [True]
        assert "Plex" not in [
            service["name"]
            for service in manager.snapshot()["services"]
        ]

        print("✓ Operations remove forgets the monitored service")

        settings_response = client.post(
            "/connections/jellyfin/forget",
            data={
                "token": routes.monitored_service_token,
                "return_to": "settings",
            },
        )
        assert settings_response.status_code == 302
        settings_location = urlsplit(
            settings_response.headers["Location"]
        )
        settings_query = parse_qs(settings_location.query)
        assert settings_location.path == "/settings"
        assert settings_query["settings_status"] == ["updated"]
        after = manager.snapshot()
        assert "Jellyfin" not in [
            service["name"] for service in after["services"]
        ]
        assert after["media"]["playback"]["jellyfin_host"] == ""
        assert not store.configured(store.JELLYFIN_API_KEY)
        assert after["media"]["playback"]["emby_host"] == (
            "192.168.1.42:8096"
        )
        assert history.read_bytes().startswith(b'{"title":"Kept"}')

        print("✓ Settings remove clears the same connection record")
    finally:
        routes.monitored_service_removal = original_removal
        routes.setup_profile_manager = original_manager
        routes.secure_settings_store = original_store
        routes.service_status.reload = original_reload


print()
print("✓ Monitored service removal test passed")
