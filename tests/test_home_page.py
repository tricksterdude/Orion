from types import SimpleNamespace

from app.api import routes
from app.api.server import OrionAPIServer
from app.audio.guidance_status import audio_guidance_status


print("=" * 60)
print("ORION HOME PAGE TEST")
print("=" * 60)
print()

originals = {
    "history_read": routes.history_store.read,
    "service_get_all": routes.service_status.get_all,
    "update_get_all": routes.container_update_status.get_all,
    "discover": routes.service_discovery.discover,
    "diagnostics": routes.system_diagnostics,
    "nuvio": routes.nuvio_controller,
    "bridge": routes.nuvio_bridge,
    "stremio": routes.stremio_controller,
    "checkup_latest": routes.cinema_checkup.latest,
    "setup_status": routes._setup_profile_status,
    "profile_completed": routes.setup_profile_manager.completed,
    "tmdb_status": routes._tmdb_setting_status,
    "provider_failover": routes.provider_failover_status.get(),
    "playback_analysis": routes.playback_analysis_status.get(),
    "recovery_status": routes.display_recovery_status.get(),
}


class HomeNuvio:
    def status(self):
        return {
            "state": "stopped", "installed": True,
            "running": False, "ready": True,
            "can_launch": True, "version": "1.1.22",
            "playback_detection": True,
            "telemetry_confirmed": True,
            "message": "Nuvio Desktop is installed.",
        }


class HomeStremio:
    def status(self):
        return {"state": "stopped", "can_launch": True}


class HomeBridge:
    @staticmethod
    def manifest_url():
        return "http://127.0.0.1:8765/players/nuvio/bridge/manifest.json"

    def readiness(self, nuvio_status=None, enabled_providers=None):
        return {
            "ready": True,
            "message": "AIOStreams via StreamGaffer is ready to install in Nuvio.",
            "service_configured": True, "linked": True,
            "nuvio_installed": True, "nuvio_supported": True,
            "provider_enabled": True, "manifest_available": True,
            "manifest_url": self.manifest_url(),
            "template_version": "3.2.5",
        }


class HomeDiagnostics:
    def run(self, services=None, force=False):
        return self.cached_snapshot()

    def cached_snapshot(self):
        return {
            "status": "healthy", "label": "Healthy",
            "generated_at": "2026-09-02T12:00:00+00:00",
            "counts": {"healthy": 7, "warning": 0, "action_required": 0},
            "checks": [{"id": str(index)} for index in range(7)],
        }


services = [
    {
        "name": "AIOStreams", "slug": "aiostreams",
        "container": "aiostreams", "port": 3500,
        "url": "http://localhost:3500", "healthy": True,
        "status_code": 200, "response_time": 12.5,
    },
    {
        "name": "NZBDAV", "slug": "nzbdav", "container": "nzbdav",
        "port": 8500, "url": "http://localhost:8500", "healthy": False,
        "status_code": None, "response_time": None,
    },
    {
        "name": "NZBHydra2", "slug": "nzbhydra2",
        "container": "nzbhydra2", "port": 5076,
        "url": "http://localhost:5076", "healthy": True,
        "status_code": 200, "response_time": 18.4,
    },
]

updates = [
    {
        "name": "AIOStreams", "slug": "aiostreams",
        "container": "aiostreams",
        "image": "ghcr.io/viren070/aiostreams:latest",
        "status": "available", "update_available": True,
        "message": "Update available.",
    },
    {
        "name": "UsenetStreamer", "slug": "usenetstreamer",
        "container": "usenetstreamer",
        "image": "gavpyro/usenetstreamer:latest",
        "status": "current", "update_available": False,
        "message": "Up to date.",
    },
]

discovery = {
    "candidates": [{
        "id": "example-service-8088", "name": "example-service",
        "container": "example-service", "image": "example/service:latest",
        "port": 8088, "url": "http://localhost:8088",
        "running": True, "status": "running", "health": "healthy",
    }],
    "errors": [],
}

try:
    routes.history_store.read = lambda limit=100: [
        {"session_id": "one"}, {"session_id": "two"},
    ]
    routes.service_status.get_all = lambda: services
    routes.container_update_status.get_all = lambda: updates
    routes.service_discovery.discover = lambda configured_services=None: discovery
    routes.system_diagnostics = HomeDiagnostics()
    routes.nuvio_controller = HomeNuvio()
    routes.nuvio_bridge = HomeBridge()
    routes.stremio_controller = HomeStremio()
    routes.cinema_checkup.latest = lambda: {
        "status": "healthy", "label": "Ready",
    }
    routes._setup_profile_status = lambda: {
        "available": True, "completed": True,
    }
    routes.setup_profile_manager.completed = lambda: True
    routes._tmdb_setting_status = lambda: {
        "available": True, "configured": False,
    }
    routes.provider_failover_status.set({
        "enabled": True,
        "state": "backup",
        "label": "Backup playback connection active",
        "summary": (
            "AIOStreams remained unavailable, so StreamGaffer is "
            "monitoring UsenetStreamer."
        ),
        "preferred": "AIOStreams",
        "backup": "UsenetStreamer",
        "active": ["UsenetStreamer"],
    })
    routes.playback_analysis_status.failed("Nuvio")

    client = OrionAPIServer().app.test_client()
    response = client.get("/")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "<title>StreamGaffer</title>" in page
    assert "Launch a player and let StreamGaffer coordinate the cinema." in page
    assert "Launch Stremio" in page
    assert "Launch Nuvio" in page
    assert 'action="/services/aiostreams/stremio/launch"' in page
    assert 'action="/players/nuvio/launch"' in page
    assert routes.service_control_token in page
    assert 'data-player-id="stremio"' in page
    assert 'data-player-id="nuvio"' in page
    assert "/players/status" in page

    print("✓ Player launches appear once in one compact area")

    players_status = client.get("/players/status")
    players_json = players_status.json

    assert players_status.status_code == 200
    assert "no-store" in players_status.headers["Cache-Control"]
    players_by_id = {
        player["id"]: player for player in players_json["player_capabilities"]
    }
    assert players_by_id["stremio"]["can_open"] is True
    assert players_by_id["nuvio"]["can_open"] is True
    assert players_by_id["stremio"]["running"] is False

    # A player's launch button is only rendered with its enabled/disabled
    # state from the initial page render - this endpoint is what the
    # homepage polls afterwards to keep that state live without a reload,
    # so it must reflect changes that happen after the page was served.
    home_stremio = routes.stremio_controller
    routes.stremio_controller = type(
        "LiveStremio", (), {"status": lambda self: {"state": "unavailable", "can_launch": False}}
    )()
    try:
        refreshed_status = client.get("/players/status")
        refreshed_by_id = {
            player["id"]: player
            for player in refreshed_status.json["player_capabilities"]
        }
        assert refreshed_by_id["stremio"]["can_open"] is False
    finally:
        routes.stremio_controller = home_stremio

    # The homepage's own JS swaps a launch button's label to "Running"
    # using this same running flag - a real player being open must be
    # distinguishable from merely being installed and idle.
    original_stremio = routes.stremio_controller
    routes.stremio_controller = type(
        "RunningStremio", (), {"status": lambda self: {"state": "ready", "can_launch": True, "running": True}}
    )()
    try:
        running_status = client.get("/players/status")
        running_by_id = {
            player["id"]: player
            for player in running_status.json["player_capabilities"]
        }
        assert running_by_id["stremio"]["running"] is True
    finally:
        routes.stremio_controller = original_stremio

    print("✓ Player launch buttons can refresh their state live, not just on page load")

    # A launch result banner is baked into the page from the redirect's
    # query string, not JS-driven, so it never went away on its own once
    # the player actually stopped - the homepage's live poll needs to know
    # which player the banner is about to clear it. Every player's launch
    # route must tag its redirect the same way for this to work uniformly.
    tagged_notice_page = client.get(
        "/?update_status=updated"
        "&update_message=Stremio+launched.&update_player_id=stremio"
    ).get_data(as_text=True)
    assert 'id="player-launch-notice"' in tagged_notice_page
    assert 'data-player-id="stremio"' in tagged_notice_page

    untagged_notice_page = client.get(
        "/?update_status=updated"
        "&update_message=Something+happened."
        "&update_player_id=not-a-real-player"
    ).get_data(as_text=True)
    assert "Something happened." in untagged_notice_page
    assert 'id="player-launch-notice"' not in untagged_notice_page

    print(
        "✓ A launch result banner is tagged with its player so the live "
        "poll can clear it once that player stops"
    )

    destinations = (
        "Cinema Checkup", "Operations", "Diagnostics",
        "Setup", "Settings", "Playback History",
    )
    for destination in destinations:
        assert page.count(f'>{destination}<') == 1

    for target in (
        "/operations", "/checkup", "/diagnostics",
        "/setup", "/settings", "/history/view",
    ):
        assert f'href="{target}"' in page

    assert "state-green" in page
    assert "state-amber" in page
    assert "state-red" in page
    assert 'window.location.assign(link.href)' in page
    assert 'button.textContent = "Launching…"' in page
    assert 'window.addEventListener("pageshow"' in page
    assert 'link.classList.remove("opening")' in page
    assert "status.dataset.originalHtml" in page

    print("✓ Coloured controls summarise every destination and respond immediately")

    # Service health, container updates, Docker discovery and diagnostics
    # are live checks that would otherwise block the homepage for several
    # seconds - the page must render instantly with placeholders and fill
    # in the real values from a background fetch instead.
    assert 'id="operations-control-status"' in page
    assert 'id="diagnostics-control-status"' in page
    # A fresh cached diagnostics snapshot is available (see HomeDiagnostics
    # above), so the real status renders immediately rather than a
    # "Checking..." placeholder that would flash on every home visit.
    assert "7/7 checks healthy" in page
    assert "Checking…" not in page
    assert "/dashboard/status" in page

    status_response = client.get("/dashboard/status")
    status_json = status_response.json

    assert status_response.status_code == 200
    assert "no-store" in status_response.headers["Cache-Control"]
    assert status_json["healthy_count"] == 2
    assert status_json["service_count"] == 3
    assert status_json["update_count"] == 1
    assert status_json["discovered_service_count"] == 1
    assert status_json["discovery_errors"] == []
    assert status_json["diagnostics_status"] == "healthy"
    assert status_json["diagnostics_healthy_count"] == 7
    assert status_json["diagnostics_total_checks"] == 7

    print("✓ Live checks stay off the homepage's critical path")

    assert "Live cinema signal" in page
    assert 'id="audio-guidance"' in page
    assert 'action="/audio-guidance/open-settings"' in page
    assert "/audio-guidance/status" in page
    assert routes.audio_guidance_token in page
    assert "Cinema state" in page
    assert 'id="cinema-state"' in page
    assert "/cinema-state/status" in page
    assert "Read-only observation" in page
    assert 'id="provider-failover"' in page
    assert "Backup playback connection active" in page
    assert "/provider-failover/status" in page
    assert 'id="playback-analysis"' in page
    assert "Nuvio playback needs attention" in page
    assert "The display and audio were left unchanged" in page
    assert "/playback-analysis/status" in page

    failover_response = client.get(
        "/provider-failover/status"
    )
    assert failover_response.status_code == 200
    assert failover_response.json["state"] == "backup"
    assert "no-store" in failover_response.headers[
        "Cache-Control"
    ]

    analysis_response = client.get(
        "/playback-analysis/status"
    )
    assert analysis_response.status_code == 200
    assert analysis_response.json["state"] == "failed"
    assert "private" not in analysis_response.get_data(
        as_text=True
    ).casefold()
    assert "no-store" in analysis_response.headers[
        "Cache-Control"
    ]

    print("✓ Live playback signal and read-only state remain on the homepage")

    operations_only = (
        "localhost:3500", "Remove NZBHydra2",
        "example/service:latest", "Add service",
        "Update AIOStreams", routes.nuvio_bridge.manifest_url(),
    )
    for text in operations_only:
        assert text not in page

    assert page.count("Launch Stremio") == 1
    assert page.count("Launch Nuvio") == 1

    print("✓ Detailed operations and duplicate actions are absent")

    audio_guidance_status.update(
        SimpleNamespace(
            title="Guided Test",
            immersive_audio="Dolby Atmos",
        ),
        session_id="home-page-guided-session",
        guided_recommendation=(
            "This title appears to be Dolby Atmos - in Windows Sound "
            "settings, consider selecting Dolby Atmos for home theater "
            "for your receiver's output."
        ),
    )

    # A guided recommendation only ever exists in the guided setting; in
    # Automatic mode the format buttons replace "Open sound settings".
    original_spatial_mode = routes.spatial_audio_controller.mode
    routes.spatial_audio_controller.mode = lambda: "guided"

    try:
        guided_response = client.get("/")
        guided_page = guided_response.get_data(as_text=True)

        assert guided_response.status_code == 200
        # The apostrophe in "receiver's" is HTML-escaped by Jinja
        # autoescaping, so the substring checked here stops just short
        # of it rather than matching the raw text verbatim.
        assert (
            "This title appears to be Dolby Atmos - in Windows Sound "
            "settings, consider selecting Dolby Atmos for home theater "
            "for your receiver" in guided_page
        )

        # The action panel (with its "Open sound settings" button) must
        # actually be visible for this, not left behind "hidden" markup.
        action_start = guided_page.index('id="audio-guidance-action"')
        action_tag_end = guided_page.index(">", action_start)
        action_opening_tag = guided_page[action_start:action_tag_end]

        assert "hidden" not in action_opening_tag
        assert "Open sound settings" in guided_page
    finally:
        routes.spatial_audio_controller.mode = original_spatial_mode
        audio_guidance_status.clear()

    print(
        "✓ A guided-mode recommendation shows on the homepage with its "
        "action button"
    )

    operations_response = client.get("/operations")
    operations_page = operations_response.get_data(as_text=True)

    assert operations_response.status_code == 200
    assert "<title>Operations · StreamGaffer</title>" in operations_page
    assert "← Back to StreamGaffer" in operations_page
    assert "localhost:3500" in operations_page
    assert "HTTP&nbsp;200&nbsp;·&nbsp;12.5&nbsp;ms" in operations_page
    assert "NZBDAV" in operations_page
    assert "No response" in operations_page
    assert "Remove NZBHydra2" in operations_page
    assert routes.optional_service_token in operations_page
    assert ">Delete</button>" in operations_page
    assert 'action="/services/nzbdav/forget"' in operations_page
    assert "Delete NZBHydra2?" in operations_page
    assert routes.monitored_service_token in operations_page
    assert 'action="/services/nzbhydra2/remove"' in operations_page
    assert "example/service:latest" in operations_page
    assert "Add service" in operations_page
    assert routes.service_registration_token in operations_page
    assert "1 update available" in operations_page
    assert "Update AIOStreams" in operations_page
    assert routes.container_update_token in operations_page
    assert routes.nuvio_bridge.manifest_url() in operations_page
    assert "Existing configuration linked" in operations_page
    assert "last checked 3.2.5" in operations_page
    assert "Copy URL" in operations_page
    assert operations_page.count("Open details →") == len(
        services
    )
    assert 'class="service-link"' in operations_page

    home_only = (
        "Launch Stremio", "Launch Nuvio", "Live cinema signal",
        "Playback History", "Cinema Checkup",
    )
    for text in home_only:
        assert text not in operations_page

    print("✓ Operations contains maintenance without homepage duplication")

    routes.container_update_status.get_all = lambda: [
        {**item, "status": "current", "update_available": False}
        for item in updates
    ]
    current_page = client.get("/operations").get_data(as_text=True)
    assert "No updates available" in current_page
    assert "updates-panel-current" in current_page
    assert 'class="grid update-list"' not in current_page
    assert "Update AIOStreams" not in current_page

    print("✓ Current containers use a compact status")

    result_page = client.get(
        "/operations?update_status=updated"
        "&update_message=AIOStreams+updated+successfully."
    ).get_data(as_text=True)
    assert "AIOStreams updated successfully." in result_page
    assert "window.history.replaceState" in result_page

    print("✓ Maintenance results return to Operations")

    routes.display_recovery_status.set({
        "status": "restored",
        "message": (
            "StreamGaffer recovered from an interrupted cinema "
            "session and restored the display to 3840x2160 at 120 Hz."
        ),
    })
    restored_page = client.get("/").get_data(as_text=True)
    assert "Display restored" in restored_page
    assert ">OK<" in restored_page
    assert 'action="/recovery-status/acknowledge"' in restored_page
    assert routes.recovery_status_token in restored_page

    assert 'id="restart-orion-button-home"' in restored_page
    assert routes.settings_management_token in restored_page

    print(
        "✓ A permanent restart control is always available on the "
        "homepage, wired with a real settings token"
    )

    denied = client.post(
        "/recovery-status/acknowledge",
        data={"token": "wrong"},
    )
    assert denied.status_code == 403
    assert routes.display_recovery_status.get()["status"] == "restored"

    acknowledged = client.post(
        "/recovery-status/acknowledge",
        data={"token": routes.recovery_status_token},
        follow_redirects=True,
    )
    acknowledged_page = acknowledged.get_data(as_text=True)
    assert acknowledged.status_code == 200
    assert routes.display_recovery_status.get()["status"] == "none"
    assert "Display restored" not in acknowledged_page

    print("✓ Display restored can be acknowledged from the homepage")

    routes.display_recovery_status.set({
        "status": "display_target_unavailable",
        "message": (
            "StreamGaffer could not find the display you selected in "
            "Setup (it may be disconnected or no longer unique). "
            "Display switching is paused until it's reconnected or "
            "a different one is chosen in Setup."
        ),
    })
    unavailable_page = client.get("/").get_data(as_text=True)
    assert "Display not found" in unavailable_page
    assert "Display switching is paused until" in unavailable_page
    assert (
        "reconnected or a different one is chosen in Setup"
        in unavailable_page
    )
    assert 'href="/setup"' in unavailable_page
    assert ">OK<" in unavailable_page

    routes.display_recovery_status.clear()

    print(
        "✓ A lost display target is surfaced on the homepage with a "
        "link straight to Setup, not silently dropped"
    )

finally:
    routes.history_store.read = originals["history_read"]
    routes.service_status.get_all = originals["service_get_all"]
    routes.container_update_status.get_all = originals["update_get_all"]
    routes.service_discovery.discover = originals["discover"]
    routes.system_diagnostics = originals["diagnostics"]
    routes.nuvio_controller = originals["nuvio"]
    routes.nuvio_bridge = originals["bridge"]
    routes.stremio_controller = originals["stremio"]
    routes.cinema_checkup.latest = originals["checkup_latest"]
    routes._setup_profile_status = originals["setup_status"]
    routes.setup_profile_manager.completed = originals["profile_completed"]
    routes._tmdb_setting_status = originals["tmdb_status"]
    routes.provider_failover_status.set(
        originals["provider_failover"]
    )
    routes.playback_analysis_status.clear()
    if originals["playback_analysis"]["state"] == "failed":
        routes.playback_analysis_status.failed(
            originals["playback_analysis"]["player"]
        )
    routes.display_recovery_status.set(originals["recovery_status"])

print()
print("✓ Orion home page test passed")
