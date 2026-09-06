from app.api import routes
from app.api.server import OrionAPIServer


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
            "message": (
                "Nuvio Desktop launched."
                if self.ok
                else "Orion could not launch Nuvio Desktop."
            ),
        }


original_nuvio = routes.nuvio_controller

try:
    controller = Nuvio()
    routes.nuvio_controller = controller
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
    assert "supported+playback+signal" in location

    print("✓ Nuvio launches through a protected homepage action")

    controller.ok = False
    failed = client.post(
        "/players/nuvio/launch",
        data={"token": routes.service_control_token},
    )
    assert failed.status_code == 302
    assert "update_status=failed" in failed.headers["Location"]

    print("✓ Launch failures are visible and harmless")
finally:
    routes.nuvio_controller = original_nuvio

print()
print("✓ Nuvio routes test passed")
