import tempfile
from pathlib import Path

from app.api import routes
from app.api.server import OrionAPIServer
from app.player_detection import PlayerDetector, PlayerLocationStore


print("=" * 60)
print("PLAYER DETECTION ROUTES TEST")
print("=" * 60)
print()


def make_file(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


class Controller:
    executable = Path()


original_detector = routes.player_detector
original_controllers = dict(routes._DETECTED_PLAYER_CONTROLLERS)

with tempfile.TemporaryDirectory() as raw:
    root = Path(raw)
    program_files = root / "Program Files"
    make_file(program_files / "MPC-HC" / "mpc-hc64.exe")
    drive = root / "Other drive"
    potplayer = make_file(drive / "Stuff" / "PotPlayerMini64.exe")

    routes.player_detector = PlayerDetector(
        store=PlayerLocationStore(root / "locations.json"),
        environment={"ProgramFiles": str(program_files)},
        registry=False,
        which=lambda name: None,
        drives=[str(drive)],
    )
    controllers = {identifier: Controller() for identifier in ("mpc-hc", "mpc-be")}
    routes._DETECTED_PLAYER_CONTROLLERS.clear()
    routes._DETECTED_PLAYER_CONTROLLERS.update(controllers)

    try:
        client = OrionAPIServer().app.test_client()
        token = routes.settings_management_token

        # Every route needs the protected token.
        for path in (
            "/players/detect",
            "/players/location",
            "/players/location/forget",
        ):
            assert client.post(path, data={"token": "wrong"}).status_code == 403
        print("✓ Detecting and locating players needs the protected token")

        # Quick check: usual folders only, nothing slow.
        response = client.post("/players/detect", data={"token": token})
        body = response.get_json()
        assert response.status_code == 200
        by_id = {row["id"]: row for row in body["players"]}
        assert by_id["mpc-hc"]["installed"]
        assert not by_id["potplayer"]["installed"]
        assert body["searched"] is False
        assert controllers["mpc-hc"].executable == (
            program_files / "MPC-HC" / "mpc-hc64.exe"
        )
        print("✓ Detect players reports what is installed and tells the "
              "controllers where it is")

        # The drive search only runs when asked for.
        assert not routes.player_detector.store.found()
        response = client.post(
            "/players/detect", data={"token": token, "wider": "1"}
        )
        body = response.get_json()
        assert body["searched"] is True
        assert body["newly_found"] == ["PotPlayer"]
        assert body["search_found"] == {"potplayer": str(potplayer)}
        print("✓ Searching the drives is a separate, explicit request, and "
              "what it finds is remembered")

        # Typed-in folder: success.
        mpc_be = make_file(root / "Apps" / "MPC-BE" / "mpc-be64.exe")
        response = client.post(
            "/players/location",
            data={
                "token": token,
                "player": "mpc-be",
                "path": str(mpc_be.parent),
            },
        )
        body = response.get_json()
        assert response.status_code == 200 and body["ok"] is True
        assert {row["id"]: row for row in body["players"]}["mpc-be"][
            "source"
        ] == "manual"
        assert controllers["mpc-be"].executable == mpc_be
        print("✓ A typed-in install folder is accepted and reaches the player")

        # Typed-in folder: refused with a plain reason.
        response = client.post(
            "/players/location",
            data={"token": token, "player": "vlc", "path": str(root)},
        )
        body = response.get_json()
        assert response.status_code == 400 and body["ok"] is False
        assert "was not found in that folder" in body["message"]
        print("✓ A wrong folder is refused with a reason")

        response = client.post(
            "/players/location/forget",
            data={"token": token, "player": "mpc-be"},
        )
        assert response.status_code == 200
        assert "mpc-be" not in routes.player_detector.store.manual()
        print("✓ A typed-in folder can be forgotten")

        # Which settings are shown.
        show = routes._player_visibility(
            {
                "providers": ["VLC", "Jellyfin"],
                "media": {
                    "playback": {
                        "player": "MPC-BE",
                        "kodi_host": "",
                        "plex_host": "192.168.1.5:32400",
                        "stremio_external_player": "mpc-hc",
                    }
                },
            }
        )
        assert show["mpc-hc"] and show["potplayer"]  # found
        assert show["vlc"]  # chosen for monitoring, so never hidden
        assert show["mpc-be"]  # the saved player
        assert not show["mpv"] and not show["kodi"]
        assert show["jellyfin"] and show["plex"] and not show["emby"]
        assert show["any_server"] and show["servers_in_use"]
        print("✓ Players already in use stay visible even if not found")

        quiet = routes._player_visibility(
            {"providers": [], "media": {"playback": {"player": "Stremio"}}}
        )
        assert not quiet["any_server"] and not quiet["vlc"]
        print("✓ With nothing in use, a server is not offered up front")

        choices = routes._stremio_external_player_choices(
            {"media": {"playback": {"stremio_external_player": "mpc-be"}}}
        )
        assert choices == ("mpc-hc", "mpc-be")
        print("✓ Stremio's external-player menu lists only players that are "
              "here, plus the saved choice")
    finally:
        routes.player_detector = original_detector
        routes._DETECTED_PLAYER_CONTROLLERS.clear()
        routes._DETECTED_PLAYER_CONTROLLERS.update(original_controllers)

print()
print("✓ Player detection routes test passed")

