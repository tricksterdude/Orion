import html
import re

import requests

from app.local_configuration import local_configuration


class MpcBeConfigurationError(RuntimeError):
    pass


class MpcBeController:

    DEFAULT_PORT = 13579
    REQUEST_TIMEOUT = 3.0

    # MPC-BE's variables.html has no JSON endpoint - it is a fixed HTML
    # template (res/web/variables.html in Aleksoid1978/MPC-BE) with
    # <p id="token">value</p> placeholders the C++ web server fills in
    # (WebClient.cpp's OnVariables). This is the same safe, narrow parsing
    # technique already used for that one known template, not general HTML
    # parsing. See docs/mpc-be.md for the research this is built from.
    FIELD_PATTERN = re.compile(
        r'<p id="(?P<key>[a-z]+)">(?P<value>.*?)</p>',
        re.IGNORECASE | re.DOTALL,
    )

    # DirectShow's OAFilterState - the same integers MPC-HC's status page
    # uses. Only Paused/Running count as an active cinema session.
    PLAYING_STATES = {"1", "2"}

    # Fields OnVariables always writes into the template, confirmed against
    # the real source rather than assumed - their presence is what tells a
    # response apart from an unrelated local web page also returning 200.
    REQUIRED_FIELDS = {"file", "filepath", "state", "hdr", "version"}

    def __init__(
        self,
        configuration=None,
        session=None,
        slave_session=None,
    ):

        self.configuration = configuration or local_configuration
        self.session = session or requests
        # Optional: a connected MpcBeSlaveSession (see
        # app/mpc_be_slave_client.py) supplies the selected audio track
        # variables.html has never had. None here means "no slave session"
        # - now_playing() behaves exactly as it always has.
        self.slave_session = slave_session

    @classmethod
    def validate_port(cls, value):

        if value in (None, ""):
            return cls.DEFAULT_PORT

        if isinstance(value, bool):
            raise MpcBeConfigurationError(
                "The MPC-BE web-interface port must be a whole number."
            )

        try:
            port = int(value)
        except (TypeError, ValueError, OverflowError):
            raise MpcBeConfigurationError(
                "The MPC-BE web-interface port must be a whole number."
            )

        if str(value).strip() != str(port) or not 1 <= port <= 65535:
            raise MpcBeConfigurationError(
                "The MPC-BE web-interface port must be between 1 and 65535."
            )

        return port

    def _playback_settings(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            playback = {}

        try:
            port = self.validate_port(
                playback.get("mpc_be_port")
            )
        except MpcBeConfigurationError:
            port = self.DEFAULT_PORT

        return {
            "port": port,
            "display_refresh_managed": (
                playback.get(
                    "mpc_be_display_refresh_managed",
                    False,
                )
                is True
            ),
            "audio_passthrough": (
                playback.get(
                    "mpc_be_audio_passthrough",
                    False,
                )
                is True
            ),
        }

    def _url(self):

        return (
            "http://127.0.0.1:"
            f"{self._playback_settings()['port']}"
            "/variables.html"
        )

    @classmethod
    def _parse(cls, text):

        fields = {}

        for match in cls.FIELD_PATTERN.finditer(text or ""):
            fields[match.group("key").casefold()] = html.unescape(
                match.group("value")
            ).strip()

        return fields

    @classmethod
    def _valid(cls, fields):

        return (
            isinstance(fields, dict)
            and cls.REQUIRED_FIELDS <= fields.keys()
            and fields.get("state", "").lstrip("-").isdigit()
        )

    def _read_variables(self):

        try:
            response = self.session.get(
                self._url(),
                timeout=self.REQUEST_TIMEOUT,
            )
        except Exception:
            return None

        if response.status_code != 200:
            return None

        fields = self._parse(response.text)

        return fields if self._valid(fields) else None

    def is_configured(self):

        return True

    def is_reachable(self):

        return self._read_variables() is not None

    def now_playing(self):

        fields = self._read_variables()

        if fields is None:
            return None

        path = fields.get("filepath", "").strip()

        # variables.html, like MPC-HC's status.json, can keep reporting the
        # last-loaded path after Stop - only Paused/Running (state 1/2) is
        # one active cinema session.
        if fields.get("state") not in self.PLAYING_STATES or not path:
            return None

        settings = self._playback_settings()

        # variables.html itself has no selected-audio-track field
        # (confirmed in source, see docs/mpc-be.md). A connected slave
        # session (app/mpc_be_slave_client.py) is a separate, optional
        # channel that can supply it; without one, this stays None/None,
        # the same as before this existed.
        audio_index, audio_name = None, None

        if self.slave_session is not None and self.slave_session.is_connected():
            try:
                audio_index, audio_name = (
                    self.slave_session.selected_audio_track()
                )
            except Exception:
                audio_index, audio_name = None, None

        return {
            "file": fields.get("file") or None,
            "path": path,
            "hdr": fields.get("hdr"),
            "selected_audio_index": audio_index,
            "selected_audio_name": audio_name,
            "display_refresh_managed": settings[
                "display_refresh_managed"
            ],
            "audio_passthrough": settings["audio_passthrough"],
        }
