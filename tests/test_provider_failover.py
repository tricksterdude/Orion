import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.managers.provider_manager import ProviderManager
from app.providers.failover import (
    ProviderFailoverStatus,
    ProviderHealth,
)


print("=" * 60)
print("PROVIDER FAILOVER TEST")
print("=" * 60)
print()


class FakeProvider:

    name = "Unknown"

    def __init__(
        self,
        session,
        on_playback=None,
        on_stopped=None,
    ):

        self.started = 0
        self.stopped = 0

    def is_available(self):

        return True

    def start(self):

        self.started += 1

    def stop(self):

        self.stopped += 1


class Preferred(FakeProvider):

    name = "Preferred"


class Backup(FakeProvider):

    name = "Backup"


health = {
    "Preferred": {
        "available": True,
        "healthy": True,
    },
    "Backup": {
        "available": True,
        "healthy": True,
    },
}
status = ProviderFailoverStatus()
manager = ProviderManager(
    object(),
    enabled_providers=["Preferred", "Backup"],
    provider_types={
        "Preferred": Preferred,
        "Backup": Backup,
    },
    failover={
        "enabled": True,
        "preferred": "Preferred",
        "backup": "Backup",
    },
    health_check=lambda name, provider: health[name],
    status_store=status,
)
preferred = manager._providers_by_name["Preferred"]
backup = manager._providers_by_name["Backup"]

manager.start()

assert preferred.started == 1
assert backup.started == 0
assert status.get()["state"] == "preferred"

print("✓ Healthy preferred provider is selected exclusively")

health["Preferred"]["healthy"] = False
manager.refresh(force=True)
manager.refresh(force=True)

assert preferred.stopped == 0
assert status.get()["state"] == "degraded"

manager.refresh(session_active=True, force=True)

assert preferred.stopped == 0
assert backup.started == 0
assert status.get()["state"] == "held"

print("✓ Repeated failure never switches during active playback")

manager.refresh(force=True)

assert preferred.stopped == 1
assert backup.started == 1
assert status.get()["state"] == "backup"

print("✓ Three failed observations activate the healthy backup")

health["Preferred"]["healthy"] = True
manager.refresh(force=True)

assert backup.stopped == 0
assert status.get()["state"] == "backup"

manager.refresh(force=True)

assert backup.stopped == 1
assert preferred.started == 2
assert status.get()["state"] == "preferred"

print("✓ Preferred provider must recover twice before returning")

manager.stop()

unavailable_health = {
    "Preferred": {
        "available": False,
        "healthy": False,
    },
    "Backup": {
        "available": True,
        "healthy": True,
    },
}
unavailable = ProviderManager(
    object(),
    enabled_providers=["Preferred", "Backup"],
    provider_types={
        "Preferred": Preferred,
        "Backup": Backup,
    },
    failover={
        "enabled": True,
        "preferred": "Preferred",
        "backup": "Backup",
    },
    health_check=(
        lambda name, provider: unavailable_health[name]
    ),
    status_store=ProviderFailoverStatus(),
)

unavailable.start()

assert unavailable._started == {"Backup"}

print("✓ Unavailable preferred provider fails over immediately")

startup_health = {
    "Preferred": {
        "available": True,
        "healthy": False,
    },
    "Backup": {
        "available": True,
        "healthy": True,
    },
}
startup = ProviderManager(
    object(),
    enabled_providers=["Preferred", "Backup"],
    provider_types={
        "Preferred": Preferred,
        "Backup": Backup,
    },
    failover={
        "enabled": True,
        "preferred": "Preferred",
        "backup": "Backup",
    },
    health_check=lambda name, provider: startup_health[name],
    status_store=ProviderFailoverStatus(),
)

startup.start()

assert startup._started == {"Backup"}
startup.stop()

print("✓ Unhealthy startup path cannot hide active backup playback")


class FakeHealthManager:

    def __init__(self):

        self.urls = []

    def check(self, url):

        self.urls.append(url)
        return {"healthy": url.endswith("3500")}


with TemporaryDirectory() as directory:
    services_path = Path(directory) / "services.json"
    services_path.write_text(
        json.dumps(
            {
                "services": [
                    {
                        "name": "AIOStreams",
                        "container": "aiostreams",
                        "url": "http://localhost:3500",
                    },
                    {
                        "name": "UsenetStreamer",
                        "container": "usenetstreamer",
                        "url": "http://localhost:7001",
                    },
                ]
            }
        ),
        encoding="utf-8",
    )
    health_manager = FakeHealthManager()
    observer = ProviderHealth(
        health_manager=health_manager,
        services_path=services_path,
    )

    assert observer.check(
        "AIOStreams",
        Preferred(object()),
    )["healthy"] is True
    assert observer.check(
        "UsenetStreamer",
        Backup(object()),
    )["healthy"] is False
    assert health_manager.urls == [
        "http://localhost:3500",
        "http://localhost:7001",
    ]

print("✓ Configured local service health participates in selection")
print()
print("✓ Provider failover test passed")
