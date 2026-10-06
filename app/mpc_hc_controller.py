import os
import re
import subprocess
import time
from pathlib import Path

import psutil
import requests

from app.file_version import read_file_version
from app.local_configuration import local_configuration
from app.nuvio_controller import WindowsWindowActivator
from app.windows_port_reservations import (
    port_reservations as default_port_reservations,
)


class MpcHcConfigurationError(RuntimeError):
    pass


class MpcHcController:

    DEFAULT_PORT = 13579
    # is_reachable() is on the hot path of every dashboard/home/operations
    # load via PlayerCapabilityRegistry.snapshot() - when MPC-HC isn't
    # running, the request has to fail before status() can return. A real
    # reply from the local web interface comes back in milliseconds, so
    # this only needs to be long enough to cover that, not to tolerate a
    # slow remote server (there isn't one - it's loopback).
    REQUEST_TIMEOUT = 0.5
    MINIMUM_JSON_VERSION = (2, 8, 2)
    PROCESS_NAMES = {"mpc-hc.exe", "mpc-hc64.exe"}
    VERSION_PATTERN = re.compile(r"^(\d+)\.(\d+)\.(\d+)(?:\.|$)")

    # MPC-HC's own command IDs (src/mpc-hc/resource.h), sent to its web
    # interface's /command.html?wm_command=<id> - a raw pass-through to
    # its normal menu system, not an endpoint of its own for tracks.
    # Track selection uses the real per-track "id" MPC-HC's own status
    # feed reports rather than a computed offset - confirmed live
    # (2026-09-28) that the audio and subtitle submenus don't share a
    # consistent layout, so no fixed base reliably lines up with every
    # track. ID_STREAM_SUB_ONOFF (956) is the separate, fixed command
    # that toggles subtitle display on/off, independent of which track
    # is selected - ID_SUBTITLES (979) is the top-level Play > Subtitles
    # menu item itself, not a toggle; confirmed live (2026-09-28) that
    # 979 hung indefinitely over the web command interface while 956
    # responded immediately and genuinely toggled subtitles off.
    SUBTITLES_TOGGLE_COMMAND = 956

    # ID_PLAY_PLAYPAUSE - confirmed live (2026-10-01) with Richard
    # watching the real screen and reading MPC-HC's own /variables.html
    # state before/after: a single send genuinely paused playback and
    # kept it paused (position frozen) until resumed, not a momentary
    # blip. 902 was tried first on the assumption it was this same
    # command and was wrong - it paused for about a second then resumed
    # itself, some other command entirely. 889 is confirmed directly
    # against MPC-HC's own real source (src/mpc-hc/resource.h in the
    # maintained clsid2/mpc-hc fork), not just memory, given how wrong
    # the first guess turned out to be.
    PLAY_PAUSE_TOGGLE_COMMAND = 889

    # ID_PLAY_STOP (890) was tried as a soft stop and confirmed live
    # (2026-10-01) to genuinely stop playback - but Richard separately
    # found MPC-HC resets a file's saved resume position to 0 when
    # stopped this way, rather than preserving it the way a graceful
    # exit does. Deliberately not kept as a command constant here:
    # close() below (WM_CLOSE, the same message the titlebar X button
    # sends) is the only stop-family action that's actually safe to
    # offer, so there is no separate "stop without closing" for MPC-HC
    # any more.

    # See NuvioController.LAUNCH_SETTLE_SECONDS - same shared
    # WindowsWindowActivator, same process-scan detection gap, same
    # fix: trust the process we just spawned ourselves for a grace
    # window instead of a second click racing the scan and spawning a
    # duplicate.
    LAUNCH_SETTLE_SECONDS = 15

    def __init__(
        self,
        configuration=None,
        session=None,
        environment=None,
        process_iter=None,
        process_launcher=None,
        executable=None,
        window_activator=None,
        port_reservations=None,
        version_reader=None,
    ):

        self.version_reader = version_reader or read_file_version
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
        self.process_launcher = process_launcher or subprocess.Popen
        self.window_activator = (
            window_activator or WindowsWindowActivator()
        )
        self.executable = (
            Path(executable)
            if executable is not None
            else self.installed_path(self.environment)
        )
        self._recent_launch_process = None
        self._recent_launch_at = None

    def _recently_launched_process(self):

        if (
            self._recent_launch_process is None
            or self._recent_launch_at is None
        ):
            return None

        age = time.monotonic() - self._recent_launch_at

        if age > self.LAUNCH_SETTLE_SECONDS:
            return None

        if self._recent_launch_process.poll() is not None:
            return None

        return self._recent_launch_process

    @classmethod
    def validate_port(cls, value):

        if value in (None, ""):
            return cls.DEFAULT_PORT

        if isinstance(value, bool):
            raise MpcHcConfigurationError(
                "The MPC-HC web-interface port must be a whole number."
            )

        try:
            port = int(value)
        except (TypeError, ValueError, OverflowError):
            raise MpcHcConfigurationError(
                "The MPC-HC web-interface port must be a whole number."
            )

        if str(value).strip() != str(port) or not 1 <= port <= 65535:
            raise MpcHcConfigurationError(
                "The MPC-HC web-interface port must be between 1 and 65535."
            )

        return port

    @staticmethod
    def candidate_paths(environment=None):

        environment = environment or os.environ
        candidates = []

        for variable in ("ProgramFiles", "ProgramFiles(x86)"):
            root = environment.get(variable)

            if not root:
                continue

            for filename in ("mpc-hc64.exe", "mpc-hc.exe"):
                path = Path(root) / "MPC-HC" / filename

                if path not in candidates:
                    candidates.append(path)

        return tuple(candidates)

    @classmethod
    def installed_path(cls, environment=None):

        for path in cls.candidate_paths(environment):
            try:
                if path.is_file():
                    return path
            except OSError:
                continue

        return Path()

    def _playback_settings(self):

        try:
            media = self.configuration.read("media")
            playback = media.get("playback") or {}
        except Exception:
            playback = {}

        try:
            port = self.validate_port(
                playback.get("mpc_hc_port")
            )
        except MpcHcConfigurationError:
            port = self.DEFAULT_PORT

        return {
            "port": port,
            "display_refresh_managed": (
                playback.get(
                    "mpc_hc_display_refresh_managed",
                    False,
                )
                is True
            ),
            "audio_passthrough": (
                playback.get(
                    "mpc_hc_audio_passthrough",
                    False,
                )
                is True
            ),
        }

    def _url(self):

        return (
            "http://127.0.0.1:"
            f"{self._playback_settings()['port']}"
            "/status.json"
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

    TRACK_SWITCH_TIMEOUT = 4.0

    def _send_track_command(self, wm_command):
        """Sends a track-switch command and waits as long as MPC-HC needs.

        Found on the test PC (6 October 2026): with Dolby/DTS bitstreaming
        on, MPC-HC reopens its audio output on a track change and answers
        the web command late. The usual half-second wait gave up, so the
        phone app was told the switch failed (HTTP 409) although the track
        had changed. Returns "ok" for a normal reply, "timeout" when no reply
        came in time (the command may well have been carried out), and None
        when it could not be sent at all.
        """

        try:
            response = self.session.get(
                self._command_url(wm_command),
                timeout=self.TRACK_SWITCH_TIMEOUT,
            )
        except requests.exceptions.Timeout:
            return "timeout"
        except Exception:
            return None

        return "ok" if response.status_code == 200 else None

    def _track_switched(self, kind, position, sleep=time.sleep):

        for _attempt in range(6):
            sleep(0.5)
            document = self._read_status()

            if document is not None:
                active = (document.get(kind) or {}).get("active")

                if active == position - 1:
                    return True

        return False

    def _switch_track(self, kind, position, command_id):

        sent = self._send_track_command(command_id)

        if sent == "ok":
            return True

        if sent == "timeout":
            return self._track_switched(kind, position)

        return False

    @staticmethod
    def _track_command_id(document, kind, position):

        # MPC-HC's audio and subtitle submenus are NOT always a clean
        # consecutive block starting at a fixed base id - confirmed
        # live (2026-09-28) that while audio tracks sat at exactly
        # base+1/+2/+3, the subtitle submenu had extra items (styling/
        # forced/no-subtitles entries) before the real language tracks,
        # putting them at base+6/+7/+8 instead of base+1/+2/+3. Reading
        # the real wm_command id MPC-HC itself reports for that track,
        # rather than computing an assumed offset, is correct
        # regardless of how many other items share that submenu.
        tracks = (document.get(kind) or {}).get("tracks")

        if (
            not isinstance(tracks, list)
            or position < 1
            or position > len(tracks)
            or not isinstance(tracks[position - 1], dict)
        ):
            return None

        command_id = tracks[position - 1].get("id")

        return command_id if isinstance(command_id, int) else None

    def set_audio_track(self, index):

        try:
            index = int(index)
        except (TypeError, ValueError):
            return False

        if index < 1:
            return False

        document = self._read_status()

        if document is None:
            return False

        command_id = self._track_command_id(document, "audio", index)

        if command_id is None:
            return False

        return self._switch_track("audio", index, command_id)

    def set_subtitle_track(self, index):

        try:
            index = int(index)
        except (TypeError, ValueError):
            return False

        document = self._read_status()

        if document is None:
            return False

        if index < 0:
            # ID_SUBTITLES toggles display on/off rather than setting
            # it - sending it while subtitles are already off would
            # turn them back on, the opposite of what -1 (this
            # codebase's "disable" convention) means. Only toggle when
            # they're actually showing right now.
            active = (document.get("subtitle") or {}).get("active")
            currently_shown = (
                isinstance(active, int)
                and not isinstance(active, bool)
                and active >= 0
            )

            return (
                self._send_command(self.SUBTITLES_TOGGLE_COMMAND)
                if currently_shown
                else True
            )

        if index < 1:
            return False

        command_id = self._track_command_id(document, "subtitle", index)

        if command_id is None:
            return False

        return self._switch_track("subtitle", index, command_id)

    @classmethod
    def _valid_status(cls, document):

        if not isinstance(document, dict):
            return False

        match = cls.VERSION_PATTERN.match(
            str(document.get("version") or "").strip()
        )

        if not match:
            return False

        version_number = tuple(int(part) for part in match.groups())
        state = document.get("state")

        return bool(
            version_number >= cls.MINIMUM_JSON_VERSION
            and isinstance(state, int)
            and not isinstance(state, bool)
            # A freshly opened MPC-HC 2.8.2 instance reports -1 / N/A
            # until any file has been loaded. It is a valid idle status,
            # distinct from 0 / Stopped with a retained last-file path.
            and state in {-1, 0, 1, 2}
            and isinstance(document.get("file"), str)
            and isinstance(document.get("path"), str)
            and isinstance(document.get("audio"), dict)
        )

    def _read_status(self):

        try:
            response = self.session.get(
                self._url(),
                timeout=self.REQUEST_TIMEOUT,
                headers={"Accept": "application/json"},
            )
        except Exception:
            return None

        if response.status_code != 200:
            return None

        try:
            document = response.json()
        except (TypeError, ValueError):
            return None

        return document if self._valid_status(document) else None

    def is_configured(self):

        return True

    def is_reachable(self):

        return self._read_status() is not None

    VARIABLES_VERSION_PATTERN = re.compile(
        r'<p id="version">([^<]*)</p>', re.IGNORECASE
    )

    def _variables_url(self):

        return self._url().rsplit("/", 1)[0] + "/variables.html"

    def installed_version(self):
        """The version of the MPC-HC program file, read from the file."""

        try:
            stamp = (str(self.executable), self.executable.stat().st_mtime_ns)
        except OSError:
            return None

        cached = getattr(self, "_version_cache", None)

        if cached and cached[0] == stamp:
            return cached[1]

        version = self.version_reader(self.executable)
        self._version_cache = (stamp, version)
        return version

    def outdated_version(self, probe_web=True):
        """The MPC-HC version text when its web interface answers but is
        older than the oldest version StreamGaffer can read, else None.

        Found on the test PC (5 October 2026): MPC-HC 2.8.1 with every
        setting correct was silently ignored, and StreamGaffer said "MPC-HC
        isn't running" while it was playing. Both known pages are tried,
        because an older MPC-HC may only have the older one. Only called
        after the normal status read has already failed.
        """

        for url in ((self._url(), self._variables_url()) if probe_web else ()):
            try:
                response = self.session.get(
                    url,
                    timeout=max(self.REQUEST_TIMEOUT, 1.0),
                    headers={"Accept": "application/json"},
                )
            except Exception:
                continue

            if getattr(response, "status_code", None) != 200:
                continue

            version = ""

            try:
                document = response.json()
                if isinstance(document, dict):
                    version = str(document.get("version") or "")
            except (TypeError, ValueError, AttributeError):
                found = self.VARIABLES_VERSION_PATTERN.search(
                    str(getattr(response, "text", "") or "")
                )
                version = found.group(1).strip() if found else ""

            match = self.VERSION_PATTERN.match(version.strip())

            if not match:
                continue

            number = tuple(int(part) for part in match.groups())

            if number < self.MINIMUM_JSON_VERSION:
                return version.strip()

        # The program file itself says its version even when MPC-HC is not
        # open, which is when most people first install it.
        installed = self.installed_version()
        match = self.VERSION_PATTERN.match(installed or "")

        if match:
            number = tuple(int(part) for part in match.groups())

            if number < self.MINIMUM_JSON_VERSION:
                return installed

        return None

    @classmethod
    def outdated_message(cls, version):

        minimum = ".".join(str(part) for part in cls.MINIMUM_JSON_VERSION)

        return (
            f"MPC-HC {version} is installed, but StreamGaffer needs MPC-HC "
            f"{minimum} or newer to see what it is playing. Install MPC-HC "
            f"{minimum} or newer (it is free), then try again."
        )

    @staticmethod
    def _selected_audio(document):

        audio = document.get("audio") or {}
        active = audio.get("active")
        tracks = audio.get("tracks")

        if (
            not isinstance(active, int)
            or isinstance(active, bool)
            or not isinstance(tracks, list)
            or not 0 <= active < len(tracks)
            or not isinstance(tracks[active], dict)
        ):
            return None, None

        name = str(tracks[active].get("name") or "").strip()
        return active, name or None

    def tracks(self):

        document = self._read_status()

        if document is None:
            return None

        def labelled(kind):

            block = document.get(kind) or {}
            tracks = block.get("tracks")
            active = block.get("active")

            if not isinstance(tracks, list):
                return []

            return [
                {
                    "index": position,
                    "label": str(track.get("name") or "").strip(),
                    "selected": position - 1 == active,
                }
                for position, track in enumerate(tracks, start=1)
                if isinstance(track, dict) and track.get("name")
            ]

        return {"audio": labelled("audio"), "subtitle": labelled("subtitle")}

    def now_playing(self):

        document = self._read_status()

        if document is None:
            return None

        path = str(document.get("path") or "").strip()

        # MPC-HC keeps the last path loaded after Stop. Paused and Running
        # both remain one cinema session; Stopped is the end of playback.
        if document.get("state") not in {1, 2} or not path:
            return None

        audio_index, audio_name = self._selected_audio(document)
        settings = self._playback_settings()

        return {
            **document,
            "selected_audio_index": audio_index,
            "selected_audio_name": audio_name,
            "display_refresh_managed": settings[
                "display_refresh_managed"
            ],
            "audio_passthrough": settings["audio_passthrough"],
        }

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

    def is_running(self):

        return bool(self._running_process_ids())

    def _installed(self):

        try:
            return self.executable.is_file()
        except OSError:
            return False

    def is_installed(self):

        return self._installed()

    def _activate(self, process_ids=None):

        try:
            return bool(
                self.window_activator.activate(
                    process_ids=(
                        set(process_ids or ())
                        | self._running_process_ids()
                    ),
                    process_id_supplier=self._running_process_ids,
                    title_hint="MPC-HC",
                    timeout=10.0,
                )
            )
        except (OSError, RuntimeError, TypeError, ValueError):
            return False

    def port_problem(self):
        """None, or why MPC-HC cannot open its web-interface port
        even though it is switched on: Windows has reserved that port
        for itself. Found live 2026-10-03 - see
        app/windows_port_reservations.py. Only worth calling once the
        web interface has already failed to answer."""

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

            suggested = self.port_reservations.suggest_port(
                avoid=(port, playback.get("mpc_be_port"))
            )
        except Exception:
            return None

        change = (
            f"change \"Listen on port\" to {suggested}, then enter "
            f"{suggested} for MPC-HC in StreamGaffer's Setup too."
            if suggested
            else (
                "change \"Listen on port\" to a different number, "
                "then enter the same number for MPC-HC in "
                "StreamGaffer's Setup."
            )
        )

        return {
            "port": port,
            "suggested_port": suggested,
            "message": (
                "Windows has taken over the connection MPC-HC uses to "
                "tell StreamGaffer what is playing (port "
                f"{port}), so MPC-HC cannot use it. This can happen "
                "after a restart, and it is not a fault in MPC-HC. In "
                "MPC-HC, open View > Options > Player > Web Interface "
                f"and {change}"
            ),
        }

    def status(self):

        reachable = self.is_reachable()
        running = self.is_running()
        installed = self._installed() or running

        if reachable:
            return {
                "state": "ready",
                "ready": True,
                "installed": installed,
                "running": running,
                "can_launch": installed,
                "message": "MPC-HC's local playback status is ready.",
            }

        if running or installed:
            outdated = (
                self.outdated_version()
                if running
                else self.outdated_version(probe_web=False)
            )

            if outdated is not None:
                return {
                    "state": "update_required",
                    "ready": False,
                    "installed": True,
                    "running": running,
                    "can_launch": True,
                    "outdated_version": outdated,
                    "message": self.outdated_message(outdated),
                }

        if installed:
            problem = self.port_problem()

            if problem is not None:
                return {
                    "state": "setup_required",
                    "ready": False,
                    "installed": True,
                    "running": running,
                    "can_launch": True,
                    "port_blocked": True,
                    "port": problem["port"],
                    "suggested_port": problem["suggested_port"],
                    "message": problem["message"],
                }

            return {
                "state": "setup_required",
                "ready": False,
                "installed": True,
                "running": running,
                "can_launch": True,
                "message": (
                    "MPC-HC was found. In MPC-HC's Player > Web "
                    "Interface settings, enable the web interface and "
                    "restrict it to localhost."
                ),
            }

        return {
            "state": "unavailable",
            "ready": False,
            "installed": False,
            "running": False,
            "can_launch": False,
            "message": "StreamGaffer could not find MPC-HC.",
        }

    def launch(self):

        status = self.status()
        settling = self._recently_launched_process()

        if status["running"] or settling is not None:
            process_ids = (
                {settling.pid} if settling is not None else None
            )
            foregrounded = self._activate(process_ids)
            return {
                "ok": True,
                "foregrounded": foregrounded,
                "message": (
                    "MPC-HC was brought to the foreground."
                    if foregrounded
                    else (
                        "MPC-HC is still starting up."
                        if settling is not None
                        else status["message"]
                    )
                ),
            }

        if not status["can_launch"]:
            return {"ok": False, "message": status["message"]}

        try:
            process = self.process_launcher(
                [str(self.executable), "/fullscreen"],
                creationflags=getattr(
                    subprocess,
                    "CREATE_NO_WINDOW",
                    0,
                ),
            )
        except (OSError, subprocess.SubprocessError):
            return {
                "ok": False,
                "message": "StreamGaffer could not launch MPC-HC.",
            }

        self._recent_launch_process = process
        self._recent_launch_at = time.monotonic()

        process_id = getattr(process, "pid", None)
        foregrounded = self._activate(
            {process_id} if process_id else None
        )

        return {
            "ok": True,
            "foregrounded": foregrounded,
            "message": (
                "MPC-HC was launched."
                if status["ready"]
                else (
                    f"MPC-HC was launched. {status['message']}"
                    if status.get("port_blocked")
                    else (
                        "MPC-HC was launched. Enable its local web "
                        "interface before using automatic cinema "
                        "switching."
                    )
                )
            ),
        }

    def toggle_pause(self):

        # One button either pauses or resumes, same shape as mpv/Kodi's
        # real native toggle - MPC-HC's own ID_PLAY_PLAYPAUSE command
        # already does this itself rather than needing to read the
        # current state first and pick a direction.
        return self._send_command(self.PLAY_PAUSE_TOGGLE_COMMAND)

    def close(self):

        # Corrected 2026-10-01 - the previous comment here ("a hard
        # kill costs nothing") was wrong. Richard found MPC-HC only
        # writes a file's final resume position to its history on a
        # graceful exit - a hard kill (what this used to do) skips
        # that, same as ID_PLAY_STOP (tried as a soft stop, see the
        # comment above PLAY_PAUSE_TOGGLE_COMMAND) resetting
        # it outright. Sends the same WM_CLOSE message MPC-HC's own
        # titlebar X button sends instead, which does save it.
        process_ids = self._running_process_ids()

        if not process_ids:
            return {
                "ok": False,
                "message": "MPC-HC is not running.",
            }

        closed = self.window_activator.close(
            process_ids=process_ids,
            title_hint="MPC-HC",
            timeout=10.0,
        )

        if not closed:
            return {
                "ok": False,
                "message": "StreamGaffer could not close MPC-HC.",
            }

        return {
            "ok": True,
            "message": "MPC-HC was closed.",
        }
