from app.api import routes
from app.api.server import OrionAPIServer


print("=" * 60)
print("ORION CINEMA STATE ROUTE TEST")
print("=" * 60)
print()


class FakeStateMonitor:

    def get(self):
        return {
            "active": True,
            "status": "mismatch",
            "label": "Attention needed",
            "summary": "One component differs. No changes were made.",
            "checked_at": "2026-09-10T12:00:00+00:00",
            "mismatch_count": 1,
            "components": {
                "display": {
                    "status": "mismatch",
                    "expected": "3840×2160 @ 24 Hz",
                    "observed": "3840×2160 @ 60 Hz",
                    "message": "The display differs.",
                },
                "audio": {
                    "status": "healthy",
                    "expected": "DENON-AVR HDMI",
                    "observed": "DENON-AVR HDMI",
                    "message": "The audio path matches.",
                },
                "receiver": {
                    "status": "not_monitored",
                    "expected": None,
                    "observed": None,
                    "message": "No receiver is configured.",
                },
            },
        }


original = routes.cinema_state_monitor

try:
    routes.cinema_state_monitor = FakeStateMonitor()
    client = OrionAPIServer().app.test_client()
    response = client.get("/cinema-state/status")
    document = response.get_json()

    assert response.status_code == 200
    assert response.headers["Cache-Control"] == "no-store"
    assert document["active"] is True
    assert document["status"] == "mismatch"
    assert document["components"]["display"]["observed"] == (
        "3840×2160 @ 60 Hz"
    )

finally:
    routes.cinema_state_monitor = original

print("✓ Local no-store status route publishes safe monitor state")
print()
print("✓ Cinema state route test passed")
