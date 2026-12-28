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
            "playback_detection": True,
            "telemetry_confirmed": False,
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
                else "StreamGaffer could not launch Nuvio Desktop."
            ),
        }


class Bridge:

    def __init__(self):
        self.fail = False
        self.calls = []
        self.upstream_content_type = "application/json"

    def fetch(self, subpath, query_string):
        self.calls.append((subpath, query_string))

        if self.fail:
            raise TemplateUpdateError("Bridge unavailable.")

        return SimpleNamespace(
            body=b'{"streams":[]}',
            status_code=200,
            content_type=self.upstream_content_type,
        )

    @staticmethod
    def manifest_url():
        return (
            "http://127.0.0.1:8765/players/"
            "nuvio/bridge/manifest.json"
        )

    def readiness(
        self,
        nuvio_status=None,
        enabled_providers=None,
    ):
        provider_enabled = (
            "Nuvio" in (enabled_providers or [])
        )
        return {
            "ready": provider_enabled,
            "message": (
                "AIOStreams via StreamGaffer is ready to install in Nuvio."
                if provider_enabled
                else "Enable Nuvio playback monitoring, then restart StreamGaffer."
            ),
            "service_configured": True,
            "linked": True,
            "nuvio_installed": True,
            "nuvio_supported": True,
            "provider_enabled": provider_enabled,
            "manifest_available": True,
            "manifest_url": self.manifest_url(),
            "template_version": "3.2.5",
        }


class Profiles:

    def __init__(self):
        self.profile = {
            "version": 1,
            "media": {},
            "services": [],
            "providers": ["AIOStreams"],
        }
        self.saved = []

    def snapshot(self):
        return {
            **self.profile,
            "providers": list(self.profile["providers"]),
        }

    @staticmethod
    def completed():
        return True

    def save(self, profile, mark_complete=True):
        self.profile = profile
        self.saved.append((profile, mark_complete))


original_nuvio = routes.nuvio_controller
original_bridge = routes.nuvio_bridge
original_profiles = routes.setup_profile_manager

try:
    controller = Nuvio()
    bridge = Bridge()
    routes.nuvio_controller = controller
    routes.nuvio_bridge = bridge
    profiles = Profiles()
    routes.setup_profile_manager = profiles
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
    assert "update_player_id=nuvio" in location

    print("✓ Nuvio launches through a protected homepage action")

    forbidden_enable = client.post(
        "/players/nuvio/bridge/enable",
        data={"token": "invalid"},
    )
    assert forbidden_enable.status_code == 403

    enabled = client.post(
        "/players/nuvio/bridge/enable",
        data={"token": routes.service_control_token},
    )
    assert enabled.status_code == 302
    assert enabled.headers["Location"].startswith(
        "/operations?"
    )
    assert "Nuvio" in profiles.profile["providers"]
    assert profiles.saved[-1][1] is True
    assert "Restart+StreamGaffer" in enabled.headers["Location"]

    print("✓ Nuvio monitoring can be enabled from the guided setup")

    controller.ok = False
    failed = client.post(
        "/players/nuvio/launch",
        data={"token": routes.service_control_token},
    )
    assert failed.status_code == 302
    assert "update_status=failed" in failed.headers["Location"]

    print("✓ Launch failures are visible and harmless")

    # The bridge sends the user's own AIOStreams login upstream on
    # every request, so another device on the network (network access
    # switched on) must never reach it - not even for the manifest.
    for remote_path in (
        "/players/nuvio/bridge/manifest.json",
        "/players/nuvio/bridge/stream/movie/tt123.json?extra=1",
        "/players/nuvio/bridge/catalog/movie/top.json",
    ):
        remote = client.get(
            remote_path,
            environ_base={"REMOTE_ADDR": "192.168.1.50"},
        )
        assert remote.status_code == 403
    assert bridge.calls == []

    print("✓ The bridge refuses every request from another device")

    bridged = client.get(
        "/players/nuvio/bridge/stream/movie/tt123.json?extra=1"
    )
    assert bridged.status_code == 200
    assert bridged.get_json() == {"streams": []}
    assert bridged.mimetype == "application/json"
    assert bridge.calls == [
        ("stream/movie/tt123.json", "extra=1")
    ]
    assert bridged.headers["Cache-Control"] == "no-store, max-age=0"
    assert bridged.headers["X-Content-Type-Options"] == "nosniff"

    ipv6_local = client.get(
        "/players/nuvio/bridge/manifest.json",
        environ_base={"REMOTE_ADDR": "::1"},
    )
    assert ipv6_local.status_code == 200

    print("✓ Nuvio on this PC still reaches the bridge")

    # Whatever AIOStreams labels its response, StreamGaffer's own
    # origin only ever serves it as JSON.
    bridge.upstream_content_type = "text/html; charset=utf-8"
    relabelled = client.get(
        "/players/nuvio/bridge/manifest.json"
    )
    assert relabelled.status_code == 200
    assert relabelled.mimetype == "application/json"
    assert "html" not in relabelled.headers["Content-Type"]
    assert relabelled.headers["X-Content-Type-Options"] == "nosniff"
    bridge.upstream_content_type = "application/json"

    print("✓ Bridge responses are always served as JSON")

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
    routes.setup_profile_manager = original_profiles

print()
print("✓ Nuvio routes test passed")
