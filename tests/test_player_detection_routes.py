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

        # Detect players tells the page when what it shows is out of date:
        # the response carries a fingerprint of who is installed and who is
        # too old, and the page was drawn with the same kind of fingerprint.
        rows_now = routes._detected_players(fresh=True)
        signature = routes._players_signature(rows_now)
        assert signature and "mpc-be=" in signature
        body = client.post(
            "/players/detect", data={"token": token}
        ).get_json()
        assert body["signature"] == signature
        shown = [dict(row) for row in rows_now]
        shown[0] = {**shown[0], "installed": not shown[0]["installed"]}
        assert routes._players_signature(shown) != signature
        shown[0] = {**rows_now[0], "outdated": True}
        assert routes._players_signature(shown) != signature
        assert routes._player_detection_context()["detected_signature"] == signature
        # (a fresh install is sent to the first-run page, which has the panel too)
        home_page = client.get("/", follow_redirects=True).get_data(as_text=True)
        assert 'data-signature="' + signature + '"' in home_page
        print("✓ Detect players sends a fingerprint so a page that is out of "
              "date (an uninstall, a version update) knows to refresh")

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
        # Ticked or saved is not enough: a player that runs on this PC and is
        # not installed has nothing left to use (test PC, 6 October 2026).
        assert not show["vlc"] and not show["mpc-be"]
        assert not show["mpv"] and not show["kodi"]
        # A server shows because an address is saved for it, not because it
        # happens to be ticked under Playback monitoring.
        assert show["plex"] and not show["jellyfin"] and not show["emby"]
        assert show["any_server"] and show["servers_in_use"]
        assert show["servers_open"]
        print("✓ An uninstalled player is not shown just because it is still "
              "ticked or saved")

        # VLC and Kodi can be on another computer, so an address that is not
        # this PC keeps them visible without an install here.
        remote = routes._player_visibility(
            {
                "providers": ["VLC", "Kodi"],
                "media": {
                    "playback": {
                        "vlc_host": "192.168.1.70:8080",
                        "kodi_host": "kodi.example.test:8080",
                    }
                },
            }
        )
        assert remote["vlc"] and remote["kodi"] and remote["kodi_card"]
        # The same players pointing at this PC are stale once uninstalled.
        local = routes._player_visibility(
            {
                "providers": ["VLC", "Kodi"],
                "media": {
                    "playback": {
                        "vlc_host": "localhost:8080",
                        "kodi_host": "127.0.0.1:8080",
                    }
                },
            }
        )
        assert not local["vlc"] and not local["kodi"] and not local["kodi_card"]
        assert routes._address_is_this_pc("")
        assert routes._address_is_this_pc("http://localhost:8080/")
        assert routes._address_is_this_pc("[::1]:8080")
        assert not routes._address_is_this_pc("192.168.1.70:8080")
        print("✓ Kodi and VLC on another computer stay visible; ones pointing "
              "at this PC go when uninstalled")

        # A fresh profile with nothing saved: the media-server section stays
        # closed, even with every connection ticked under monitoring.
        everything_ticked = routes._player_visibility(
            {
                "providers": [
                    "AIOStreams", "Jellyfin", "Emby", "Plex", "Kodi", "VLC",
                ],
                "media": {"playback": {"player": "Stremio"}},
            }
        )
        assert not everything_ticked["servers_open"]
        assert not everything_ticked["any_server"]
        assert not everything_ticked["kodi_card"]
        print("✓ The media-server section stays closed until a server is "
              "actually set up")

        # The monitoring list and the preferred/backup menus only offer
        # players and servers that are here or already ticked.
        visible = routes._provider_visibility(
            routes._player_visibility(
                {"providers": [], "media": {"playback": {"player": "Stremio"}}}
            ),
            ["Kodi"],
            ["AIOStreams"],
        )
        # A service shows only when one is set up (or already ticked).
        assert visible["AIOStreams"] and not visible["UsenetStreamer"]
        assert visible["MPC-HC"] and visible["PotPlayer"]  # found here
        # Ticked, but not installed and no address for another computer:
        # nothing left to monitor.
        assert not visible["Kodi"]
        assert not visible["VLC"] and not visible["Jellyfin"]
        # A service that is ticked stays; so does a server.
        ticked = routes._provider_visibility(
            routes._player_visibility(
                {"providers": [], "media": {"playback": {"player": "Stremio"}}}
            ),
            ["Jellyfin", "UsenetStreamer"],
            [],
        )
        assert ticked["Jellyfin"] and ticked["UsenetStreamer"]
        print("✓ Connection menus offer only what is here or already chosen")

        quiet = routes._player_visibility(
            {"providers": [], "media": {"playback": {"player": "Stremio"}}}
        )
        assert not quiet["any_server"] and not quiet["vlc"]
        print("✓ With nothing in use, a server is not offered up front")

        choices = routes._stremio_external_player_choices(
            {"media": {"playback": {"stremio_external_player": "mpc-be"}}}
        )
        # mpc-be is saved but not installed: it is not offered.
        assert choices == ("mpc-hc",)
        print("✓ Stremio's external-player menu lists only players that are "
              "installed, not an uninstalled saved choice")
        # Settings holds a box for each server's and player's key. Only the
        # ones that are here, set up, or already hold a key are shown.
        def status(configured):
            return {"configured": configured, "available": True, "message": None}

        saved = {
            name: getattr(routes, name)
            for name in (
                "_jellyfin_setting_status", "_emby_setting_status",
                "_plex_setting_status", "_kodi_setting_status",
                "_vlc_setting_status",
            )
        }
        routes._jellyfin_setting_status = lambda: status(False)
        routes._emby_setting_status = lambda: status(False)
        routes._plex_setting_status = lambda: status(True)  # a key is saved
        routes._kodi_setting_status = lambda: status(False)
        routes._vlc_setting_status = lambda: status(True)  # key kept after uninstall

        original_snapshot = routes.setup_profile_manager.snapshot
        routes.setup_profile_manager.snapshot = lambda: {
            "version": 1,
            "providers": [],
            "services": [],
            "media": {"playback": {
                "player": "Stremio",
                # VLC is gone from this PC but its key and local address stay.
                "vlc_host": "localhost:8080",
            }},
        }

        try:
            settings_page = client.get("/settings").get_data(as_text=True)
        finally:
            routes.setup_profile_manager.snapshot = original_snapshot
            for name, value in saved.items():
                setattr(routes, name, value)

        def panel(key):
            marker = f'data-settings-panel="{key}"'
            start = settings_page.rfind("<details", 0, settings_page.index(marker))
            return settings_page[start:settings_page.index(">", start)]

        assert "not-installed" in panel("jellyfin")
        assert "not-installed" in panel("emby")
        assert "not-installed" in panel("kodi")
        assert "not-installed" in panel("vlc")
        assert "not-installed" not in panel("plex")  # its key is saved
        assert "Using Jellyfin, Emby, Plex, Kodi or VLC?" in settings_page
        print("? Settings shows a key box only for what is here, set up, or "
              "already holding a key, and says where to add the rest")

        # The tray menu lists only players that are installed - none greyed
        # out for players that are not here.
        class FakeRegistry:
            def public_catalog(self):
                return [
                    {"id": "stremio", "name": "Stremio", "available": True,
                     "can_open": True, "running": False},
                    {"id": "mpc-be", "name": "MPC-BE", "available": False,
                     "can_open": False, "running": False},
                    {"id": "emby-theater", "name": "Emby Theater",
                     "available": False, "can_open": False,
                     "running": False},
                ]

        original_registry = routes.player_capability_registry
        routes.player_capability_registry = FakeRegistry()

        try:
            tray = client.get("/tray/players").get_json()
        finally:
            routes.player_capability_registry = original_registry

        assert [player["id"] for player in tray["players"]] == ["stremio"]
        print("✓ The tray menu lists only players that are installed")
    finally:
        routes.player_detector = original_detector
        routes._DETECTED_PLAYER_CONTROLLERS.clear()
        routes._DETECTED_PLAYER_CONTROLLERS.update(original_controllers)

print()
print("✓ Player detection routes test passed")

