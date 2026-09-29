import html
import os
import re

import requests

from app.local_configuration import local_configuration
from app.mpc_be_slave_client import (
    MpcBeSlaveError,
    MpcBeSlaveSession,
    get_shared_slave_session,
    start_shared_slave_session,
)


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
        environment=None,
        slave_session_starter=None,
    ):

        self.configuration = configuration or local_configuration
        self.session = session or requests
        self.environment = (
            dict(environment)
            if environment is not None
            else os.environ
        )
        self._slave_session_starter = (
            slave_session_starter or start_shared_slave_session
        )
        self._shared_slave_session_getter = get_shared_slave_session
        # Optional: a connected MpcBeSlaveSession (see
        # app/mpc_be_slave_client.py) supplies the selected audio track
        # variables.html has never had. None here means "no slave session
        # explicitly given" - _active_slave_session() then falls back to
        # the process-wide shared one a launch action may have connected
        # (a separately-constructed MpcBeController instance, e.g. one
        # ProviderManager builds for actual polling, still needs to see a
        # session a launch route connected on its own MpcBeController
        # instance).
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

    def _active_slave_session(self):

        if self.slave_session is not None:
            return self.slave_session

        return self._shared_slave_session_getter()

    def status(self):

        installed_path = MpcBeSlaveSession.installed_path(
            self.environment
        )
        installed = installed_path is not None
        session = self._active_slave_session()
        slave_connected = (
            session is not None and session.is_connected()
        )

        if slave_connected:
            return {
                "state": "ready",
                "ready": True,
                "installed": installed,
                "running": True,
                "can_launch": True,
                "message": (
                    "MPC-BE is running in slave mode - the currently "
                    "selected audio track is detected."
                ),
            }

        if installed:
            return {
                "state": "not_connected",
                "ready": False,
                "installed": True,
                "running": False,
                "can_launch": True,
                "message": (
                    "Launching MPC-BE this way starts a new, dedicated "
                    "instance with audio-track detection enabled. It "
                    "cannot attach to an MPC-BE window already open."
                ),
            }

        return {
            "state": "unavailable",
            "ready": False,
            "installed": False,
            "running": False,
            "can_launch": False,
            "message": "StreamGaffer could not find MPC-BE.",
        }

    def launch(self):

        status = self.status()

        if status["running"]:
            return {
                "ok": True,
                "message": status["message"],
            }

        if not status["can_launch"]:
            return {"ok": False, "message": status["message"]}

        try:
            self._slave_session_starter()
        except MpcBeSlaveError as error:
            return {
                "ok": False,
                "message": (
                    "Could not start MPC-BE in slave mode: "
                    f"{error}"
                ),
            }

        return {
            "ok": True,
            "message": (
                "MPC-BE was launched with audio-track detection enabled."
            ),
        }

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
        session = self._active_slave_session()

        if session is not None and session.is_connected():
            try:
                audio_index, audio_name = session.selected_audio_track()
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

    def tracks(self):

        session = self._active_slave_session()

        if session is None or not session.is_connected():
            return None

        def labelled(names, active_index):

            return [
                {
                    "index": position,
                    "label": name,
                    "selected": position - 1 == active_index,
                }
                for position, name in enumerate(names, start=1)
                if name
            ]

        # One round trip per track type, not two - list_audio_tracks()/
        # list_subtitle_tracks() return names and the active index
        # together from a single request, instead of asking MPC-BE for
        # the same payload twice (confirmed live 2026-09-29: the extra
        # round trips were slow enough right after a switch to look
        # like a hang).
        try:
            audio_names, active_audio_index = session.list_audio_tracks()
        except Exception:
            audio_names, active_audio_index = [], None

        try:
            subtitle_names, active_subtitle_index = (
                session.list_subtitle_tracks()
            )
        except Exception:
            subtitle_names, active_subtitle_index = [], None

        return {
            "audio": labelled(audio_names, active_audio_index),
            "subtitle": labelled(subtitle_names, active_subtitle_index),
        }

    @staticmethod
    def _slave_track_index(position):

        # MPC-BE's own slave protocol (mpcapi.h) is zero-based - "the
        # 1st/2nd/3rd track" (the 1-based convention every other player
        # here uses) has to be shifted down by one. Confirmed live
        # (2026-09-28): position 3 did nothing (there was no 4th
        # track), position 2 landed on the real 3rd track.
        try:
            position = int(position)
        except (TypeError, ValueError):
            return None

        if position < 1:
            return None

        return position - 1

    def set_audio_track(self, index):

        # Only reachable over the same slave session now_playing()
        # already needs for selected_audio_track() - variables.html
        # itself has no track control, same as it has no track read.
        session = self._active_slave_session()

        if session is None or not session.is_connected():
            return False

        slave_index = self._slave_track_index(index)

        if slave_index is None:
            return False

        try:
            return bool(session.set_audio_track(slave_index))
        except Exception:
            return False

    def set_subtitle_track(self, index):

        session = self._active_slave_session()

        if session is None or not session.is_connected():
            return False

        # -1 (this codebase's "off" convention) passes straight through
        # untranslated - MPC-BE's own slave protocol already uses -1 to
        # disable subtitles the same way (confirmed in mpcapi.h).
        try:
            index = int(index)
        except (TypeError, ValueError):
            return False

        if index == -1:
            slave_index = -1
        else:
            slave_index = self._slave_track_index(index)

            if slave_index is None:
                return False

        try:
            return bool(session.set_subtitle_track(slave_index))
        except Exception:
            return False
