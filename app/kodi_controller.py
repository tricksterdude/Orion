from urllib.parse import urlsplit

import requests

from app.local_configuration import local_configuration
from app.network_address import (
    PUBLIC_HOST,
    host_address_problem,
    is_local_network_url,
)
from app.secure_settings import SecureSettingsError, SecureSettingsStore


class KodiConfigurationError(RuntimeError):
    pass


class KodiController:

    REQUEST_TIMEOUT = 3.0
    DEFAULT_USERNAME = "kodi"
    PASSTHROUGH_INFO_BOOLEAN = "Player.Passthrough"
    REFRESH_RATE_SETTING = "videoplayer.adjustrefreshrate"

    # Unlike Jellyfin/Plex, Kodi is a single-user local player, not a
    # shared server - there is no other client's session to
    # accidentally pick up, so no local-session safety filter is
    # needed here.

    def __init__(
        self,
        configuration=None,
        secure_settings=None,
        session=None,
    ):

        self.configuration = (
            configuration or local_configuration
        )
        self.secure_settings = (
            secure_settings or SecureSettingsStore()
        )
        self.session = session or requests

    @staticmethod
    def validate_username(value):

        name = str(value or "").strip()

        if len(name) > 128 or any(
            ord(character) < 32 for character in name
        ):
            raise KodiConfigurationError(
                "The Kodi username is invalid."
            )

        return name

    @classmethod
    def validate_host(cls, value, resolve=True):

        raw = str(value or "").strip()

        if not raw:
            return ""

        candidate = raw

        if not candidate.lower().startswith(
            ("http://", "https://")
        ):
            candidate = f"http://{candidate}"

        parsed = urlsplit(candidate)

        if (
            parsed.scheme not in ("http", "https")
            or not parsed.hostname
            or parsed.username
            or parsed.password
            or parsed.query
            or parsed.fragment
            or parsed.path not in ("", "/")
        ):
            raise KodiConfigurationError(
                "Enter a valid Kodi address, like "
                "192.168.1.50:8080."
            )

        # A host name is resolved and checked too, not just a
        # literal IP, so a name pointing at an internet server can't
        # be used to send the stored key or password off the local
        # network.
        problem = host_address_problem(
            parsed.hostname,
            resolve=resolve,
        )

        if problem == PUBLIC_HOST:
            raise KodiConfigurationError(
                "The Kodi installation must use a local network "
                "address."
            )

        if problem is not None:
            raise KodiConfigurationError(
                "Enter a valid Kodi address."
            )

        return raw

    def _host(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return ""

        return str(playback.get("kodi_host") or "").strip()

    def _base_url(self):

        host = self._host()

        if not host:
            return ""

        if not host.lower().startswith(
            ("http://", "https://")
        ):
            host = f"http://{host}"

        return host.rstrip("/")

    def _username(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            return self.DEFAULT_USERNAME

        return (
            str(playback.get("kodi_username") or "").strip()
            or self.DEFAULT_USERNAME
        )

    def _password(self):

        try:
            return self.secure_settings.get(
                self.secure_settings.KODI_PASSWORD
            ) or ""
        except SecureSettingsError:
            return ""

    def _auth(self):

        # Kodi's own webserver has no authentication at all unless a
        # password is deliberately set in its Services settings - an
        # empty password here means "don't send credentials", not
        # "send an empty one".
        password = self._password()

        return (
            (self._username(), password)
            if password
            else None
        )

    def is_configured(self):

        return bool(self._base_url())

    def _call(self, method, params=None, timeout=None):

        base_url = self._base_url()

        # Re-checked right before the stored key or password is sent:
        # a saved host name may since have been re-pointed at an
        # internet address.
        if not base_url or not is_local_network_url(base_url):
            return None

        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "id": 1,
        }

        if params is not None:
            payload["params"] = params

        try:
            response = self.session.post(
                f"{base_url}/jsonrpc",
                json=payload,
                auth=self._auth(),
                timeout=(
                    timeout
                    if timeout is not None
                    else self.REQUEST_TIMEOUT
                ),
            )
        except Exception:
            return None

        if response.status_code != 200:
            return None

        try:
            document = response.json()
        except ValueError:
            return None

        if not isinstance(document, dict) or "result" not in document:
            return None

        return document["result"]

    def is_reachable(self, timeout=None):

        return self._call("JSONRPC.Ping", timeout=timeout) == "pong"

    def _video_playerid(self):

        players = self._call("Player.GetActivePlayers")

        if not isinstance(players, list):
            return None

        video_player = next(
            (
                player
                for player in players
                if isinstance(player, dict)
                and player.get("type") == "video"
            ),
            None,
        )

        return (
            video_player.get("playerid")
            if video_player is not None
            else None
        )

    def toggle_pause(self):

        playerid = self._video_playerid()

        if playerid is None:
            return False

        # Kodi's own real JSON-RPC method - "toggle" flips whichever
        # state it's actually in, so this doesn't need to track or
        # report the current pause state itself the way Jellyfin's
        # separate Pause/Unpause commands do.
        result = self._call(
            "Player.PlayPause",
            {"playerid": playerid, "play": "toggle"},
        )

        return result is not None

    def set_audio_track(self, index):

        playerid = self._video_playerid()

        if playerid is None:
            return False

        try:
            index = int(index)
        except (TypeError, ValueError):
            return False

        if index < 1:
            return False

        # Kodi's own JSON-RPC "stream" index is zero-based, unlike the
        # 1-based "Nth track" convention every other player here uses -
        # confirmed live (2026-09-28) that sending position 1 unshifted
        # landed on the real 2nd track.
        result = self._call(
            "Player.SetAudioStream",
            {"playerid": playerid, "stream": index - 1},
        )

        return result is not None

    def set_subtitle_track(self, index):

        playerid = self._video_playerid()

        if playerid is None:
            return False

        try:
            index = int(index)
        except (TypeError, ValueError):
            return False

        # Kodi has no "-1 disables" convention of its own - unlike every
        # other player here, subtitles are a separate on/off switch from
        # which one is selected, so -1 (the convention every other
        # controller in this codebase uses for "off") maps to Kodi's own
        # "off" rather than a stream index.
        if index < 0:
            subtitle = "off"
        else:
            if index < 1:
                return False

            # Same zero-based shift as set_audio_track() above.
            subtitle = index - 1

        result = self._call(
            "Player.SetSubtitle",
            {
                "playerid": playerid,
                "subtitle": subtitle,
                "enable": index >= 0,
            },
        )

        return result is not None

    def tracks(self):

        playerid = self._video_playerid()

        if playerid is None:
            return None

        properties = self._call(
            "Player.GetProperties",
            {
                "playerid": playerid,
                "properties": [
                    "audiostreams",
                    "subtitles",
                    "currentaudiostream",
                    "currentsubtitle",
                    "subtitleenabled",
                ],
            },
        )

        if not isinstance(properties, dict):
            return None

        current_audio_index = (
            properties.get("currentaudiostream") or {}
        ).get("index")

        # Kodi keeps a subtitle selected even while display is off - only
        # count it as genuinely selected when subtitles are actually shown.
        current_subtitle_index = (
            (properties.get("currentsubtitle") or {}).get("index")
            if properties.get("subtitleenabled")
            else None
        )

        def labelled(streams, current_index):

            if not isinstance(streams, list):
                return []

            return [
                {
                    "index": position,
                    "label": str(stream.get("name") or "").strip(),
                    "selected": stream.get("index") == current_index,
                }
                for position, stream in enumerate(streams, start=1)
                if isinstance(stream, dict) and stream.get("name")
            ]

        return {
            "audio": labelled(
                properties.get("audiostreams"), current_audio_index
            ),
            "subtitle": labelled(
                properties.get("subtitles"), current_subtitle_index
            ),
        }

    def now_playing(self):

        playerid = self._video_playerid()

        if playerid is None:
            return None

        item_result = self._call(
            "Player.GetItem",
            {
                "playerid": playerid,
                "properties": [
                    "title",
                    "file",
                    "streamdetails",
                    "runtime",
                ],
            },
        )

        properties = self._call(
            "Player.GetProperties",
            {
                "playerid": playerid,
                "properties": [
                    "currentaudiostream",
                    "currentvideostream",
                ],
            },
        )

        passthrough_result = self._call(
            "XBMC.GetInfoBooleans",
            {
                "booleans": [
                    self.PASSTHROUGH_INFO_BOOLEAN,
                ],
            },
        )

        refresh_result = self._call(
            "Settings.GetSettingValue",
            {
                "setting": self.REFRESH_RATE_SETTING,
            },
        )

        if not isinstance(item_result, dict):
            return None

        item = item_result.get("item")

        if not isinstance(item, dict) or not item.get("file"):
            return None

        passthrough = None

        if isinstance(passthrough_result, dict):
            value = passthrough_result.get(
                self.PASSTHROUGH_INFO_BOOLEAN
            )

            if isinstance(value, bool):
                passthrough = value

        refresh_managed = None

        if isinstance(refresh_result, dict):
            value = refresh_result.get("value")

            if (
                isinstance(value, int)
                and not isinstance(value, bool)
                and value in {0, 1, 2, 3}
            ):
                refresh_managed = value != 0

        return {
            "item": item,
            "properties": (
                properties if isinstance(properties, dict) else {}
            ),
            "audio_passthrough": passthrough,
            "display_refresh_managed": refresh_managed,
        }

    def close(self):
        """Stops the local session's playback, for the mobile app's
        remote-stop button - a real soft stop (Kodi's own documented
        Player.Stop: "Stops playback", confirmed 2026-10-02 against
        Kodi's official JSON-RPC API v13 docs), not a hard kill and not
        closing Kodi itself. Same shape and same reasoning as
        JellyfinController.close()/EmbyController.close() - Kodi is a
        full standalone media-center app a user would want to keep
        using, so there's no separate "close the whole app" action
        here the way Stremio/MPC-HC/MPC-BE have.
        """

        playerid = self._video_playerid()

        if playerid is None:
            return {
                "ok": False,
                "message": "Kodi is not playing anything right now.",
            }

        if self._call("Player.Stop", {"playerid": playerid}) is None:
            return {
                "ok": False,
                "message": "StreamGaffer could not stop Kodi.",
            }

        return {
            "ok": True,
            "message": "Kodi was stopped.",
        }
