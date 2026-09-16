import copy
import re
import secrets
import threading

from app.local_configuration import (
    LocalConfigurationError,
    local_configuration,
)


class CinemaSceneError(RuntimeError):
    pass


class CinemaSceneManager:

    VERSION = 1
    MAX_SCENES = 8
    CONTENT_CHOICES = {
        "any": "Any content",
        "films": "Films",
        "series": "Series",
        "family": "Family viewing",
    }
    PLAYER_PATTERN = re.compile(r"^[a-z][a-z0-9_-]{0,31}$")
    IDENTIFIER_PATTERN = re.compile(r"^[a-f0-9]{16}$")

    def __init__(self, configuration=None):

        self.configuration = configuration or local_configuration
        self._lock = threading.RLock()

    @staticmethod
    def _text(value, label, maximum):

        result = str(value or "").strip()

        if (
            not result
            or len(result) > maximum
            or any(ord(character) < 32 for character in result)
        ):
            raise CinemaSceneError(f"{label} is invalid.")

        return result

    @classmethod
    def _scene(cls, scene):

        if not isinstance(scene, dict):
            raise CinemaSceneError("A cinema scene is invalid.")

        identifier = str(scene.get("id") or "").strip().lower()

        if not cls.IDENTIFIER_PATTERN.fullmatch(identifier):
            raise CinemaSceneError("A cinema scene identifier is invalid.")

        player = str(scene.get("player") or "").strip().lower()
        content = str(scene.get("content") or "").strip().lower()

        if not cls.PLAYER_PATTERN.fullmatch(player):
            raise CinemaSceneError("The scene player is invalid.")

        if content not in cls.CONTENT_CHOICES:
            raise CinemaSceneError("The scene content preference is invalid.")

        return {
            "id": identifier,
            "name": cls._text(scene.get("name"), "Scene name", 40),
            "room": cls._text(scene.get("room"), "Room name", 60),
            "player": player,
            "content": content,
        }

    @classmethod
    def validate(cls, document):

        if not isinstance(document, dict):
            raise CinemaSceneError("The cinema scene settings are invalid.")

        if document.get("version") != cls.VERSION:
            raise CinemaSceneError(
                "This cinema scene settings version is not supported."
            )

        enabled = document.get("enabled")

        if not isinstance(enabled, bool):
            raise CinemaSceneError("The cinema scene opt-in is invalid.")

        scenes_value = document.get("scenes")

        if not isinstance(scenes_value, list):
            raise CinemaSceneError("The cinema scene list is invalid.")

        if len(scenes_value) > cls.MAX_SCENES:
            raise CinemaSceneError(
                f"StreamGaffer supports up to {cls.MAX_SCENES} cinema scenes."
            )

        scenes = [cls._scene(scene) for scene in scenes_value]
        identifiers = [scene["id"] for scene in scenes]
        names = [scene["name"].casefold() for scene in scenes]

        if len(identifiers) != len(set(identifiers)):
            raise CinemaSceneError("A cinema scene is duplicated.")

        if len(names) != len(set(names)):
            raise CinemaSceneError("Cinema scene names must be unique.")

        active_scene = document.get("active_scene")

        if active_scene is not None:
            active_scene = str(active_scene).strip().lower()

            if active_scene not in identifiers:
                active_scene = None

        return {
            "version": cls.VERSION,
            "enabled": enabled,
            "active_scene": active_scene,
            "scenes": scenes,
        }

    def snapshot(self):

        try:
            document = self.configuration.read("cinema_scenes")
        except LocalConfigurationError as error:
            raise CinemaSceneError(str(error)) from error

        return copy.deepcopy(self.validate(document))

    def _save(self, document):

        validated = self.validate(document)

        try:
            self.configuration.write("cinema_scenes", validated)
            saved = self.snapshot()
        except LocalConfigurationError as error:
            raise CinemaSceneError(str(error)) from error

        if saved != validated:
            raise CinemaSceneError(
                "The cinema scene settings could not be verified."
            )

        return saved

    def set_enabled(self, enabled):

        if not isinstance(enabled, bool):
            raise CinemaSceneError("The cinema scene opt-in is invalid.")

        with self._lock:
            document = self.snapshot()
            document["enabled"] = enabled

            if not enabled:
                document["active_scene"] = None

            return self._save(document)

    def create(
        self,
        name,
        room,
        player,
        content,
        supported_players=None,
    ):

        with self._lock:
            document = self.snapshot()

            if not document["enabled"]:
                raise CinemaSceneError(
                    "Enable Cinema Scenes before adding a scene."
                )

            if len(document["scenes"]) >= self.MAX_SCENES:
                raise CinemaSceneError(
                    f"StreamGaffer supports up to {self.MAX_SCENES} cinema scenes."
                )

            scene = self._scene(
                {
                    "id": secrets.token_hex(8),
                    "name": name,
                    "room": room,
                    "player": player,
                    "content": content,
                }
            )

            if (
                supported_players is not None
                and scene["player"] not in set(supported_players)
            ):
                raise CinemaSceneError("The scene player is not supported.")

            document["scenes"].append(scene)
            self._save(document)
            return copy.deepcopy(scene)

    def delete(self, identifier):

        requested = str(identifier or "").strip().lower()

        with self._lock:
            document = self.snapshot()
            remaining = [
                scene
                for scene in document["scenes"]
                if scene["id"] != requested
            ]

            if len(remaining) == len(document["scenes"]):
                return False

            document["scenes"] = remaining

            if document["active_scene"] == requested:
                document["active_scene"] = None

            self._save(document)
            return True

    def get(self, identifier, require_enabled=False):

        requested = str(identifier or "").strip().lower()
        document = self.snapshot()

        if require_enabled and not document["enabled"]:
            raise CinemaSceneError("Cinema Scenes are not enabled.")

        scene = next(
            (
                item
                for item in document["scenes"]
                if item["id"] == requested
            ),
            None,
        )

        if scene is None:
            raise CinemaSceneError("That cinema scene is no longer available.")

        return copy.deepcopy(scene)

    def activate(self, identifier):

        with self._lock:
            document = self.snapshot()
            scene = self.get(identifier, require_enabled=True)
            document["active_scene"] = scene["id"]
            self._save(document)
            return scene

    def clear_active(self):

        with self._lock:
            document = self.snapshot()

            if document["active_scene"] is None:
                return document

            document["active_scene"] = None
            return self._save(document)
