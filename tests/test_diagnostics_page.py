from app.api import routes
from app.api.server import OrionAPIServer


print("=" * 60)
print("ORION DIAGNOSTICS PAGE TEST")
print("=" * 60)
print()


SNAPSHOT = {
    "status": "warning",
    "label": "Warning",
    "generated_at": "2026-09-02T12:00:00+00:00",
    "counts": {
        "healthy": 5,
        "warning": 1,
        "action_required": 1,
    },
    "checks": [
        {
            "id": "docker",
            "name": "Docker engine",
            "status": "healthy",
            "label": "Healthy",
            "summary": "Docker Desktop is available to StreamGaffer.",
            "guidance": "No action is required.",
            "detail": None,
        },
        {
            "id": "output_signal_capability",
            "name": "Signal reporting",
            "status": "healthy",
            "label": "Healthy",
            "summary": (
                "Your television can report the picture signal it receives."
            ),
            "guidance": "Results appear in Playback History.",
            "detail": "Television: resolution",
        },
        {
            "id": "services",
            "name": "Configured services",
            "status": "warning",
            "label": "Warning",
            "summary": "Three of four services are responding.",
            "guidance": "Open the affected service page.",
            "detail": "One service needs attention.",
        },
        {
            "id": "ffprobe",
            "name": "Playback analysis",
            "status": "action_required",
            "label": "Action required",
            "summary": "FFprobe is unavailable.",
            "guidance": "Install FFmpeg, then restart StreamGaffer.",
            "detail": None,
        },
    ],
}


class FakeDiagnostics:

    def __init__(self):

        self.calls = []

    def run(self, services=None, force=False):

        self.calls.append(
            {
                "services": services,
                "force": force,
            }
        )

        return SNAPSHOT

    def report(self, snapshot):

        assert snapshot is SNAPSHOT

        return (
            "STREAMGAFFER SAFE DIAGNOSTIC REPORT\n"
            "Overall status: Warning\n"
            "No private values included.\n"
        )


class FakeCinemaCheckup:

    def __init__(self):

        self.snapshot = None

    def latest(self):

        return self.snapshot

    def report(self, snapshot):

        assert snapshot is self.snapshot

        return (
            "Overall status: Ready\n"
            "No private values included.\n"
        )


original_diagnostics = routes.system_diagnostics
original_service_get_all = routes.service_status.get_all
original_cinema_checkup = routes.cinema_checkup
original_cinema_state_monitor = routes.cinema_state_monitor

try:

    fake_diagnostics = FakeDiagnostics()
    routes.system_diagnostics = fake_diagnostics
    routes.service_status.get_all = lambda: [
        {
            "name": "AIOStreams",
            "healthy": True,
        }
    ]
    fake_cinema_checkup = FakeCinemaCheckup()
    routes.cinema_checkup = fake_cinema_checkup

    server = OrionAPIServer()
    client = server.app.test_client()

    response = client.get("/diagnostics")
    page = response.get_data(as_text=True)

    assert response.status_code == 200
    assert "Health &amp; Diagnostics" in page
    assert "StreamGaffer checkup." in page
    assert "Overall state" in page
    assert "Warning" in page
    assert "Docker engine" in page
    assert "Signal reporting" in page
    assert "Your television can report the picture signal it receives." in page
    assert "verification is unavailable" not in page
    assert "Configured services" in page
    assert "Playback analysis" in page
    assert "What to do:" in page
    assert "Copy safe report" in page
    assert "Download safe report" in page
    assert "STREAMGAFFER SAFE DIAGNOSTIC REPORT" in page
    assert 'href="/diagnostics?refresh=1"' in page
    assert 'href="/diagnostics/report"' in page
    assert "navigator.clipboard.writeText" in page

    print("✓ Diagnostics page explains every system check")
    print("✓ Refresh, copy and download actions are displayed")

    refresh_response = client.get(
        "/diagnostics?refresh=1"
    )

    assert refresh_response.status_code == 200
    assert fake_diagnostics.calls[-1]["force"] is True

    print("✓ User can explicitly refresh diagnostics")

    report_response = client.get(
        "/diagnostics/report"
    )
    report = report_response.get_data(
        as_text=True
    )

    assert report_response.status_code == 200
    assert report_response.mimetype == "text/plain"
    assert (
        report_response.headers["Content-Disposition"]
        == "attachment; filename=streamgaffer-diagnostics.txt"
    )
    assert (
        report_response.headers["Cache-Control"]
        == "no-store"
    )
    assert (
        report_response.headers["X-Content-Type-Options"]
        == "nosniff"
    )
    assert "STREAMGAFFER SAFE DIAGNOSTIC REPORT" in report
    assert "CINEMA CHECKUP" in report
    assert "has not been run yet" in report

    print("✓ Safe report downloads without browser caching")
    print("✓ Report notes when Cinema Checkup has not been run yet")

    fake_cinema_checkup.snapshot = {
        "generated_at": "2026-09-02T12:05:00+00:00",
        "label": "Ready",
        "checks": [],
    }

    report_with_checkup = client.get(
        "/diagnostics/report"
    ).get_data(as_text=True)

    assert "LAST SAVED CINEMA CHECKUP" in report_with_checkup
    assert "2026-09-02T12:05:00+00:00" in report_with_checkup
    assert "can differ from the live checks above" in report_with_checkup
    assert "has not been run yet" not in report_with_checkup
    assert "Overall status: Ready" in report_with_checkup

    print("✓ Report includes Cinema Checkup results once available")

    class FakeEmbyWarning:

        def get(self):
            return {
                "active": True,
                "components": {
                    "display": {
                        "status": "warning",
                        "message": (
                            "Emby is set to switch the display, but Windows "
                            "has not reached this title's refresh rate. "
                            "Turn Display Control on in the Emby app."
                        ),
                    },
                },
            }

    routes.cinema_state_monitor = FakeEmbyWarning()
    warning_page = client.get("/diagnostics").get_data(as_text=True)
    warning_report = client.get(
        "/diagnostics/report"
    ).get_data(as_text=True)
    assert "Active Emby display check" in warning_page
    assert "Turn Display Control on in the Emby app" in warning_page
    assert "final HDMI signal" in warning_page
    assert "ACTIVE EMBY DISPLAY CHECK" in warning_report
    assert "Turn Display Control on in the Emby app" in warning_report

    print("✓ Live Emby refresh warning appears in Diagnostics and safe report")

    # ---- One-click fix for a player's blocked connection -------------

    assert "fix-player-connection" not in page

    SNAPSHOT["checks"].append(
        {
            "id": "connections",
            "name": "Player and phone connections",
            "status": "action_required",
            "label": "Action required",
            "summary": "Windows has taken over the connection MPC-HC uses.",
            "guidance": "Press the Fix button.",
            "detail": None,
            "fixes": [{"player_id": "mpc-hc", "name": "MPC-HC"}],
        }
    )

    fix_calls = []

    def fake_fix(player_id):
        fix_calls.append(player_id)
        return {
            "ok": player_id == "mpc-hc",
            "message": f"Result for {player_id}.",
        }

    fake_diagnostics.fix_player_connection = fake_fix

    fix_page = client.get("/diagnostics").get_data(as_text=True)

    assert 'action="/diagnostics/fix-player-connection"' in fix_page
    assert 'name="player_id" value="mpc-hc"' in fix_page
    assert "Fix MPC-HC for me" in fix_page
    assert "your place in the film is" in fix_page
    assert f'name="token" value="{routes.service_control_token}"' in fix_page

    print("✓ A fixable connection problem shows one plain Fix button")

    refused = client.post(
        "/diagnostics/fix-player-connection",
        data={"player_id": "mpc-hc", "token": "wrong"},
    )

    assert refused.status_code == 403
    assert fix_calls == []

    print("✓ The fix is refused without the page's own token")

    fixed = client.post(
        "/diagnostics/fix-player-connection",
        data={
            "player_id": "mpc-hc",
            "token": routes.service_control_token,
        },
    )

    assert fixed.status_code == 302
    assert fix_calls == ["mpc-hc"]
    assert "fix_status=fixed" in fixed.headers["Location"]

    result_page = client.get(fixed.headers["Location"]).get_data(
        as_text=True
    )

    assert "Result for mpc-hc." in result_page
    assert "fix-result status-healthy" in result_page

    failed = client.post(
        "/diagnostics/fix-player-connection",
        data={
            "player_id": "vlc",
            "token": routes.service_control_token,
        },
    )

    assert "fix_status=failed" in failed.headers["Location"]
    assert "fix-result status-action_required" in client.get(
        failed.headers["Location"]
    ).get_data(as_text=True)

    print("✓ Pressing Fix runs the repair and shows what happened")

    # ---- Protect my connections --------------------------------------

    assert "protect-connections" not in fix_page

    SNAPSHOT["checks"].append(
        {
            "id": "connection_protection",
            "name": "Connection protection",
            "status": "warning",
            "label": "Warning",
            "summary": "Not yet protected: StreamGaffer.",
            "guidance": "Press Protect my connections.",
            "detail": None,
            "protect": True,
        }
    )

    protect_calls = []

    def fake_protect():
        protect_calls.append(1)
        return {"ok": True, "message": "Protected now."}

    fake_diagnostics.protect_connections = fake_protect

    protect_page = client.get("/diagnostics").get_data(as_text=True)

    assert 'action="/diagnostics/protect-connections"' in protect_page
    assert "Protect my connections" in protect_page
    assert "Do you want to allow" in protect_page

    assert client.post(
        "/diagnostics/protect-connections", data={"token": "wrong"}
    ).status_code == 403
    assert protect_calls == []

    protected = client.post(
        "/diagnostics/protect-connections",
        data={"token": routes.service_control_token},
    )

    assert protected.status_code == 302
    assert protect_calls == [1]
    assert "Protected now." in client.get(
        protected.headers["Location"]
    ).get_data(as_text=True)

    print(
        "✓ Protect my connections shows one button, needs the page's "
        "token, and reports the result"
    )

    assert 'class="button fix-button restart-button"' not in protect_page

    SNAPSHOT["checks"][-1]["protect"] = False
    SNAPSHOT["checks"][-1]["restart"] = True

    restart_page = client.get("/diagnostics").get_data(as_text=True)

    assert 'class="button fix-button restart-button"' in restart_page
    assert 'action="/diagnostics/protect-connections"' not in restart_page
    assert "This page reloads by itself" in restart_page
    # Only the refusal is exercised: a real call would restart the app.
    assert client.post(
        "/diagnostics/restart", data={"token": "wrong"}
    ).status_code == 403

    print(
        "✓ When only a restart is left, the row offers Restart "
        "StreamGaffer right there instead of the Protect button"
    )

finally:

    routes.system_diagnostics = original_diagnostics
    routes.service_status.get_all = original_service_get_all
    routes.cinema_checkup = original_cinema_checkup
    routes.cinema_state_monitor = original_cinema_state_monitor

print()
print("✓ Orion diagnostics page test passed")
