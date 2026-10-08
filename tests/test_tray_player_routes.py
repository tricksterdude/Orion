from app.api import routes
from app.api.server import OrionAPIServer


print("=" * 60)
print("TRAY PLAYER ROUTES TEST")
print("=" * 60)
print()


class Player:

    def __init__(self, name, installed=True):
        self.name = name
        self.installed = installed
        self.launches = 0

    def status(self):
        if self.name == "Stremio":
            return {
                "state": "stopped" if self.installed else "unavailable",
                "can_launch": self.installed,
            }

        return {
            "state": "stopped" if self.installed else "unavailable",
            "installed": self.installed,
            "can_launch": self.installed,
            "playback_capture_active": True,
        }

    def launch(self):
        self.launches += 1
        return {
            "ok": True,
            "playback_capture_active": self.name == "Nuvio",
            "message": f"{self.name} launched.",
        }


class Receiver:

    def __init__(self):
        self.prepared = 0
        self.restored = 0

    def begin(self):
        self.prepared += 1
        return {"status": "prepared", "changed": True, "actions": []}

    def restore(self):
        self.restored += 1
        return {"status": "restored"}


original_stremio = routes.stremio_controller
original_nuvio = routes.nuvio_controller
original_mpc_hc = routes.mpc_hc_controller
original_mpc_be = routes.mpc_be_controller
original_jellyfin_media_player = routes.jellyfin_media_player
original_emby_theater = routes.emby_theater
original_plex_desktop = routes.plex_desktop
original_vlc_desktop = routes.vlc_desktop
original_receiver = routes.receiver_coordinator

try:
    stremio = Player("Stremio")
    nuvio = Player("Nuvio")
    mpc_hc = Player("MPC-HC")
    mpc_be = Player("MPC-BE")
    # Faked for the same reason as the others above - without this,
    # the real DesktopClientLauncher would check the real filesystem of
    # whatever machine happens to run this test, making the catalog
    # below non-deterministic (it could show "available" if someone's
    # actual dev machine happens to have Jellyfin Media Player/Emby
    # Theater installed at one of the guessed candidate paths).
    jellyfin_media_player = Player("Jellyfin Media Player")
    emby_theater = Player("Emby Theater")
    plex_desktop = Player("Plex")
    vlc_desktop = Player("VLC")
    receiver = Receiver()
    routes.stremio_controller = stremio
    routes.nuvio_controller = nuvio
    routes.mpc_hc_controller = mpc_hc
    routes.mpc_be_controller = mpc_be
    routes.jellyfin_media_player = jellyfin_media_player
    routes.emby_theater = emby_theater
    routes.plex_desktop = plex_desktop
    routes.vlc_desktop = vlc_desktop
    routes.receiver_coordinator = receiver
    client = OrionAPIServer().app.test_client()

    remote = client.get(
        "/tray/players",
        environ_base={"REMOTE_ADDR": "192.0.2.10"},
    )
    assert remote.status_code == 403

    catalog = client.get("/tray/players")
    assert catalog.status_code == 200
    assert catalog.headers["Cache-Control"] == "no-store, max-age=0"
    document = catalog.get_json()
    assert document["token"] == routes.service_control_token
    assert document["players"] == [
        {
            "id": "stremio", "name": "Stremio",
            "available": True, "can_open": True, "running": False,
        },
        {
            "id": "nuvio", "name": "Nuvio",
            "available": True, "can_open": True, "running": False,
        },
        {
            "id": "mpc-hc", "name": "MPC-HC",
            "available": True, "can_open": True, "running": False,
        },
        {
            "id": "mpc-be", "name": "MPC-BE",
            "available": True, "can_open": True, "running": False,
        },
        {
            "id": "jellyfin-media-player", "name": "Jellyfin Media Player",
            "available": True, "can_open": True, "running": False,
        },
        {
            "id": "emby-theater", "name": "Emby Theater",
            "available": True, "can_open": True, "running": False,
        },
        {
            "id": "plex", "name": "Plex",
            "available": True, "can_open": True, "running": False,
        },
        {
            "id": "vlc", "name": "VLC",
            "available": True, "can_open": True, "running": False,
        },
    ]

    print("✓ Tray receives a loopback-only supported player list")

    forbidden = client.post(
        "/tray/players/stremio/launch",
        data={"token": "invalid"},
    )
    assert forbidden.status_code == 403
    assert stremio.launches == 0

    launched = client.post(
        "/tray/players/stremio/launch",
        data={"token": routes.service_control_token},
    )
    assert launched.status_code == 200
    assert launched.get_json()["message"] == "Stremio launched."
    assert stremio.launches == 1
    assert receiver.prepared == 1

    launched = client.post(
        "/tray/players/nuvio/launch",
        data={"token": routes.service_control_token},
    )
    assert launched.status_code == 200
    assert nuvio.launches == 1
    assert "cinema switching" in launched.get_json()["message"]

    launched = client.post(
        "/tray/players/mpc-hc/launch",
        data={"token": routes.service_control_token},
    )
    assert launched.status_code == 200
    assert mpc_hc.launches == 1

    launched = client.post(
        "/tray/players/mpc-be/launch",
        data={"token": routes.service_control_token},
    )
    assert launched.status_code == 200
    assert mpc_be.launches == 1

    print("✓ Tray launches Stremio, Nuvio, MPC-HC and MPC-BE safely")

    for new_player, fake in (("plex", plex_desktop), ("vlc", vlc_desktop)):
        launched = client.post(
            f"/tray/players/{new_player}/launch",
            data={"token": routes.service_control_token},
        )
        assert launched.status_code == 200
        assert fake.launches == 1

    print("✓ Tray also launches the Plex and VLC desktop apps")

    unknown = client.post(
        "/tray/players/potplayer/launch",
        data={"token": routes.service_control_token},
    )
    assert unknown.status_code == 404

    print("✓ Unknown players fail closed")
finally:
    routes.stremio_controller = original_stremio
    routes.nuvio_controller = original_nuvio
    routes.mpc_hc_controller = original_mpc_hc
    routes.mpc_be_controller = original_mpc_be
    routes.jellyfin_media_player = original_jellyfin_media_player
    routes.emby_theater = original_emby_theater
    routes.plex_desktop = original_plex_desktop
    routes.vlc_desktop = original_vlc_desktop
    routes.receiver_coordinator = original_receiver

print()
print("✓ Tray player routes test passed")
