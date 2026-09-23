import json
import os
import threading
from pathlib import Path

from app.product_identity import user_data_root as resolve_user_data_root


class LocalConfigurationError(RuntimeError):
    pass


class LocalConfiguration:

    KINDS = {
        "services": {
            "legacy": Path("config") / "services.json",
            "local": Path("data") / "profile" / "services.json",
            "default": {"services": []},
        },
        "providers": {
            "legacy": Path("config") / "providers.json",
            "local": Path("data") / "profile" / "providers.json",
            "default": {
                "providers": [],
                "failover": {
                    "enabled": False,
                    "preferred": "",
                    "backup": "",
                },
            },
        },
        "media": {
            "legacy": Path("data") / "media_profile.json",
            "local": Path("data") / "profile" / "media.json",
            "default": {
                "display": {
                    "name": "Primary display",
                    "desktop_refresh_rate": 60,
                    "hdr": False,
                    "resolution": "1920x1080",
                    "television_adapter": "none",
                    "television_host": "",
                    "monitor_id": "",
                },
                "display_profiles": [],
                "active_display_profile_id": "",
                "audio": {
                    "receiver": "Not configured",
                    "preferred_format": "Automatic",
                    "receiver_adapter": "none",
                    "receiver_host": "",
                    "spatial_control": "guided",
                    "receiver_control": "observe",
                    "receiver_power_control": False,
                    "receiver_input_control": False,
                    "receiver_input": "",
                    "receiver_unmute_control": False,
                },
                "playback": {
                    "player": "Stremio",
                    "network_access_enabled": False,
                    "restore_desktop_after_playback": True,
                    "nuvio_audio_keepalive_enabled": False,
                    "state_healing_enabled": False,
                    "episode_stop_grace_seconds": 30,
                    "movie_stop_grace_seconds": 5,
                    "unknown_stop_grace_seconds": 8,
                    "jellyfin_host": "",
                    "jellyfin_device_name": "",
                    "emby_host": "",
                    "emby_device_name": "",
                    "plex_host": "",
                    "plex_device_name": "",
                    "kodi_host": "",
                    "kodi_username": "",
                    "mpv_ipc": "",
                    "vlc_host": "",
                    "mpc_hc_port": 13579,
                    "mpc_hc_display_refresh_managed": False,
                    "mpc_hc_audio_passthrough": False,
                    "potplayer_display_refresh_managed": False,
                    "potplayer_audio_passthrough": False,
                },
            },
        },
        "docker": {
            "legacy": Path("config") / "docker.json",
            "local": Path("data") / "profile" / "docker.json",
            # This is where StreamGaffer's own optional Docker services were
            # first installed on this machine - kept as the default so
            # existing installs keep working unchanged, but now
            # overridable per-machine instead of hardcoded in code.
            "default": {"stack_root": r"C:\usenet-stack"},
        },
        "cinema_scenes": {
            "legacy": Path("config") / "cinema_scenes.json",
            "local": Path("data") / "profile" / "cinema_scenes.json",
            "default": {
                "version": 1,
                "enabled": False,
                "active_scene": None,
                "scenes": [],
            },
        },
    }

    def __init__(self, project_root=None, user_data_root=None):

        self.project_root = Path(
            project_root
            or Path(__file__).resolve().parents[1]
        )
        self.user_data_root = Path(
            user_data_root
            if user_data_root is not None
            else resolve_user_data_root(self.project_root)
        )
        self._lock = threading.RLock()

    def _definition(self, kind):

        if kind not in self.KINDS:
            raise LocalConfigurationError(
                "That StreamGaffer configuration is not supported."
            )

        return self.KINDS[kind]

    def legacy_path(self, kind):

        return self.project_root / self._definition(kind)[
            "legacy"
        ]

    def local_path(self, kind):

        return self.user_data_root / self._definition(kind)[
            "local"
        ]

    @staticmethod
    def _serialise(document):

        return (
            json.dumps(
                document,
                indent=4,
                ensure_ascii=False,
            )
            + "\n"
        )

    @staticmethod
    def _write_atomic(path, document):

        path = Path(path)
        path.parent.mkdir(parents=True, exist_ok=True)
        temporary = path.with_suffix(
            path.suffix + ".tmp"
        )
        temporary.write_text(
            LocalConfiguration._serialise(document),
            encoding="utf-8",
        )
        os.replace(temporary, path)

    def ensure(self, kind):

        destination = self.local_path(kind)

        with self._lock:
            if destination.is_file():
                return destination

            source = self.legacy_path(kind)

            try:
                if source.is_file():
                    document = json.loads(
                        source.read_text(encoding="utf-8")
                    )
                else:
                    document = json.loads(
                        json.dumps(
                            self._definition(kind)["default"]
                        )
                    )

                self._write_atomic(destination, document)
            except (OSError, ValueError, TypeError) as error:
                raise LocalConfigurationError(
                    f"StreamGaffer could not prepare its local {kind} configuration."
                ) from error

        return destination

    def read(self, kind):

        path = self.ensure(kind)

        try:
            document = json.loads(
                path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError, TypeError) as error:
            raise LocalConfigurationError(
                f"StreamGaffer could not read its local {kind} configuration."
            ) from error

        if not isinstance(document, dict):
            raise LocalConfigurationError(
                f"StreamGaffer's local {kind} configuration is invalid."
            )

        return document

    def write(self, kind, document):

        if not isinstance(document, dict):
            raise LocalConfigurationError(
                f"StreamGaffer's local {kind} configuration is invalid."
            )

        with self._lock:
            try:
                self._write_atomic(
                    self.local_path(kind),
                    document,
                )
            except OSError as error:
                raise LocalConfigurationError(
                    f"StreamGaffer could not save its local {kind} configuration."
                ) from error

    def migrate_all(self):

        return {
            kind: self.ensure(kind)
            for kind in self.KINDS
        }

    def prepare_public_defaults(self):

        self.migrate_all()
        originals = {
            kind: (
                self.legacy_path(kind).read_bytes()
                if self.legacy_path(kind).is_file()
                else None
            )
            for kind in self.KINDS
        }

        try:
            for kind, definition in self.KINDS.items():
                self._write_atomic(
                    self.legacy_path(kind),
                    definition["default"],
                )
        except OSError as error:
            for kind, original in originals.items():
                path = self.legacy_path(kind)

                if original is None:
                    path.unlink(missing_ok=True)
                else:
                    temporary = path.with_suffix(
                        path.suffix + ".rollback"
                    )
                    temporary.write_bytes(original)
                    os.replace(temporary, path)

            raise LocalConfigurationError(
                "StreamGaffer could not prepare its public defaults."
            ) from error


local_configuration = LocalConfiguration()


def services_config_path():

    return local_configuration.ensure("services")


def providers_config_path():

    return local_configuration.ensure("providers")


def media_config_path():

    return local_configuration.ensure("media")


def docker_stack_root():

    return Path(
        local_configuration.read("docker").get("stack_root")
        or LocalConfiguration.KINDS["docker"]["default"][
            "stack_root"
        ]
    )
