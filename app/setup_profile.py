import json
import os
import re
import zipfile
from datetime import datetime
from pathlib import Path
from urllib.parse import urlsplit

from app.jellyfin_controller import (
    JellyfinConfigurationError,
    JellyfinController,
)
from app.emby_controller import (
    EmbyConfigurationError,
    EmbyController,
)
from app.plex_controller import (
    PlexConfigurationError,
    PlexController,
)
from app.mpv_controller import (
    MpvConfigurationError,
    MpvController,
)
from app.kodi_controller import (
    KodiConfigurationError,
    KodiController,
)
from app.vlc_controller import (
    VlcConfigurationError,
    VlcController,
)
from app.mpc_hc_controller import (
    MpcHcConfigurationError,
    MpcHcController,
)
from app.mpc_be_controller import (
    MpcBeConfigurationError,
    MpcBeController,
)
from app.local_configuration import (
    LocalConfiguration,
    LocalConfigurationError,
)
from app.audio.spatial_control import SoundVolumeTools
from app.receivers.base import ReceiverConfigurationError
from app.playback.grace import STOP_GRACE_FIELDS
from app.stremio_external_player import (
    STREMIO_EXTERNAL_PLAYER_CHOICES,
    STREMIO_EXTERNAL_PLAYER_DEFAULT,
)
from app.receivers.manager import ReceiverManager
from app.televisions.base import TelevisionConfigurationError
from app.televisions.manager import TelevisionManager


class SetupProfileError(RuntimeError):

    def __init__(self, message, section=None):

        super().__init__(message)

        # The exact <summary> text of the Setup page section this
        # validation failure belongs to, if known - lets the page
        # open and highlight the right section instead of just
        # showing an error with no indication of where to look.
        self.section = section


class SetupProfileManager:

    VERSION = 1
    MAX_IMPORT_BYTES = 256 * 1024
    SUPPORTED_PROVIDERS = (
        "AIOStreams",
        "UsenetStreamer",
        "Nuvio",
        "Jellyfin",
        "Emby",
        "Plex",
        "Kodi",
        "mpv",
        "VLC",
        "MPC-HC",
        "MPC-BE",
        "PotPlayer",
    )
    CONTAINER_PATTERN = re.compile(
        r"^[A-Za-z0-9][A-Za-z0-9_.-]*$"
    )
    RESOLUTION_PATTERN = re.compile(
        r"^(\d{3,5})x(\d{3,5})$"
    )
    # Windows device interface names look like
    # "\\?\DISPLAY#DON0070#5&14dde438&1&UID280#{e6f07...}".
    MONITOR_ID_PATTERN = re.compile(
        r"^[A-Za-z0-9\\#&_.:{}?-]{0,256}$"
    )
    DISPLAY_PROFILE_ID_PATTERN = re.compile(
        r"^[A-Za-z0-9][A-Za-z0-9_-]{0,63}$"
    )
    MAX_DISPLAY_PROFILES = 16

    def __init__(
        self,
        configuration=None,
        backup_root=None,
        spatial_audio_tools=None,
    ):

        self.configuration = (
            configuration or LocalConfiguration()
        )
        self.spatial_audio_tools = (
            spatial_audio_tools or SoundVolumeTools()
        )
        self.backup_root = Path(
            backup_root
            or self.configuration.user_data_root
            / "data"
            / "profile_backups"
        )
        self.state_path = (
            self.configuration.user_data_root
            / "data"
            / "profile"
            / "setup.json"
        )

    @staticmethod
    def _text(value, label, maximum=80, section=None):

        result = str(value or "").strip()

        if not result:
            raise SetupProfileError(
                f"{label} is required.",
                section=section,
            )

        if len(result) > maximum or any(
            ord(character) < 32
            for character in result
        ):
            raise SetupProfileError(
                f"{label} is invalid.",
                section=section,
            )

        return result

    @staticmethod
    def _number(value, label, minimum, maximum, section=None):

        try:
            result = float(value)
        except (TypeError, ValueError):
            raise SetupProfileError(
                f"{label} is invalid.",
                section=section,
            )

        if not minimum <= result <= maximum:
            raise SetupProfileError(
                f"{label} is outside the supported range.",
                section=section,
            )

        return int(result) if result.is_integer() else result

    @classmethod
    def _display(cls, display):

        if not isinstance(display, dict):
            raise SetupProfileError(
                "The display profile is invalid.",
                section="Display",
            )

        resolution = cls._text(
            display.get("resolution"),
            "Display resolution",
            maximum=20,
            section="Display",
        )
        match = cls.RESOLUTION_PATTERN.fullmatch(
            resolution
        )

        if not match or any(
            not 320 <= int(dimension) <= 16384
            for dimension in match.groups()
        ):
            raise SetupProfileError(
                "Display resolution must look like 3840x2160.",
                section="Display",
            )

        hdr = display.get("hdr")

        if not isinstance(hdr, bool):
            raise SetupProfileError(
                "The display profile contains an invalid HDR switch.",
                section="Display",
            )

        try:
            television_adapter, television_host = (
                TelevisionManager.validate_configuration(
                    display.get("television_adapter"),
                    display.get("television_host"),
                )
            )
        except TelevisionConfigurationError as error:
            raise SetupProfileError(
                str(error),
                section="Read-only television monitoring",
            )

        monitor_id = str(
            display.get("monitor_id") or ""
        ).strip()

        if not cls.MONITOR_ID_PATTERN.fullmatch(monitor_id):
            raise SetupProfileError(
                "The selected display could not be recognised.",
                section="Display",
            )

        return {
            "name": cls._text(
                display.get("name"),
                "Display name",
                section="Display",
            ),
            "desktop_refresh_rate": cls._number(
                display.get("desktop_refresh_rate"),
                "Desktop refresh rate",
                20,
                360,
                section="Display",
            ),
            "hdr": hdr,
            "resolution": resolution,
            "television_adapter": television_adapter,
            "television_host": television_host,
            "monitor_id": monitor_id,
        }

    @classmethod
    def _display_profiles(cls, profiles):

        if profiles is None:
            profiles = []

        if not isinstance(profiles, list):
            raise SetupProfileError(
                "The saved display profiles are invalid.",
                section="Display",
            )

        if len(profiles) > cls.MAX_DISPLAY_PROFILES:
            raise SetupProfileError(
                "StreamGaffer supports up to 16 saved display profiles.",
                section="Display",
            )

        validated = []
        identifiers = set()
        names = set()

        for profile in profiles:
            if not isinstance(profile, dict):
                raise SetupProfileError(
                    "A saved display profile is invalid.",
                    section="Display",
                )

            identifier = str(
                profile.get("id") or ""
            ).strip()

            if not cls.DISPLAY_PROFILE_ID_PATTERN.fullmatch(
                identifier
            ):
                raise SetupProfileError(
                    "A saved display profile identifier is invalid.",
                    section="Display",
                )

            display = cls._display(profile)
            identifier_key = identifier.casefold()
            name_key = display["name"].casefold()

            if identifier_key in identifiers:
                raise SetupProfileError(
                    "The profile contains a duplicate display profile.",
                    section="Display",
                )

            if name_key in names:
                raise SetupProfileError(
                    "Saved display profile names must be unique.",
                    section="Display",
                )

            identifiers.add(identifier_key)
            names.add(name_key)
            validated.append(
                {
                    "id": identifier,
                    **display,
                }
            )

        return validated

    @classmethod
    def _media(cls, document, resolve_host_names=False):

        if not isinstance(document, dict):
            raise SetupProfileError(
                "The media profile is invalid."
            )

        display = document.get("display")
        audio = document.get("audio")
        playback = document.get("playback")

        if not all(
            isinstance(section, dict)
            for section in (display, audio, playback)
        ):
            raise SetupProfileError(
                "The media profile is incomplete."
            )

        restore = playback.get(
            "restore_desktop_after_playback"
        )
        state_healing = playback.get(
            "state_healing_enabled",
            False,
        )
        nuvio_audio_keepalive = playback.get(
            "nuvio_audio_keepalive_enabled",
            False,
        )
        network_access_enabled = playback.get(
            "network_access_enabled",
            False,
        )
        mobile_api_enabled = playback.get(
            "mobile_api_enabled",
            False,
        )
        # Whether a paired phone may also press keys and move the
        # mouse on this PC (the D-pad and touchpad). Its own switch,
        # off unless turned on: pairing a phone to read status and
        # pause a film is not the same as letting it click around
        # the PC. Simply off, never an error, when the mobile app
        # itself is off.
        mobile_remote_control_enabled = playback.get(
            "mobile_remote_control_enabled",
            False,
        )
        if not all(
            isinstance(value, bool)
            for value in (
                restore,
                state_healing,
                nuvio_audio_keepalive,
                network_access_enabled,
                mobile_api_enabled,
                mobile_remote_control_enabled,
            )
        ):
            raise SetupProfileError(
                "The media profile contains invalid switches."
            )

        if mobile_api_enabled and not network_access_enabled:
            raise SetupProfileError(
                "Turn on network access before allowing the mobile app to connect."
            )
        grace_settings = {}
        for field, (label, _default, maximum) in STOP_GRACE_FIELDS.items():
            if field not in playback:
                continue

            value = playback[field]
            if isinstance(value, bool):
                raise SetupProfileError(
                    f"{label} must be a whole number of seconds.",
                    section="Playback timing and recovery",
                )
            try:
                parsed = int(value)
            except (TypeError, ValueError, OverflowError):
                raise SetupProfileError(
                    f"{label} must be a whole number of seconds.",
                    section="Playback timing and recovery",
                )
            if str(value).strip() != str(parsed):
                raise SetupProfileError(
                    f"{label} must be a whole number of seconds.",
                    section="Playback timing and recovery",
                )
            if not 1 <= parsed <= maximum:
                raise SetupProfileError(
                    f"{label} must be between 1 and {maximum} seconds.",
                    section="Playback timing and recovery",
                )
            grace_settings[field] = parsed


        try:
            jellyfin_host = JellyfinController.validate_host(
                playback.get("jellyfin_host"),
                resolve=resolve_host_names,
            )
            jellyfin_device_name = (
                JellyfinController.validate_device_name(
                    playback.get("jellyfin_device_name")
                )
            )
        except JellyfinConfigurationError as error:
            raise SetupProfileError(
                str(error),
                section="Player connection settings",
            )

        jellyfin_audio_passthrough = playback.get(
            "jellyfin_audio_passthrough",
            False,
        )

        if not isinstance(jellyfin_audio_passthrough, bool):
            raise SetupProfileError(
                "The Jellyfin audio ownership switch is invalid.",
                section="Player connection settings",
            )

        try:
            emby_host = EmbyController.validate_host(
                playback.get("emby_host"),
                resolve=resolve_host_names,
            )
            emby_device_name = (
                EmbyController.validate_device_name(
                    playback.get("emby_device_name")
                )
            )
        except EmbyConfigurationError as error:
            raise SetupProfileError(
                str(error),
                section="Player connection settings",
            )

        emby_display_control = playback.get(
            "emby_display_control",
            "streamgaffer",
        )
        if (
            not isinstance(emby_display_control, str)
            or emby_display_control not in {"streamgaffer", "emby"}
        ):
            raise SetupProfileError(
                "Choose who switches the display for Emby.",
                section="Player connection settings",
            )

        try:
            plex_host = PlexController.validate_host(
                playback.get("plex_host"),
                resolve=resolve_host_names,
            )
            plex_device_name = (
                PlexController.validate_device_name(
                    playback.get("plex_device_name")
                )
            )
        except PlexConfigurationError as error:
            raise SetupProfileError(
                str(error),
                section="Player connection settings",
            )

        try:
            kodi_host = KodiController.validate_host(
                playback.get("kodi_host"),
                resolve=resolve_host_names,
            )
            kodi_username = (
                KodiController.validate_username(
                    playback.get("kodi_username")
                )
            )
        except KodiConfigurationError as error:
            raise SetupProfileError(
                str(error),
                section="Player connection settings",
            )

        try:
            mpv_ipc = MpvController.validate_pipe(
                playback.get("mpv_ipc")
            )
        except MpvConfigurationError as error:
            raise SetupProfileError(
                str(error),
                section="Player connection settings",
            )

        # Found live 2026-10-01: this field existed in routes.py/
        # setup.html (#259) but was never added here, so every save
        # silently dropped it - the canonical playback dict below is
        # the real source of truth for what a save actually keeps, not
        # whatever routes.py happened to pass in. No dedicated
        # validator needed (a plain fixed choice, not a port/pipe
        # name) - an unrecognised value just falls back to the default
        # rather than failing the whole save.
        stremio_external_player = str(
            playback.get("stremio_external_player") or ""
        ).strip()

        if stremio_external_player not in STREMIO_EXTERNAL_PLAYER_CHOICES:
            stremio_external_player = STREMIO_EXTERNAL_PLAYER_DEFAULT

        try:
            vlc_host = VlcController.validate_host(
                playback.get("vlc_host"),
                resolve=resolve_host_names,
            )
        except VlcConfigurationError as error:
            raise SetupProfileError(
                str(error),
                section="Player connection settings",
            )

        try:
            mpc_hc_port = MpcHcController.validate_port(
                playback.get("mpc_hc_port")
            )
        except MpcHcConfigurationError as error:
            raise SetupProfileError(
                str(error),
                section="Player connection settings",
            )

        mpc_hc_display_refresh_managed = playback.get(
            "mpc_hc_display_refresh_managed",
            False,
        )
        mpc_hc_audio_passthrough = playback.get(
            "mpc_hc_audio_passthrough",
            False,
        )

        if not all(
            isinstance(value, bool)
            for value in (
                mpc_hc_display_refresh_managed,
                mpc_hc_audio_passthrough,
            )
        ):
            raise SetupProfileError(
                "The MPC-HC ownership switches are invalid.",
                section="Player connection settings",
            )

        try:
            mpc_be_port = MpcBeController.validate_port(
                playback.get("mpc_be_port")
            )
        except MpcBeConfigurationError as error:
            raise SetupProfileError(
                str(error),
                section="Player connection settings",
            )

        mpc_be_display_refresh_managed = playback.get(
            "mpc_be_display_refresh_managed",
            False,
        )
        mpc_be_audio_passthrough = playback.get(
            "mpc_be_audio_passthrough",
            False,
        )

        if not all(
            isinstance(value, bool)
            for value in (
                mpc_be_display_refresh_managed,
                mpc_be_audio_passthrough,
            )
        ):
            raise SetupProfileError(
                "The MPC-BE ownership switches are invalid.",
                section="Player connection settings",
            )

        potplayer_display_refresh_managed = playback.get(
            "potplayer_display_refresh_managed", False
        )
        potplayer_audio_passthrough = playback.get(
            "potplayer_audio_passthrough", False
        )
        if not all(
            isinstance(value, bool)
            for value in (
                potplayer_display_refresh_managed,
                potplayer_audio_passthrough,
            )
        ):
            raise SetupProfileError(
                "The PotPlayer ownership switches are invalid.",
                section="Player connection settings",
            )

        try:

            receiver_adapter, receiver_host = (
                ReceiverManager.validate_configuration(
                    audio.get("receiver_adapter"),
                    audio.get("receiver_host"),
                )
            )

        except ReceiverConfigurationError as error:

            raise SetupProfileError(
                str(error),
                section="Network receiver monitoring and coordination",
            )

        active_display = cls._display(display)
        display_profiles = cls._display_profiles(
            document.get("display_profiles")
        )
        active_display_profile_id = str(
            document.get("active_display_profile_id") or ""
        ).strip()

        if active_display_profile_id and not (
            cls.DISPLAY_PROFILE_ID_PATTERN.fullmatch(
                active_display_profile_id
            )
        ):
            raise SetupProfileError(
                "The active display profile identifier is invalid.",
                section="Display",
            )

        active_profile = next(
            (
                profile
                for profile in display_profiles
                if profile["id"] == active_display_profile_id
            ),
            None,
        )

        if active_display_profile_id and active_profile is None:
            raise SetupProfileError(
                "The active display profile could not be found.",
                section="Display",
            )

        if active_profile is not None:
            saved_display = {
                key: value
                for key, value in active_profile.items()
                if key != "id"
            }

            if saved_display != active_display:
                raise SetupProfileError(
                    "The active display settings do not match the saved profile.",
                    section="Display",
                )

        spatial_control = str(
            audio.get("spatial_control") or "guided"
        ).strip()

        if spatial_control not in {
            "guided",
            "automatic",
        }:

            raise SetupProfileError(
                "The spatial-audio control mode is invalid.",
                section="Windows spatial-audio switching",
            )

        receiver_control = str(
            audio.get("receiver_control") or "observe"
        ).strip()

        if receiver_control not in {
            "observe",
            "automatic",
        }:

            raise SetupProfileError(
                "The AVR coordination mode is invalid.",
                section="Network receiver monitoring and coordination",
            )

        receiver_power_control = audio.get(
            "receiver_power_control",
            False,
        )
        receiver_input_control = audio.get(
            "receiver_input_control",
            False,
        )
        receiver_unmute_control = audio.get(
            "receiver_unmute_control",
            False,
        )

        if not all(
            isinstance(value, bool)
            for value in (
                receiver_power_control,
                receiver_input_control,
                receiver_unmute_control,
            )
        ):

            raise SetupProfileError(
                "The AVR coordination switches are invalid.",
                section="Network receiver monitoring and coordination",
            )

        receiver_input = str(
            audio.get("receiver_input") or ""
        ).strip()

        if receiver_adapter == "none":

            if receiver_control == "automatic":

                raise SetupProfileError(
                    "Configure a receiver before enabling automatic AVR coordination.",
                    section="Network receiver monitoring and coordination",
                )

            receiver_power_control = False
            receiver_input_control = False
            receiver_input = ""
            receiver_unmute_control = False

        else:

            if receiver_input:

                try:

                    receiver_input = (
                        ReceiverManager.validate_input(
                            receiver_adapter,
                            receiver_input,
                        )
                    )

                except ReceiverConfigurationError as error:

                    raise SetupProfileError(
                        str(error),
                        section="Network receiver monitoring and coordination",
                    )

            # Never persist an automatic action the selected
            # receiver's own adapter doesn't actually support -
            # harmless at runtime either way (the coordinator already
            # checks capabilities before acting), but a saved switch
            # that can never do anything is confusing and misleading.
            adapter_capabilities = (
                ReceiverManager.capabilities(
                    receiver_adapter
                )
            )

            if adapter_capabilities is not None:

                if not adapter_capabilities.power:
                    receiver_power_control = False

                if not adapter_capabilities.selected_input:
                    receiver_input_control = False
                    receiver_input = ""

                if not adapter_capabilities.mute:
                    receiver_unmute_control = False

        if receiver_input_control and not receiver_input:

            raise SetupProfileError(
                "Enter the receiver input StreamGaffer should select.",
                section="Network receiver monitoring and coordination",
            )

        if receiver_control == "automatic":

            if not any(
                (
                    receiver_power_control,
                    receiver_input_control,
                    receiver_unmute_control,
                )
            ):

                raise SetupProfileError(
                    "Select at least one automatic AVR action in the "
                    "highlighted section below.",
                    section="Network receiver monitoring and coordination",
                )

        return {
            "display": active_display,
            "display_profiles": display_profiles,
            "active_display_profile_id": active_display_profile_id,
            "audio": {
                "receiver": cls._text(
                    audio.get("receiver"),
                    "Audio receiver",
                    section="Playback application and receiver",
                ),
                # Version 1 exported profiles may contain the old
                # descriptive codec preference.  Normalise it because
                # playback audio must always follow the source content.
                "preferred_format": "Automatic",
                "receiver_adapter": receiver_adapter,
                "receiver_host": receiver_host,
                "spatial_control": spatial_control,
                "receiver_control": receiver_control,
                "receiver_power_control": receiver_power_control,
                "receiver_input_control": receiver_input_control,
                "receiver_input": receiver_input,
                "receiver_unmute_control": receiver_unmute_control,
            },
            "playback": {
                "player": cls._text(
                    playback.get("player"),
                    "Playback application",
                    section="Playback application and receiver",
                ),
                "restore_desktop_after_playback": restore,
                "nuvio_audio_keepalive_enabled": nuvio_audio_keepalive,
                "state_healing_enabled": state_healing,
                "network_access_enabled": network_access_enabled,
                "mobile_api_enabled": mobile_api_enabled,
                "mobile_remote_control_enabled": (
                    mobile_remote_control_enabled
                ),
                **grace_settings,
                "jellyfin_host": jellyfin_host,
                "jellyfin_device_name": jellyfin_device_name,
                "jellyfin_audio_passthrough": (
                    jellyfin_audio_passthrough
                ),
                "emby_host": emby_host,
                "emby_device_name": emby_device_name,
                "emby_display_control": emby_display_control,
                "plex_host": plex_host,
                "plex_device_name": plex_device_name,
                "kodi_host": kodi_host,
                "kodi_username": kodi_username,
                "mpv_ipc": mpv_ipc,
                "stremio_external_player": stremio_external_player,
                "vlc_host": vlc_host,
                "mpc_hc_port": mpc_hc_port,
                "mpc_hc_display_refresh_managed": (
                    mpc_hc_display_refresh_managed
                ),
                "mpc_hc_audio_passthrough": (
                    mpc_hc_audio_passthrough
                ),
                "mpc_be_port": mpc_be_port,
                "mpc_be_display_refresh_managed": (
                    mpc_be_display_refresh_managed
                ),
                "mpc_be_audio_passthrough": (
                    mpc_be_audio_passthrough
                ),
                "potplayer_display_refresh_managed": (
                    potplayer_display_refresh_managed
                ),
                "potplayer_audio_passthrough": potplayer_audio_passthrough,
            },
        }

    @classmethod
    def _service_url(cls, value, label, port):

        url = cls._text(
            value,
            label,
            maximum=500,
        )
        parsed = urlsplit(url)

        try:
            parsed_port = parsed.port
        except ValueError:
            parsed_port = None

        if (
            parsed.scheme not in {"http", "https"}
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed_port not in {None, port}
        ):
            raise SetupProfileError(
                f"{label} is invalid or does not match its port."
            )

        return url

    @classmethod
    def _services(cls, services):

        if not isinstance(services, list):
            raise SetupProfileError(
                "The service profile is invalid."
            )

        validated = []
        names = set()
        endpoints = set()

        for service in services:
            if not isinstance(service, dict):
                raise SetupProfileError(
                    "The service profile is invalid."
                )

            name = cls._text(
                service.get("name"),
                "Service name",
            )
            container = cls._text(
                service.get("container"),
                "Container name",
            )

            if not cls.CONTAINER_PATTERN.fullmatch(
                container
            ):
                raise SetupProfileError(
                    "A Docker container name is invalid."
                )

            try:
                port = int(service.get("port"))
            except (TypeError, ValueError):
                raise SetupProfileError(
                    "A service port is invalid."
                )

            if not 1 <= port <= 65535:
                raise SetupProfileError(
                    "A service port is invalid."
                )

            url = cls._service_url(
                service.get("url"),
                "Service URL",
                port,
            )

            health_url = service.get("health_url")

            if health_url is not None:
                health_url = cls._service_url(
                    health_url,
                    "Service health-check URL",
                    port,
                )

            name_key = name.casefold()
            endpoint_key = (container.casefold(), port)

            if name_key in names or endpoint_key in endpoints:
                raise SetupProfileError(
                    "The profile contains a duplicate service."
                )

            names.add(name_key)
            endpoints.add(endpoint_key)
            entry = {
                "name": name,
                "container": container,
                "port": port,
                "url": url,
            }

            if health_url is not None:
                entry["health_url"] = health_url

            validated.append(entry)

        return validated

    @classmethod
    def _providers(cls, providers):

        if not isinstance(providers, list):
            raise SetupProfileError(
                "The playback-provider profile is invalid.",
                section="Playback monitoring",
            )

        selected = []

        for provider in providers:
            name = str(provider or "").strip()

            if name not in cls.SUPPORTED_PROVIDERS:
                raise SetupProfileError(
                    "The playback connection "
                    f"{name or 'unknown'} is not supported.",
                    section="Playback monitoring",
                )

            if name not in selected:
                selected.append(name)

        return selected

    @classmethod
    def _provider_failover(cls, failover, providers):

        if failover is None:
            failover = {}

        if not isinstance(failover, dict):
            raise SetupProfileError(
                "The monitoring fallback profile is invalid."
            )

        enabled = failover.get("enabled", False)

        if not isinstance(enabled, bool):
            raise SetupProfileError(
                "The monitoring fallback switch is invalid."
            )

        preferred = str(
            failover.get("preferred") or ""
        ).strip()
        backup = str(
            failover.get("backup") or ""
        ).strip()

        for name in (preferred, backup):
            if name and name not in cls.SUPPORTED_PROVIDERS:
                raise SetupProfileError(
                    "The selected fallback connection is not supported."
                )

        if enabled:
            if not preferred or not backup:
                raise SetupProfileError(
                    "Choose both a preferred and backup provider."
                )

            if preferred == backup:
                raise SetupProfileError(
                    "Choose different preferred and backup providers."
                )

            if any(
                name not in providers
                for name in (preferred, backup)
            ):
                raise SetupProfileError(
                    "Enable both selected failover providers."
                )

        return {
            "enabled": enabled,
            "preferred": preferred,
            "backup": backup,
        }

    @classmethod
    def validate(cls, profile, resolve_host_names=False):
        """resolve_host_names=True also looks up each player host
        name and refuses one that points outside the local network.
        Only save() asks for it: validate() also runs on every read
        (snapshot()), which must not depend on DNS, and each player
        re-checks its host right before sending a stored key."""

        if not isinstance(profile, dict):
            raise SetupProfileError(
                "The StreamGaffer profile is invalid."
            )

        version = profile.get("version")

        if version != cls.VERSION:
            raise SetupProfileError(
                "This StreamGaffer profile version is not supported."
            )

        providers = cls._providers(
            profile.get("providers")
        )

        return {
            "version": cls.VERSION,
            "media": cls._media(
                profile.get("media"),
                resolve_host_names=resolve_host_names,
            ),
            "services": cls._services(
                profile.get("services")
            ),
            "providers": providers,
            "provider_failover": cls._provider_failover(
                profile.get("provider_failover"),
                providers,
            ),
        }

    def snapshot(self):

        try:
            media = self.configuration.read("media")
            services = self.configuration.read(
                "services"
            ).get("services")
            provider_document = self.configuration.read(
                "providers"
            )
            providers = provider_document.get("providers")
            provider_failover = provider_document.get(
                "failover"
            )
        except LocalConfigurationError as error:
            raise SetupProfileError(str(error)) from error

        return self.validate(
            {
                "version": self.VERSION,
                "media": media,
                "services": services,
                "providers": providers,
                "provider_failover": provider_failover,
            }
        )

    def completed(self):

        try:
            state = json.loads(
                self.state_path.read_text(
                    encoding="utf-8"
                )
            )
            return bool(state.get("completed"))
        except (OSError, ValueError, TypeError):
            return False

    def mark_incomplete(self):

        self.state_path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        self.configuration._write_atomic(
            self.state_path,
            {
                "version": self.VERSION,
                "completed": False,
            },
        )

    def _backup(self):

        self.backup_root.mkdir(
            parents=True,
            exist_ok=True,
        )
        path = self.backup_root / (
            "profile-"
            + datetime.now().strftime(
                "%Y%m%d-%H%M%S-%f"
            )
            + ".zip"
        )

        with zipfile.ZipFile(
            path,
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
        ) as archive:
            for kind in self.configuration.KINDS:
                source = self.configuration.ensure(kind)
                archive.write(
                    source,
                    arcname=f"profile/{source.name}",
                )

            if self.state_path.is_file():
                archive.write(
                    self.state_path,
                    arcname="profile/setup.json",
                )

        return path

    def save(self, profile, mark_complete=True):

        validated = self.validate(
            profile,
            resolve_host_names=True,
        )

        # Checked here, not inside validate()/_media(): validate() also
        # runs on every read (snapshot()), and an already-saved Automatic
        # profile must still display and load normally even if its tools
        # are later removed. Only a new save is refused.
        if (
            validated["media"]["audio"]["spatial_control"]
            == "automatic"
            and not self.spatial_audio_tools.available()
        ):

            raise SetupProfileError(
                "Automatic spatial-audio switching needs SoundVolumeView "
                "and SoundVolumeCommandLine installed first. Install them, "
                "or choose Guided instead.",
                section="Windows spatial-audio switching",
            )

        backup = self._backup()
        originals = {}

        paths = {
            kind: self.configuration.local_path(kind)
            for kind in self.configuration.KINDS
        }

        for kind, path in paths.items():
            originals[kind] = (
                path.read_bytes()
                if path.is_file()
                else None
            )

        originals["state"] = (
            self.state_path.read_bytes()
            if self.state_path.is_file()
            else None
        )

        try:
            self.configuration.write(
                "media",
                validated["media"],
            )
            self.configuration.write(
                "services",
                {"services": validated["services"]},
            )
            self.configuration.write(
                "providers",
                {
                    "providers": validated["providers"],
                    "failover": validated[
                        "provider_failover"
                    ],
                },
            )

            if mark_complete:
                self.configuration._write_atomic(
                    self.state_path,
                    {
                        "version": self.VERSION,
                        "completed": True,
                    },
                )

            if self.snapshot() != validated:
                raise SetupProfileError(
                    "The saved profile could not be verified."
                )
        except Exception as error:
            for kind, path in paths.items():
                original = originals[kind]

                if original is None:
                    path.unlink(missing_ok=True)
                else:
                    temporary = path.with_suffix(
                        path.suffix + ".rollback"
                    )
                    temporary.write_bytes(original)
                    os.replace(temporary, path)

            original_state = originals["state"]

            if original_state is None:
                self.state_path.unlink(missing_ok=True)
            else:
                temporary = self.state_path.with_suffix(
                    ".rollback"
                )
                temporary.write_bytes(original_state)
                os.replace(temporary, self.state_path)

            if isinstance(error, SetupProfileError):
                raise

            raise SetupProfileError(
                "StreamGaffer could not save the profile; the previous profile was restored."
            ) from error

        return backup

    def import_bytes(self, content):

        if not content or len(content) > self.MAX_IMPORT_BYTES:
            raise SetupProfileError(
                "Choose a valid StreamGaffer profile smaller than 256 KB."
            )

        try:
            profile = json.loads(
                content.decode("utf-8-sig")
            )
        except (UnicodeError, ValueError) as error:
            raise SetupProfileError(
                "The selected file is not a valid StreamGaffer profile."
            ) from error

        return self.save(profile)

    def export_text(self):

        return (
            json.dumps(
                self.snapshot(),
                indent=4,
                ensure_ascii=False,
            )
            + "\n"
        )

    # A shareable receiver profile - built for the Phase 1 community
    # testing round (see docs/standout-roadmap.md section 2b), so people
    # with the same receiver model can compare and reuse known-good
    # settings instead of everyone rediscovering the same quirks. Never
    # the address (that's this PC's own network, not the receiver) or
    # the input name (depends on which physical input a given PC happens
    # to be wired into, not the receiver model itself) - only the
    # settings that genuinely describe how well this receiver model
    # tolerates StreamGaffer's coordination.
    RECEIVER_SHARE_SETTINGS_VERSION = 1
    RECEIVER_SHAREABLE_KEYS = (
        "receiver_control",
        "receiver_power_control",
        "receiver_input_control",
        "receiver_unmute_control",
    )

    def receiver_share_snippet(self):

        profile = self.snapshot()
        audio = profile["media"]["audio"]
        adapter = audio.get("receiver_adapter", "none")

        if adapter == "none":
            raise SetupProfileError(
                "Choose and save a receiver family before sharing its "
                "settings.",
                section="Network receiver monitoring and coordination",
            )

        settings = {
            key: audio.get(key)
            for key in self.RECEIVER_SHAREABLE_KEYS
        }

        return (
            json.dumps(
                {
                    "streamgaffer_device_profile": (
                        self.RECEIVER_SHARE_SETTINGS_VERSION
                    ),
                    "kind": "receiver",
                    "adapter": adapter,
                    "settings": settings,
                },
                indent=4,
                ensure_ascii=False,
            )
            + "\n"
        )

    def apply_receiver_share_snippet(self, text):

        if not text or len(text) > self.MAX_IMPORT_BYTES:
            raise SetupProfileError(
                "Paste a valid shared receiver profile smaller than "
                "256 KB.",
                section="Network receiver monitoring and coordination",
            )

        try:
            snippet = json.loads(text)
        except ValueError as error:
            raise SetupProfileError(
                "That doesn't look like a shared receiver profile.",
                section="Network receiver monitoring and coordination",
            ) from error

        if (
            not isinstance(snippet, dict)
            or snippet.get("streamgaffer_device_profile")
            != self.RECEIVER_SHARE_SETTINGS_VERSION
            or snippet.get("kind") != "receiver"
            or not isinstance(snippet.get("settings"), dict)
        ):
            raise SetupProfileError(
                "That doesn't look like a shared receiver profile.",
                section="Network receiver monitoring and coordination",
            )

        # Casefolded throughout - this snippet is meant to be hand-typed
        # or hand-edited (e.g. copied from a forum post), and a real
        # capitalisation slip (e.g. "Yamaha" instead of "yamaha")
        # otherwise produced the wrong error message entirely: "not
        # supported" instead of "wrong family, choose it first" -
        # confirmed live 2026-09-30.
        adapter = str(snippet.get("adapter") or "").strip().casefold()
        receiver_options = ReceiverManager.options()
        known_adapters = {
            option["id"].casefold() for option in receiver_options
        }

        if adapter not in known_adapters:
            raise SetupProfileError(
                "That shared profile is for a receiver family "
                "StreamGaffer doesn't support.",
                section="Network receiver monitoring and coordination",
            )

        current = self.snapshot()
        current_adapter = str(
            current["media"]["audio"].get(
                "receiver_adapter",
                "none",
            )
        ).casefold()

        if current_adapter != adapter:
            adapter_name = next(
                (
                    option["name"]
                    for option in receiver_options
                    if option["id"].casefold() == adapter
                ),
                adapter,
            )
            raise SetupProfileError(
                f"That shared profile is for a {adapter_name} "
                "receiver. Choose that receiver family in Setup "
                "first, then paste it again.",
                section="Network receiver monitoring and coordination",
            )

        settings = snippet["settings"]
        unexpected_keys = set(settings) - set(
            self.RECEIVER_SHAREABLE_KEYS
        )

        if unexpected_keys:
            raise SetupProfileError(
                "That shared profile contains settings StreamGaffer "
                "doesn't recognise.",
                section="Network receiver monitoring and coordination",
            )

        for key in self.RECEIVER_SHAREABLE_KEYS:
            if key in settings:
                current["media"]["audio"][key] = settings[key]

        return self.save(current, mark_complete=self.completed())

    # Same idea as the receiver snippet above, for the players that have
    # their own "does StreamGaffer need to step in, or does the player
    # already handle this" toggles - genuinely per-player-configuration
    # tuning knowledge (e.g. "with madVR installed, turn MPC-HC's own
    # display-refresh toggle off"), never anything personal. Kodi isn't
    # here - it reads its own live setting rather than storing a
    # separate StreamGaffer-side toggle, so there's nothing to share.
    PLAYER_SHARE_SETTINGS_VERSION = 1
    PLAYER_SHAREABLE_KEYS = {
        "mpc_hc": (
            "mpc_hc_display_refresh_managed",
            "mpc_hc_audio_passthrough",
        ),
        "mpc_be": (
            "mpc_be_display_refresh_managed",
            "mpc_be_audio_passthrough",
        ),
        "potplayer": (
            "potplayer_display_refresh_managed",
            "potplayer_audio_passthrough",
        ),
        "emby": (
            "emby_display_control",
        ),
    }
    PLAYER_DISPLAY_NAMES = {
        "mpc_hc": "MPC-HC",
        "mpc_be": "MPC-BE",
        "potplayer": "PotPlayer",
        "emby": "Emby",
    }

    def player_share_snippet(self, player_key):

        if player_key not in self.PLAYER_SHAREABLE_KEYS:
            raise SetupProfileError(
                "That player doesn't have shareable settings.",
                section="Player connection settings",
            )

        profile = self.snapshot()
        playback = profile["media"]["playback"]
        settings = {
            key: playback.get(key)
            for key in self.PLAYER_SHAREABLE_KEYS[player_key]
        }

        return (
            json.dumps(
                {
                    "streamgaffer_device_profile": (
                        self.PLAYER_SHARE_SETTINGS_VERSION
                    ),
                    "kind": "player",
                    "player": player_key,
                    "settings": settings,
                },
                indent=4,
                ensure_ascii=False,
            )
            + "\n"
        )

    def apply_player_share_snippet(self, text):

        if not text or len(text) > self.MAX_IMPORT_BYTES:
            raise SetupProfileError(
                "Paste a valid shared player profile smaller than "
                "256 KB.",
                section="Player connection settings",
            )

        try:
            snippet = json.loads(text)
        except ValueError as error:
            raise SetupProfileError(
                "That doesn't look like a shared player profile.",
                section="Player connection settings",
            ) from error

        if (
            not isinstance(snippet, dict)
            or snippet.get("streamgaffer_device_profile")
            != self.PLAYER_SHARE_SETTINGS_VERSION
            or snippet.get("kind") != "player"
            or not isinstance(snippet.get("settings"), dict)
        ):
            raise SetupProfileError(
                "That doesn't look like a shared player profile.",
                section="Player connection settings",
            )

        # Casefolded for the same reason as the receiver adapter check
        # above - all real keys are already lowercase, so this is a
        # no-op for a correctly-typed snippet and just forgiving of a
        # hand-edited one.
        player_key = str(snippet.get("player") or "").strip().casefold()

        if player_key not in self.PLAYER_SHAREABLE_KEYS:
            raise SetupProfileError(
                "That shared profile is for a player StreamGaffer "
                "doesn't recognise.",
                section="Player connection settings",
            )

        allowed_keys = set(
            self.PLAYER_SHAREABLE_KEYS[player_key]
        )
        settings = snippet["settings"]
        unexpected_keys = set(settings) - allowed_keys

        if unexpected_keys:
            raise SetupProfileError(
                "That shared profile contains settings StreamGaffer "
                "doesn't recognise.",
                section="Player connection settings",
            )

        current = self.snapshot()

        for key in allowed_keys:
            if key in settings:
                current["media"]["playback"][key] = settings[key]

        return self.save(current, mark_complete=self.completed())
