import html
import os
import re
import time

import psutil
import requests

from app.local_configuration import local_configuration
from app.mpc_be_slave_client import (
    MpcBeSlaveError,
    MpcBeSlaveSession,
    get_shared_slave_session,
    start_shared_slave_session,
)
from app.nuvio_controller import WindowsWindowActivator
from app.windows_port_reservations import (
    port_reservations as default_port_reservations,
)


class MpcBeConfigurationError(RuntimeError):
    pass


class MpcBeController:

    DEFAULT_PORT = 13579
    # Always 127.0.0.1 (see _url()/_command_url() below) - no
    # user-configured host the way Kodi/Jellyfin/Emby have, so there's
    # no real case for tolerating more than a local web interface
    # needs. Lowered from 3.0 to match MpcHcController's own proven
    # value - found live 2026-10-02 that MPC-BE's old 3.0s was paid in
    # full on every single /api/mobile/players poll whenever it wasn't
    # running (both in player_capability_registry's own status() check
    # and in now_playing()'s own "is anything playing" check), one of
    # several contributors adding up to an ~8s Quick Launch load.
    REQUEST_TIMEOUT = 0.5
    PROCESS_NAMES = {"mpc-be.exe", "mpc-be64.exe"}

    # MPC-BE's own web interface has the same /command.html?wm_command=<id>
    # endpoint MPC-HC's does (confirmed by reading WebServer.cpp in
    # Aleksoid1978/MPC-BE - CWebClientSocket::OnCommand, registered at
    # "/command.html"), and MPC-BE's own resource.h defines the identical
    # numbering MPC-HC's fork does: ID_PLAY_PLAY 887, ID_PLAY_PAUSE 888,
    # ID_PLAY_PLAYPAUSE 889, ID_PLAY_STOP 890. Both read directly from
    # source, not memory. **NOT YET LIVE-VERIFIED** - MPC-HC's own 889 only
    # became trustworthy after a live test proved an earlier guess (902)
    # was wrong despite looking plausible; treat this the same way until
    # Richard confirms it against a real running MPC-BE.
    PLAY_PAUSE_TOGGLE_COMMAND = 889

    # "Jump" commands, ID_PLAY_SEEKBACKWARDSMALL / ID_PLAY_SEEKFORWARDSMALL
    # in MPC-BE's resource.h (read from source on 2026-10-05; not yet
    # confirmed against a running MPC-BE, which is why
    # restart_audio_output() checks that the position actually moved before
    # it trusts them).
    SEEK_BACKWARD_SMALL_COMMAND = 899
    SEEK_FORWARD_SMALL_COMMAND = 900

    # Deliberately no stop/close-via-wm_command constant here, same
    # reasoning as MpcHcController: MPC-HC's ID_PLAY_STOP was confirmed
    # live to reset a file's saved resume position to 0 rather than
    # preserving it. MPC-BE shares enough heritage with MPC-HC that its
    # own ID_PLAY_STOP (890) may well do the same - unconfirmed, and not
    # worth the risk when close() below (WM_CLOSE, the same message the
    # titlebar X button sends) is the one stop-family action already
    # proven safe for MPC-HC.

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
        process_iter=None,
        window_activator=None,
        port_reservations=None,
    ):

        self.configuration = configuration or local_configuration
        self.port_reservations = (
            port_reservations
            if port_reservations is not None
            else default_port_reservations
        )
        self.session = session or requests
        self.environment = (
            dict(environment)
            if environment is not None
            else os.environ
        )
        self.process_iter = process_iter or psutil.process_iter
        self.window_activator = (
            window_activator or WindowsWindowActivator()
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

    def _command_url(self, wm_command):

        return (
            "http://127.0.0.1:"
            f"{self._playback_settings()['port']}"
            f"/command.html?wm_command={wm_command}"
        )

    def _send_command(self, wm_command):

        try:
            response = self.session.get(
                self._command_url(wm_command),
                timeout=self.REQUEST_TIMEOUT,
            )
        except Exception:
            return False

        return response.status_code == 200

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

    def _read_variables(self, timeout=None):

        try:
            response = self.session.get(
                self._url(),
                timeout=timeout or self.REQUEST_TIMEOUT,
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

    def is_installed(self):

        return (
            MpcBeSlaveSession.installed_path(self.environment)
            is not None
        )

    def port_problem(self):
        """None, or why MPC-BE cannot open its web-interface port
        even though it is switched on: Windows has reserved that port
        for itself. Same finding as MpcHcController.port_problem() -
        see app/windows_port_reservations.py. Only worth calling once
        the web interface has already failed to answer."""

        port = self._playback_settings()["port"]

        try:
            if not self.port_reservations.is_reserved(port):
                return None

            try:
                playback = (
                    self.configuration.read("media").get("playback")
                    or {}
                )
            except Exception:
                playback = {}

            # MPC-HC is always offered the first free port, so MPC-BE
            # takes the next one - both can be blocked at once (their
            # defaults are neighbours) and must not be sent to the
            # same number.
            taken = (port, playback.get("mpc_hc_port"))
            for_mpc_hc = self.port_reservations.suggest_port(
                avoid=taken
            )
            suggested = self.port_reservations.suggest_port(
                avoid=taken + (for_mpc_hc,)
            )
        except Exception:
            return None

        change = (
            f"change \"Listen on Port\" to {suggested}, then enter "
            f"{suggested} for MPC-BE in StreamGaffer's Setup too."
            if suggested
            else (
                "change \"Listen on Port\" to a different number, "
                "then enter the same number for MPC-BE in "
                "StreamGaffer's Setup."
            )
        )

        return {
            "port": port,
            "suggested_port": suggested,
            "message": (
                "Windows has taken over the connection MPC-BE uses to "
                "tell StreamGaffer what is playing (port "
                f"{port}), so MPC-BE cannot use it. This can happen "
                "after a restart, and it is not a fault in MPC-BE. In "
                "MPC-BE, open View > Options > Webinterface and "
                f"{change}"
            ),
        }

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

    def _running_process_ids(self):

        identifiers = set()

        try:
            processes = self.process_iter(["name", "pid"])

            for process in processes:
                try:
                    name = str(
                        process.info.get("name") or ""
                    ).casefold()

                    if name not in self.PROCESS_NAMES:
                        continue

                    process_id = process.info.get("pid")

                    if process_id:
                        identifiers.add(int(process_id))
                except (
                    psutil.NoSuchProcess,
                    psutil.AccessDenied,
                    KeyError,
                    TypeError,
                    ValueError,
                ):
                    continue
        except (psutil.Error, OSError):
            pass

        return identifiers

    def position_milliseconds(self):

        fields = self._read_variables(timeout=self.NUDGE_REQUEST_TIMEOUT)

        if fields is None:
            return None

        try:
            return int(fields.get("position", ""))
        except (TypeError, ValueError):
            return None

    def restart_audio_output(self, sleep=time.sleep, clock=time.monotonic):
        """Wakes MPC-BE's audio back up after the HDMI link has dropped.

        Found live 2026-10-05: when StreamGaffer switches the screen's
        refresh rate just as a film starts, the HDMI link re-syncs, the
        raw-audio output (passthrough) goes silent and stays silent.
        Pausing does not bring it back; a brief tap of fast-forward, or
        switching track, does - both make MPC-BE reopen its audio output.
        So jump forward a little and straight back.

        Works through the web interface, so it needs no slave session
        and works when Stremio started MPC-BE. The position is read
        before and after the forward jump: if it did not move, the
        command id is not doing what is expected and nothing more is
        sent.
        """

        # Found live 2026-10-05 (first try): the web interface of a
        # just-started MPC-BE, straight after the HDMI link comes back,
        # answers slowly - the usual half-second wait failed every time.
        # Be patient here (it runs in the background, nothing waits on
        # it), and judge success by whether the position moved, not by
        # whether the reply to the jump command arrived in time.
        before = self._position_with_patience(sleep)
        read_before_at = clock()

        if before is None:
            return {
                "ok": False,
                "message": "MPC-BE's position could not be read.",
            }

        sent = self._send_command_patiently(self.SEEK_FORWARD_SMALL_COMMAND)
        after = None

        for _attempt in range(5):
            sleep(0.6)
            after = self.position_milliseconds()
            read_after_at = clock()

            if after is not None and after > before:
                break

        if after is None or after <= before:
            return {
                "ok": False,
                "message": (
                    "MPC-BE did not move after the jump command "
                    f"({sent}), so nothing further was sent."
                ),
            }

        back = self._send_command_patiently(self.SEEK_BACKWARD_SMALL_COMMAND)

        # One of the test PC's backward jumps got no reply in time (5
        # October 2026), so the film could have been left a few seconds
        # ahead. Give MPC-BE a moment to carry it out, then check the film
        # really moved back by about the jump's length; if not, send it once
        # more. Only once: a slow reply that was in fact carried out must not
        # be doubled.
        #
        # The film keeps playing the whole time, so the jump's length and the
        # move back are both judged with the playing time taken out. (The
        # first version ignored it, saw "not moved back" whenever the jump
        # was small next to the wait, and sent a second, unwanted jump back:
        # test PC, 6 October 2026, "then again HTTP 200".)
        played_ms = (read_after_at - read_before_at) * 1000
        jump = after - before - played_ms

        if jump <= 0:
            # Paused, or time did not pass as expected: the whole difference
            # is the jump.
            jump = after - before

        sleep(1.5)
        settled = self.position_milliseconds()
        settled_at = clock()
        resent = False

        if settled is not None:
            played_since = (settled_at - read_after_at) * 1000
            moved_back = (after + played_since) - settled

            if moved_back < jump / 2:
                back = (
                    f"{back}, then again "
                    f"{self._send_command_patiently(self.SEEK_BACKWARD_SMALL_COMMAND)}"
                )
                resent = True

        return {
            "ok": True,
            "resent_back": resent,
            "message": (
                "MPC-BE's audio output was reopened "
                f"(forward: {sent}, back: {back})."
            ),
        }

    NUDGE_REQUEST_TIMEOUT = 3.0

    def _position_with_patience(self, sleep):

        for attempt in range(6):
            position = self.position_milliseconds()

            if position is not None:
                return position

            sleep(1.0)

        return None

    def _send_command_patiently(self, wm_command):
        # What came back, for the log: "HTTP 200", "HTTP 404", or the
        # kind of failure. A timeout does not mean the command was not
        # carried out.
        try:
            response = self.session.get(
                self._command_url(wm_command),
                timeout=self.NUDGE_REQUEST_TIMEOUT,
            )
        except Exception as error:
            return type(error).__name__

        return f"HTTP {response.status_code}"

    def is_running(self):

        return bool(self._running_process_ids())

    def toggle_pause(self):

        # One button either pauses or resumes - see
        # PLAY_PAUSE_TOGGLE_COMMAND's own comment above for exactly what
        # is and isn't confirmed about this command id yet.
        return self._send_command(self.PLAY_PAUSE_TOGGLE_COMMAND)

    def close(self):

        # Same reasoning and mechanism as MpcHcController.close(): sends
        # WM_CLOSE (the titlebar X button's own message) rather than a
        # stop command or a hard kill, since only a graceful exit is
        # confirmed (for MPC-HC) to preserve a file's saved resume
        # position. This works whether or not MPC-BE is running in slave
        # mode - WM_CLOSE goes to its window directly, not over the
        # WM_COPYDATA channel, so it isn't limited to a
        # StreamGaffer-launched instance the way the audio-track getter is.
        process_ids = self._running_process_ids()

        if not process_ids:
            return {
                "ok": False,
                "message": "MPC-BE is not running.",
            }

        closed = self.window_activator.close(
            process_ids=process_ids,
            title_hint="MPC-BE",
            timeout=10.0,
        )

        if not closed:
            return {
                "ok": False,
                "message": "StreamGaffer could not close MPC-BE.",
            }

        return {
            "ok": True,
            "message": "MPC-BE was closed.",
        }
