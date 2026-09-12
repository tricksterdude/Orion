import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.cinema.scenes import (
    CinemaSceneError,
    CinemaSceneManager,
)
from app.local_configuration import LocalConfiguration


print("=" * 60)
print("CINEMA SCENES TEST")
print("=" * 60)
print()


with TemporaryDirectory() as directory:

    root = Path(directory)
    manager = CinemaSceneManager(
        configuration=LocalConfiguration(root)
    )

    initial = manager.snapshot()

    assert initial == {
        "version": 1,
        "enabled": False,
        "active_scene": None,
        "scenes": [],
    }

    print("✓ Cinema Scenes are off for new installations")

    try:
        manager.create(
            "Movie night",
            "Living room",
            "stremio",
            "films",
        )
        raise AssertionError("A scene was created before opt-in")
    except CinemaSceneError as error:
        assert "enable" in str(error).casefold()

    enabled = manager.set_enabled(True)
    assert enabled["enabled"] is True

    movie_night = manager.create(
        "Movie night",
        "Living room",
        "stremio",
        "films",
    )
    family_time = manager.create(
        "Family time",
        "Living room",
        "nuvio",
        "family",
    )

    snapshot = manager.snapshot()
    assert len(snapshot["scenes"]) == 2
    assert snapshot["scenes"][0]["name"] == "Movie night"
    assert snapshot["scenes"][1]["content"] == "family"

    saved = json.loads(
        (root / "data" / "profile" / "cinema_scenes.json").read_text(
            encoding="utf-8"
        )
    )
    assert saved == snapshot

    print("✓ Room, player and content choices are saved locally")

    active = manager.activate(movie_night["id"])
    assert active["name"] == "Movie night"
    assert manager.snapshot()["active_scene"] == movie_night["id"]

    manager.clear_active()
    assert manager.snapshot()["active_scene"] is None

    print("✓ A scene can be selected without storing device commands")

    try:
        manager.create(
            "Movie night",
            "Bedroom",
            "nuvio",
            "series",
        )
        raise AssertionError("A duplicate scene name was accepted")
    except CinemaSceneError as error:
        assert "unique" in str(error).casefold()

    try:
        manager.create(
            "Unsafe player",
            "Living room",
            "PowerShell.exe",
            "films",
        )
        raise AssertionError("An unknown player was accepted")
    except CinemaSceneError as error:
        assert "player" in str(error).casefold()

    print("✓ Scene names and choices are strictly validated")

    assert manager.delete(family_time["id"]) is True
    assert manager.delete(family_time["id"]) is False

    disabled = manager.set_enabled(False)
    assert disabled["enabled"] is False
    assert disabled["active_scene"] is None
    assert len(disabled["scenes"]) == 1

    try:
        manager.activate(movie_night["id"])
        raise AssertionError("A disabled scene was activated")
    except CinemaSceneError as error:
        assert "not enabled" in str(error).casefold()

    print("✓ Opting out keeps saved scenes but prevents activation")

print()
print("✓ Cinema scenes test passed")
