from types import SimpleNamespace

from app.api import routes
from app.api.server import OrionAPIServer
from app.api.aiostreams_templates import TemplateUpdateError


print("=" * 60)
print("NUVIO ROUTES TEST")
print("=" * 60)
print()


class Nuvio:

    def __init__(self, ok=True):
        self.ok = ok
        self.launches = 0

    def status(self):
        return {
            "state": "stopped",
            "installed": True,
            "running": False,
            "ready": True,
            "can_launch": True,
            "version": "1.1.22",
            "playback_detection": False,
            "message": "Nuvio Desktop is installed.",
        }

    def launch(self):
        self.launches += 1
        return {
            "ok": self.ok,
            "playback_capture_active": self.ok,
            "message": (
                "Nuvio Desktop launched."
                if self.ok
                else "Orion could not launch Nuvio Desktop."
            ),
        }


class Bridge:

    def __init__(self):
        self.fail = False
        self.calls = []

    def fetch(self, subpath, query_string):
        self.calls.append((subpath, query_string))

        if self.fail:
            raise TemplateUpdateError("Bridge unavailable.")

        return SimpleNamespace(
            body=b'{"streams":[]}',
            status_code=200,
            content_type="application/json",
        )


original_nuvio = routes.nuvio_controller
original_bridge = routes.nuvio_bridge

try:
    controller = Nuvio()
    bridge = Bridge()
    routes.nuvio_controller = controller
    routes.nuvio_bridge = bridge
    client = OrionAPIServer().app.test_client()

    forbidden = client.post(
        "/players/nuvio/launch",
        data={"token": "invalid"},
    )
    assert forbidden.status_code == 403
    assert controller.launches == 0

    print("✓ Nuvio launch requires Orion's action token")

    response = client.post(
        "/players/nuvio/launch",
        data={"token": routes.service_control_token},
    )
    assert response.status_code == 302
    assert controller.launches == 1
    location = response.headers["Location"]
    assert "update_status=updated" in location
    assert "Nuvio+Desktop+launched" in location
    assert "bridge" in location

    print("✓ Nuvio launches through a protected homepage action")

    controller.ok = False
    failed = client.post(
        "/players/nuvio/launch",
        data={"token": routes.service_control_token},
    )
    assert failed.status_code == 302
    assert "update_status=failed" in failed.headers["Location"]

    print("✓ Launch failures are visible and harmless")

    bridged = client.get(
        "/players/nuvio/bridge/stream/movie/tt123.json?extra=1"
    )
    assert bridged.status_code == 200
    assert bridged.get_json() == {"streams": []}
    assert bridge.calls == [
        ("stream/movie/tt123.json", "extra=1")
    ]
    assert bridged.headers["Cache-Control"] == "no-store, max-age=0"
    assert bridged.headers["X-Content-Type-Options"] == "nosniff"

    bridge.fail = True
    unavailable = client.get(
        "/players/nuvio/bridge/manifest.json"
    )
    assert unavailable.status_code == 503
    assert unavailable.get_json()["error"] == (
        "Nuvio bridge unavailable"
    )

    print("✓ Local bridge responses fail closed and are never cached")
finally:
    routes.nuvio_controller = original_nuvio
    routes.nuvio_bridge = original_bridge

print()
print("✓ Nuvio routes test passed")
