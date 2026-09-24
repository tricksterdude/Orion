from types import SimpleNamespace

from app.api.service_status import ServiceStatus


class FakeServiceManager:

    def get_all(self):

        return [
            SimpleNamespace(
                name="AIOStreams",
                port=3500,
                url="http://localhost:3500",
            ),
            SimpleNamespace(
                name="NZBDAV",
                port=8500,
                url="http://localhost:8500",
            ),
            SimpleNamespace(
                name="Plex",
                port=32400,
                url="http://localhost:32400",
            ),
            SimpleNamespace(
                name="Emby",
                port=8097,
                url="http://localhost:8097",
                health_url="http://localhost:8097/System/Ping",
            ),
        ]


class FakeHealthManager:

    def __init__(self):

        self.calls = []

    def check(self, url):

        self.calls.append(url)

        if url.endswith("3500") or url.endswith("/identity"):

            return {
                "healthy": True,
                "status_code": 200,
                "response_time": 14.2,
            }

        if url.endswith("/System/Ping"):

            return {
                "healthy": True,
                "status_code": 200,
                "response_time": 8.1,
            }

        return {
            "healthy": False,
            "status_code": None,
            "response_time": None,
        }


print("=" * 60)
print("SERVICE STATUS TEST")
print("=" * 60)
print()

health_manager = FakeHealthManager()
status = ServiceStatus(
    service_manager=FakeServiceManager(),
    health_manager=health_manager,
)

services = status.get_all()

assert len(services) == 4

print("✓ All configured services checked")

aiostreams = services[0]

assert aiostreams["name"] == "AIOStreams"
assert aiostreams["port"] == 3500
assert aiostreams["healthy"] is True
assert aiostreams["status_code"] == 200
assert aiostreams["response_time"] == 14.2

print("✓ Healthy service result returned")

nzbdav = services[1]

assert nzbdav["name"] == "NZBDAV"
assert nzbdav["port"] == 8500
assert nzbdav["healthy"] is False
assert nzbdav["status_code"] is None
assert nzbdav["response_time"] is None

print("✓ Offline service result returned")

plex = services[2]

assert plex["name"] == "Plex"
assert plex["healthy"] is True
assert "http://localhost:32400/identity" in health_manager.calls

print(
    "✓ Plex is checked via /identity (no token required), not its "
    "root path - confirmed live to otherwise report a healthy "
    "container as offline"
)

emby = services[3]

assert emby["name"] == "Emby"
assert emby["healthy"] is True
assert "http://localhost:8097/System/Ping" in health_manager.calls
assert "http://localhost:8097" not in health_manager.calls

print(
    "✓ An explicit health_url is always used as-is, taking priority "
    "over any built-in default"
)

print()
print("✓ Service status test passed")