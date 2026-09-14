from pathlib import Path
from tempfile import TemporaryDirectory

from app.api import routes
from app.api.server import OrionAPIServer
from app.cinema.scenes import CinemaSceneManager
from app.local_configuration import LocalConfiguration


print("=" * 60)
print("CINEMA SCENE ROUTES TEST")
print("=" * 60)
print()


class ScenePlayers:

    def __init__(self):
        self.launched = []

    def snapshot(self):
        return [
            {
                "id": "stremio",
                "name": "Stremio",
                "available": True,
                "can_open": True,
            },
            {
                "id": "nuvio",
                "name": "Nuvio",
                "available": False,
                "can_open": False,
            },
        ]

    def launch(self, identifier):
        self.launched.append(identifier)
        return {
            "ok": True,
            "message": "Stremio opened.",
        }


original_manager = routes.cinema_scene_manager
original_registry = routes.player_capability_registry

try:
    with TemporaryDirectory() as directory:
        routes.cinema_scene_manager = CinemaSceneManager(
            configuration=LocalConfiguration(Path(directory))
        )
        players = ScenePlayers()
        routes.player_capability_registry = players

        client = OrionAPIServer().app.test_client()

        page_response = client.get("/scenes")
        page = page_response.get_data(as_text=True)

        assert page_response.status_code == 200
        assert "Cinema Scenes · StreamGaffer" in page
        assert "Scenes are off unless you choose to enable them" in page
        assert "Add a scene" not in page
        assert "no-store" in page_response.headers["Cache-Control"]

        print("✓ The optional setup page starts in the off state")

        denied = client.post(
            "/scenes/toggle",
            data={"enabled": "on"},
        )
        assert denied.status_code == 403

        enabled = client.post(
            "/scenes/toggle",
            data={
                "token": routes.cinema_scene_token,
                "enabled": ["off", "on"],
            },
            follow_redirects=True,
        )
        assert enabled.status_code == 200
        assert "Cinema Scenes are enabled" in enabled.get_data(as_text=True)
        assert "Add a scene" in enabled.get_data(as_text=True)

        print("✓ Opting in requires Orion's protected form token")

        unsupported = client.post(
            "/scenes/create",
            data={
                "token": routes.cinema_scene_token,
                "name": "Unknown player",
                "room": "Living room",
                "player": "powershell",
                "content": "films",
            },
            follow_redirects=True,
        )
        assert "not supported" in unsupported.get_data(as_text=True)
        assert routes.cinema_scene_manager.snapshot()["scenes"] == []

        created = client.post(
            "/scenes/create",
            data={
                "token": routes.cinema_scene_token,
                "name": "Movie night",
                "room": "Living room",
                "player": "stremio",
                "content": "films",
            },
            follow_redirects=True,
        )
        created_page = created.get_data(as_text=True)

        assert created.status_code == 200
        assert "The cinema scene was saved locally" in created_page
        assert "Living room · Films · Stremio" in created_page
        assert "powershell" not in created_page.casefold()

        scene = routes.cinema_scene_manager.snapshot()["scenes"][0]

        print("✓ A friendly scene can be created without device controls")

        launched = client.post(
            f"/scenes/{scene['id']}/launch",
            data={"token": routes.cinema_scene_token},
        )

        assert launched.status_code == 302
        assert players.launched == ["stremio"]
        assert routes.cinema_scene_manager.snapshot()[
            "active_scene"
        ] == scene["id"]
        assert "update_status=updated" in launched.headers["Location"]

        print("✓ Starting a scene selects it and opens only its chosen player")

        routes.cinema_scene_manager.create(
            "Series night",
            "Living room",
            "nuvio",
            "series",
        )
        unavailable_scene = routes.cinema_scene_manager.snapshot()[
            "scenes"
        ][1]
        unavailable = client.post(
            f"/scenes/{unavailable_scene['id']}/launch",
            data={"token": routes.cinema_scene_token},
        )

        assert unavailable.status_code == 302
        assert "update_status=failed" in unavailable.headers["Location"]
        assert players.launched == ["stremio"]
        assert routes.cinema_scene_manager.snapshot()[
            "active_scene"
        ] == scene["id"]

        print("✓ An unavailable player cannot replace the selected scene")

        removed = client.post(
            f"/scenes/{scene['id']}/delete",
            data={"token": routes.cinema_scene_token},
            follow_redirects=True,
        )
        assert removed.status_code == 200
        assert "The cinema scene was deleted" in removed.get_data(as_text=True)
        assert routes.cinema_scene_manager.delete(
            unavailable_scene["id"]
        ) is True
        assert routes.cinema_scene_manager.snapshot()["scenes"] == []

        print("✓ Scenes can be removed safely")

finally:
    routes.cinema_scene_manager = original_manager
    routes.player_capability_registry = original_registry

print()
print("✓ Cinema scene routes test passed")
