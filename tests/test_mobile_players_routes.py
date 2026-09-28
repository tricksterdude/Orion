from app.api import routes
from app.api.server import OrionAPIServer
from app.secure_settings import SecureSettingsStore


print("=" * 60)
print("MOBILE PLAYERS ROUTE TEST")
print("=" * 60)
print()


class Player:

    def __init__(
        self,
        name,
        installed=True,
        ok=True,
        running=False,
        close_ok=True,
    ):
        self.name = name
        self.installed = installed
        self.ok = ok
        self.running = running
        self.launches = 0
        self.close_ok = close_ok
        self.closes = 0

    def status(self):
        return {
            "state": "stopped" if self.installed else "unavailable",
            "installed": self.installed,
            "can_launch": self.installed,
            "running": self.running,
        }

    def launch(self):
        self.launches += 1
        return {
            "ok": self.ok,
            "message": (
                f"{self.name} launched."
                if self.ok
                else f"{self.name} could not be launched."
            ),
        }

    def close(self):
        self.closes += 1
        return {
            "ok": self.close_ok,
            "message": (
                f"{self.name} was closed."
                if self.close_ok
                else f"StreamGaffer could not close {self.name}."
            ),
        }


class FakeSecureSettingsStore:

    def __init__(self, token=None):
        self.token = token
        self.connected = False

    def get(self, key, default=None):
        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            return self.token
        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            return "connected" if self.connected else None
        return default

    def set(self, key, value):
        if key == SecureSettingsStore.MOBILE_API_TOKEN:
            self.token = value
        if key == SecureSettingsStore.MOBILE_API_CONNECTED:
            self.connected = True


def profile_with(mobile_api_enabled=True, network_access_enabled=True):
    return {
        "media": {
            "playback": {
                "player": "Stremio",
                "network_access_enabled": network_access_enabled,
                "mobile_api_enabled": mobile_api_enabled,
            }
        }
    }


original_stremio = routes.stremio_controller
original_nuvio = routes.nuvio_controller
original_mpc_hc = routes.mpc_hc_controller
original_mpc_be = routes.mpc_be_controller
original_receiver = routes.receiver_coordinator
original_snapshot = routes.setup_profile_manager.snapshot
original_store = routes.secure_settings_store

stremio = Player("Stremio")
nuvio = Player("Nuvio")
mpc_hc = Player("MPC-HC")
mpc_be = Player("MPC-BE", ok=False)

routes.stremio_controller = stremio
routes.nuvio_controller = nuvio
routes.mpc_hc_controller = mpc_hc
routes.mpc_be_controller = mpc_be
routes.receiver_coordinator = type(
    "R", (), {"begin": lambda self: {"status": "observe"}}
)()

fake_store = FakeSecureSettingsStore(token="a-real-token-value-1234567890ab")
routes.secure_settings_store = fake_store
routes.setup_profile_manager.snapshot = lambda: profile_with()

try:

    client = OrionAPIServer().app.test_client()
    AUTH = {"Authorization": "Bearer a-real-token-value-1234567890ab"}

    # --- Auth gating ---

    response = client.get("/api/mobile/players")
    assert response.status_code == 403

    response = client.post("/api/mobile/players/stremio/launch")
    assert response.status_code == 403
    assert stremio.launches == 0

    print("✓ Missing bearer token is refused for both routes")

    # --- Catalog ---

    response = client.get("/api/mobile/players", headers=AUTH)

    assert response.status_code == 200
    body = response.get_json()
    assert body["players"] == [
        {"id": "stremio", "name": "Stremio", "available": True, "can_open": True, "running": False},
        {"id": "nuvio", "name": "Nuvio", "available": True, "can_open": True, "running": False},
        {"id": "mpc-hc", "name": "MPC-HC", "available": True, "can_open": True, "running": False},
        {"id": "mpc-be", "name": "MPC-BE", "available": True, "can_open": True, "running": False},
    ]

    print(
        "✓ The catalog reports the same available/can_open flags the "
        "PC homepage already uses"
    )

    nuvio.running = True

    response = client.get("/api/mobile/players", headers=AUTH)
    running_body = response.get_json()
    nuvio_entry = next(
        player for player in running_body["players"] if player["id"] == "nuvio"
    )
    assert nuvio_entry["running"] is True

    nuvio.running = False

    print(
        "✓ The catalog reports whether a player is actually running, "
        "not just whether it's installed"
    )

    # --- Successful launch ---

    response = client.post(
        "/api/mobile/players/stremio/launch", headers=AUTH
    )

    assert response.status_code == 200
    assert response.get_json()["message"] == "Stremio launched."
    assert stremio.launches == 1

    print("✓ A known player launches and returns its result")

    # --- Unknown player ---

    response = client.post(
        "/api/mobile/players/plex-desktop/launch", headers=AUTH
    )

    assert response.status_code == 404
    assert "not available" in response.get_json()["error"]

    print("✓ An unknown player id is refused with a 404, not a crash")

    # --- Launch failure reported as 409, not a silent 200 ---

    response = client.post(
        "/api/mobile/players/mpc-be/launch", headers=AUTH
    )

    assert response.status_code == 409
    assert response.get_json()["ok"] is False
    assert mpc_be.launches == 1

    print(
        "✓ A player that failed to launch reports 409 with ok=false, "
        "not a false-positive 200"
    )

    # --- Stop is allow-listed, enforced server-side ---

    no_token_stop = client.post("/api/mobile/players/stremio/stop")
    assert no_token_stop.status_code == 403
    assert stremio.closes == 0

    print("✓ Missing bearer token is refused for the stop route too")

    response = client.post(
        "/api/mobile/players/stremio/stop", headers=AUTH
    )

    assert response.status_code == 200
    assert response.get_json()["message"] == "Stremio was closed."
    assert stremio.closes == 1

    print("✓ Stopping Stremio closes it and returns its result")

    stremio.close_ok = False

    failed_stop = client.post(
        "/api/mobile/players/stremio/stop", headers=AUTH
    )

    assert failed_stop.status_code == 409
    assert failed_stop.get_json()["ok"] is False
    assert stremio.closes == 2

    print(
        "✓ A close failure reports 409 with ok=false, not a "
        "false-positive 200"
    )

    for other_id in ("nuvio", "mpc-be", "plex-desktop"):

        refused_stop = client.post(
            f"/api/mobile/players/{other_id}/stop", headers=AUTH
        )

        assert refused_stop.status_code == 404
        assert "isn't supported" in refused_stop.get_json()["error"]

    assert nuvio.closes == 0
    assert mpc_be.closes == 0
    # Still 2 from the Stremio-only calls above - never touched again
    # by any of the refused attempts.
    assert stremio.closes == 2

    print(
        "✓ Stopping a player not on the allow-list is refused with a "
        "clear error, enforced server-side - not silently no-op'd, "
        "and not left for the client to gate on its own"
    )

    mpc_hc_stop = client.post(
        "/api/mobile/players/mpc-hc/stop", headers=AUTH
    )

    assert mpc_hc_stop.status_code == 200
    assert mpc_hc_stop.get_json()["message"] == "MPC-HC was closed."
    assert mpc_hc.closes == 1

    print(
        "✓ MPC-HC is also on the stop allow-list, confirmed safe by "
        "its own separate live test"
    )

finally:

    routes.stremio_controller = original_stremio
    routes.nuvio_controller = original_nuvio
    routes.mpc_hc_controller = original_mpc_hc
    routes.mpc_be_controller = original_mpc_be
    routes.receiver_coordinator = original_receiver
    routes.setup_profile_manager.snapshot = original_snapshot
    routes.secure_settings_store = original_store

print()
print("✓ Mobile players route test passed")
