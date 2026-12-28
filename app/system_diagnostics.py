import copy
import json
import re
import subprocess
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from datetime import datetime, timezone
from pathlib import Path

import psutil

from app.audio.spatial_control import SpatialAudioController
from app.audio.spatial_processors import SpatialAudioProcessors
from app.audio.windows_output import WindowsAudioOutput
from app.display.adapter import DisplayAdapter
from app.emby_controller import EmbyController
from app.docker_cli import docker_executable
from app.ffprobe_cli import (
    bundled_ffprobe_missing,
    ffprobe_executable,
)
from app.local_configuration import LocalConfiguration
from app.mobile_tls import mobile_tls_listener_problem
from app.jellyfin_controller import JellyfinController
from app.kodi_controller import KodiController
from app.mpc_be_controller import MpcBeController
from app.mpc_hc_controller import MpcHcController
from app.mpv_controller import MpvController
from app.output_signal import OutputSignalReadModel
from app.player_port_fix import default_player_port_fixes
from app.plex_controller import PlexController
from app.potplayer_controller import PotPlayerController
from app.product_identity import user_data_root as resolve_user_data_root
from app.receivers.manager import ReceiverManager
from app.stremio_controller import StremioController
from app.vlc_controller import VlcController
from app.secure_settings import SecureSettingsStore
from app.televisions.manager import TelevisionManager
from config.version import VERSION


def redact_report_text(text):

    text = str(text)
    text = re.sub(
        r"https?://[^\s]+",
        "[redacted-url]",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        r"[A-Za-z]:\\Users\\[^\\\s]+",
        r"C:\\Users\\[redacted]",
        text,
        flags=re.IGNORECASE,
    )
    text = re.sub(
        (
            r"(?i)(api[_ -]?key|token|password|secret)"
            r"\s*[:=]\s*[^\s,;]+"
        ),
        r"\1=[redacted]",
        text,
    )
    # Bare IPv4 address, with or without a :port suffix - the existing
    # URL pattern only catches addresses behind an http(s) scheme. The
    # trailing (?!:\d) stops an ISO-8601 timestamp's HH:MM:SS chain
    # from being mistaken for address:port.
    text = re.sub(
        r"\b(?:\d{1,3}\.){3}\d{1,3}(?::\d{1,5})?\b(?!:\d)",
        "[redacted-address]",
        text,
    )
    # A dotted or hyphenated hostname followed by :port (e.g.
    # "receiver.local:8080", "denon-avr:23"). Requires a dot or hyphen
    # in the host part so plain numbers or product names never match;
    # the trailing (?!:\d) keeps an ISO-8601 timestamp's date-hyphens
    # immediately followed by an HH:MM:SS time (e.g.
    # "2026-09-16T04:41:11") from being mistaken for a hostname:port.
    text = re.sub(
        r"\b[A-Za-z0-9](?:[A-Za-z0-9-]*[.-][A-Za-z0-9.-]*)"
        r":\d{1,5}\b(?!:\d)",
        "[redacted-address]",
        text,
    )
    return text


class SystemDiagnostics:

    # Was 20 - fine when only the dedicated Diagnostics page's own
    # "Run checks again" button read this, but the homepage now polls
    # this on every single visit (see /dashboard/status), so 20s meant
    # a full re-check (Docker, config files, players) every time
    # Richard navigated away and back for more than 20 seconds -
    # confirmed live as "diagnostics is running again" every time he
    # returned to the homepage. Five minutes is long enough that normal
    # navigation between pages never re-triggers it, short enough that
    # a real environment change still shows up soon. The Diagnostics
    # page's own "Run checks again" button still forces a fresh run
    # immediately regardless of this cache.
    CACHE_SECONDS = 300

    STATUS_LABELS = {
        "healthy": "Healthy",
        "warning": "Warning",
        "action_required": "Action required",
    }

    CONFIG_FILES = (
        ("settings.json", "application settings"),
        ("services.json", "service configuration"),
        ("providers.json", "playback monitoring"),
    )

    def __init__(
        self,
        service_status=None,
        stremio_controller=None,
        mpv_controller=None,
        mpc_hc_controller=None,
        mpc_be_controller=None,
        vlc_controller=None,
        potplayer_controller=None,
        player_connection_sources=None,
        player_port_fixes=None,
        port_protection=None,
        nuvio_controller=None,
        mobile_connection_problem=None,
        configuration=None,
        project_root=None,
        docker_resolver=None,
        ffprobe_resolver=None,
        ffprobe_bundle_missing=None,
        display_factory=None,
        audio_output_factory=None,
        spatial_processors_factory=None,
        receiver_manager=None,
        television_manager=None,
        output_signal=None,
        spatial_audio_controller=None,
        command_runner=None,
        process_iter=None,
        clock=None,
    ):

        self.service_status = service_status
        self.stremio = (
            stremio_controller
            or StremioController()
        )
        self.project_root = (
            Path(project_root)
            if project_root is not None
            else Path(__file__).resolve().parents[1]
        )
        self.user_data_root = resolve_user_data_root(self.project_root)
        self.configuration = (
            configuration or LocalConfiguration(self.project_root)
        )
        self.potplayer = (
            potplayer_controller
            or PotPlayerController(configuration=self.configuration)
        )
        self.mpv = (
            mpv_controller
            or MpvController(configuration=self.configuration)
        )
        self.mpc_hc = (
            mpc_hc_controller
            or MpcHcController(configuration=self.configuration)
        )
        self.mpc_be = (
            mpc_be_controller
            or MpcBeController(configuration=self.configuration)
        )
        self.vlc = (
            vlc_controller
            or VlcController(configuration=self.configuration)
        )
        # (name, controller) for each player whose own local port
        # Windows could reserve - see _connection_check().
        self.player_connection_sources = (
            tuple(player_connection_sources)
            if player_connection_sources is not None
            else (
                ("MPC-HC", self.mpc_hc),
                ("MPC-BE", self.mpc_be),
                (
                    "Kodi",
                    KodiController(configuration=self.configuration),
                ),
                (
                    "VLC",
                    VlcController(configuration=self.configuration),
                ),
                (
                    "Jellyfin",
                    JellyfinController(
                        configuration=self.configuration
                    ),
                ),
                (
                    "Emby",
                    EmbyController(configuration=self.configuration),
                ),
                (
                    "Plex",
                    PlexController(configuration=self.configuration),
                ),
            )
        )
        self.player_port_fixes = (
            tuple(player_port_fixes)
            if player_port_fixes is not None
            else default_player_port_fixes(self.mpc_hc, self.mpc_be)
        )
        # None (the default) leaves the protection row out entirely.
        self.port_protection = port_protection
        # Same for the Nuvio version row - see _nuvio_version_check().
        self.nuvio_controller = nuvio_controller
        self.mobile_connection_problem = (
            mobile_connection_problem or mobile_tls_listener_problem
        )
        self.docker_resolver = (
            docker_resolver or docker_executable
        )
        self.ffprobe_resolver = (
            ffprobe_resolver or ffprobe_executable
        )
        self.ffprobe_bundle_missing = (
            ffprobe_bundle_missing
            or bundled_ffprobe_missing
        )
        self.display_factory = (
            display_factory or DisplayAdapter
        )
        self.audio_output_factory = (
            audio_output_factory or WindowsAudioOutput
        )
        self.spatial_processors_factory = (
            spatial_processors_factory
            or SpatialAudioProcessors
        )
        self.receiver_manager = (
            receiver_manager
            or ReceiverManager(
                configuration=LocalConfiguration(
                    self.project_root
                )
            )
        )
        self.television_manager = (
            television_manager
            or TelevisionManager(
                configuration=LocalConfiguration(
                    self.project_root
                ),
                secure_settings=SecureSettingsStore(
                    path=(
                        self.user_data_root
                        / "data"
                        / "television_secure_settings.json"
                    )
                ),
            )
        )
        self.output_signal = (
            output_signal or OutputSignalReadModel()
        )
        self.spatial_audio_controller = (
            spatial_audio_controller or SpatialAudioController()
        )
        self.command_runner = (
            command_runner or self._run_command
        )
        self.process_iter = (
            process_iter or psutil.process_iter
        )
        self.clock = clock or time.monotonic

        self._cache = None
        self._cached_at = 0
        self._cache_lock = threading.Lock()

    @staticmethod
    def _run_command(command, timeout):

        startupinfo = None
        creationflags = 0

        if hasattr(subprocess, "STARTUPINFO"):

            startupinfo = subprocess.STARTUPINFO()
            startupinfo.dwFlags |= (
                subprocess.STARTF_USESHOWWINDOW
            )

            creationflags = getattr(
                subprocess,
                "CREATE_NO_WINDOW",
                0,
            )

        return subprocess.run(
            command,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
            startupinfo=startupinfo,
            creationflags=creationflags,
        )

    @staticmethod
    def _check(
        check_id,
        name,
        status,
        summary,
        guidance,
        detail=None,
        report_detail=None,
    ):

        return {
            "id": check_id,
            "name": name,
            "status": status,
            "label": SystemDiagnostics.STATUS_LABELS[
                status
            ],
            "summary": summary,
            "guidance": guidance,
            "detail": detail,
            "report_detail": report_detail,
        }

    def _safe_check(self, check_id, name, function):

        try:

            return function()

        except Exception:

            return self._check(
                check_id,
                name,
                "action_required",
                f"StreamGaffer could not complete the {name.lower()} check.",
                (
                    "Restart StreamGaffer and run diagnostics again. "
                    "If the problem remains, use the safe "
                    "diagnostic report when asking for help."
                ),
            )

    @staticmethod
    def _valid_config(filename, data):

        if not isinstance(data, dict):

            return False

        if filename == "settings.json":

            application = data.get("application")

            return (
                isinstance(application, str)
                and bool(application.strip())
            )

        if filename == "providers.json":

            providers = data.get("providers")

            return (
                isinstance(providers, list)
                and all(
                    isinstance(provider, str)
                    and provider.strip()
                    for provider in providers
                )
            )

        if filename == "services.json":

            services = data.get("services")

            if not isinstance(services, list):

                return False

            for service in services:

                if not isinstance(service, dict):

                    return False

                if not all(
                    isinstance(service.get(field), str)
                    and service[field].strip()
                    for field in (
                        "name",
                        "container",
                        "url",
                    )
                ):

                    return False

                port = service.get("port")

                if (
                    isinstance(port, bool)
                    or not isinstance(port, int)
                    or not 1 <= port <= 65535
                ):

                    return False

            return True

        return False

    def _config_check(self):

        problems = []

        for filename, description in self.CONFIG_FILES:

            path = self.project_root / "config" / filename

            if filename in {
                "services.json",
                "providers.json",
            }:
                local_path = (
                    self.user_data_root
                    / "data"
                    / "profile"
                    / filename
                )

                if local_path.is_file():
                    path = local_path

            try:

                with path.open(
                    "r",
                    encoding="utf-8",
                ) as file:

                    data = json.load(file)

            except (OSError, json.JSONDecodeError):

                problems.append(description)
                continue

            if not self._valid_config(
                filename,
                data,
            ):

                problems.append(description)

        if problems:

            return self._check(
                "configuration",
                "Configuration files",
                "action_required",
                "One or more StreamGaffer configuration files are unavailable or invalid.",
                (
                    "Restore the affected configuration from a "
                    "known-good copy before restarting StreamGaffer."
                ),
                "Affected areas: " + ", ".join(problems),
            )

        return self._check(
            "configuration",
            "Configuration files",
            "healthy",
            "StreamGaffer's configuration files are readable and valid JSON.",
            "No action is required.",
            "Configuration values are never included in this check.",
        )

    def _docker_check(self):

        executable = self.docker_resolver()

        try:

            result = self.command_runner(
                [
                    executable,
                    "version",
                    "--format",
                    "{{.Server.Version}}",
                ],
                timeout=5,
            )

        except (OSError, subprocess.SubprocessError):

            result = None

        if result is None or result.returncode != 0:

            return self._check(
                "docker",
                "Docker engine",
                "action_required",
                "StreamGaffer cannot communicate with Docker Desktop.",
                (
                    "Start Docker Desktop, wait for it to finish "
                    "starting, then refresh diagnostics."
                ),
            )

        return self._check(
            "docker",
            "Docker engine",
            "healthy",
            "Docker Desktop is available to StreamGaffer.",
            "No action is required.",
        )

    def _ffprobe_check(self):

        if self.ffprobe_bundle_missing():

            return self._check(
                "ffprobe",
                "Playback analysis",
                "action_required",
                "StreamGaffer's bundled FFprobe is missing.",
                (
                    "Run Repair from Windows Installed apps to restore "
                    "the damaged StreamGaffer installation."
                ),
            )

        executable = self.ffprobe_resolver()

        try:

            result = self.command_runner(
                [executable, "-version"],
                timeout=5,
            )

        except subprocess.TimeoutExpired:

            try:

                # The first launch of a new unsigned executable can be
                # delayed by antivirus inspection. This retry belongs
                # only to diagnostics; playback-analysis timeouts stay
                # unchanged.
                result = self.command_runner(
                    [executable, "-version"],
                    timeout=20,
                )

            except subprocess.TimeoutExpired:

                return self._check(
                    "ffprobe",
                    "Playback analysis",
                    "warning",
                    "FFprobe is still starting.",
                    (
                        "Wait for antivirus inspection to finish, then "
                        "refresh diagnostics."
                    ),
                )

            except (OSError, subprocess.SubprocessError):

                result = None

        except (OSError, subprocess.SubprocessError):

            result = None

        if result is None or result.returncode != 0:

            return self._check(
                "ffprobe",
                "Playback analysis",
                "action_required",
                "FFprobe is not available to StreamGaffer's background process.",
                (
                    "Install FFmpeg or set STREAMGAFFER_FFPROBE "
                    "(ORION_FFPROBE is still accepted) to the "
                    "full path of ffprobe.exe, then restart StreamGaffer."
                ),
            )

        return self._check(
            "ffprobe",
            "Playback analysis",
            "healthy",
            "FFprobe is available for playback metadata analysis.",
            "No action is required.",
        )

    def _display_check(self):

        mode = self.display_factory().current_mode()

        if mode is None:

            return self._check(
                "display",
                "Display control",
                "action_required",
                "StreamGaffer cannot read the current Windows display mode.",
                (
                    "Confirm the television is connected and "
                    "restart StreamGaffer in the signed-in Windows session."
                ),
            )

        return self._check(
            "display",
            "Display control",
            "healthy",
            "StreamGaffer can read the active display mode.",
            "No action is required.",
            (
                f"Current mode: {mode.width}x{mode.height} "
                f"at {mode.refresh} Hz."
            ),
        )

    def _configured_receiver(self):

        candidates = (
            self.user_data_root
            / "data"
            / "profile"
            / "media.json",
            self.user_data_root
            / "data"
            / "media_profile.json",
        )

        for path in candidates:

            try:

                document = json.loads(
                    path.read_text(encoding="utf-8")
                )
                receiver = (
                    document.get("audio", {})
                    .get("receiver")
                )

                if isinstance(receiver, str) and receiver.strip():

                    return receiver.strip()

            except (OSError, ValueError, TypeError):

                continue

        return None

    @staticmethod
    def _device_key(value):

        return re.sub(
            r"[^a-z0-9]+",
            "",
            str(value or "").casefold(),
        )

    def _audio_check(self):

        try:

            endpoint = (
                self.audio_output_factory()
                .default_endpoint()
            )

        except Exception:

            return self._check(
                "audio_output",
                "Windows audio output",
                "warning",
                "StreamGaffer could not identify the default Windows audio output.",
                (
                    "Confirm a playback device is enabled in Windows, "
                    "then refresh diagnostics. StreamGaffer will not change it."
                ),
            )

        detail = f"Default output: {endpoint.name}."
        processor_report = "No optional spatial processor was detected."

        try:

            processors = (
                self.spatial_processors_factory()
                .installed()
            )
            processor_names = [
                processor["name"]
                for processor in processors
                if processor.get("name")
            ]

            if processor_names:

                joined = ", ".join(processor_names)
                detail += f" Spatial processors: {joined}."
                processor_report = (
                    f"Optional spatial processors detected: {joined}."
                )

            else:

                detail += " Spatial processors: none detected."

        except Exception:

            detail += " Spatial processor availability was not observed."
            processor_report = (
                "Optional spatial processor availability was not observed."
            )

        receiver_problem = False

        try:

            receiver = self.receiver_manager.observe()

            if receiver and receiver.get("available"):

                receiver_parts = [
                    receiver.get("name"),
                    receiver.get("selected_input"),
                    receiver.get("sound_mode"),
                ]
                receiver_summary = ", ".join(
                    str(part)
                    for part in receiver_parts
                    if part
                )
                detail += f" Receiver: {receiver_summary}."
                processor_report += (
                    " Read-only receiver status is available."
                )

            elif receiver:

                receiver_problem = True
                detail += (
                    " Receiver: "
                    + str(
                        receiver.get("error")
                        or "status unavailable"
                    )
                )
                processor_report += (
                    " Configured receiver status is unavailable."
                )

        except Exception:

            processor_report += (
                " Receiver monitoring was not available."
            )

        if endpoint.form_factor:

            detail += f" Type: {endpoint.form_factor}."

        if not endpoint.active:

            return self._check(
                "audio_output",
                "Windows audio output",
                "warning",
                "The default Windows audio output is not active.",
                (
                    "Select the intended HDMI or receiver output in "
                    "Windows before playback."
                ),
                detail,
                (
                    "The default audio endpoint is not active. "
                    + processor_report
                ),
            )

        receiver = self._configured_receiver()
        receiver_key = self._device_key(receiver)
        endpoint_key = self._device_key(endpoint.name)
        unconfigured = receiver_key in {
            "",
            "notconfigured",
            "none",
        }

        if unconfigured:

            return self._check(
                "audio_output",
                "Windows audio output",
                "warning",
                (
                    "The default Windows audio output is active, but "
                    "no receiver is identified in StreamGaffer's profile."
                ),
                (
                    "Review System Setup and describe the intended "
                    "receiver or audio output."
                ),
                detail,
                (
                    "The default audio endpoint is active. "
                    + processor_report
                ),
            )

        matches = (
            receiver_key in endpoint_key
            or endpoint_key in receiver_key
        )

        if matches:

            if receiver_problem:

                return self._check(
                    "audio_output",
                    "Windows audio output",
                    "warning",
                    (
                        "The Windows output matches the configured "
                        "receiver, but its network status is unavailable."
                    ),
                    (
                        "Confirm the receiver address and enable its "
                        "network-control setting, then refresh diagnostics."
                    ),
                    detail,
                    (
                        "The configured receiver matches the active default "
                        "endpoint, but receiver status is unavailable. "
                        + processor_report
                    ),
                )

            return self._check(
                "audio_output",
                "Windows audio output",
                "healthy",
                "The configured receiver is the default Windows audio output.",
                "No action is required.",
                detail,
                (
                    "The configured receiver matches the active default "
                    "endpoint. "
                    + processor_report
                ),
            )

        # The PC plugged into the TV, with the TV passing the sound on to the
        # receiver (ARC or eARC), makes the TV's own output Windows' default.
        # That is a real setup, not a fault: the person only has to say so
        # (test PC, 9 October 2026: LG TV output, Denon receiver).
        if re.search(
            r"(?:^|[^a-z])tv(?:[^a-z]|$)|television",
            str(endpoint.name or "").casefold(),
        ):

            return self._check(
                "audio_output",
                "Windows audio output",
                "warning",
                (
                    "Windows sends the sound to a TV output "
                    f"({endpoint.name}), not to the receiver named in "
                    "StreamGaffer's setup."
                ),
                (
                    "If the TV passes the sound on to your receiver "
                    "(ARC or eARC), that is fine: in Setup, Playback and "
                    "audio, put this output's name in Receiver/output "
                    f"(\"{endpoint.name}\"). If the PC should send the "
                    "sound straight to the receiver, choose the receiver's "
                    "output in Windows instead."
                ),
                detail,
                (
                    "The default endpoint looks like a TV. If the TV feeds "
                    "the receiver, name this endpoint in Receiver/output. "
                    + processor_report
                ),
            )

        return self._check(
            "audio_output",
            "Windows audio output",
            "warning",
            (
                "The default Windows audio output does not match "
                "StreamGaffer's configured receiver."
            ),
            (
                "Select the intended HDMI receiver output in Windows "
                "or correct the receiver description in System Setup."
            ),
            detail,
            (
                "The configured receiver does not match the default "
                "endpoint. "
                + processor_report
            ),
        )

    def _television_check(self):

        try:
            adapter = self.television_manager.configured()
        except Exception:
            return self._check(
                "television",
                "Television monitor",
                "warning",
                "The television monitoring profile is invalid.",
                "Review the television family and local address in Setup.",
            )

        if adapter is None:
            return self._check(
                "television",
                "Television monitor",
                "healthy",
                "Optional television monitoring is not configured.",
                "No action is required.",
                report_detail="No television monitoring address is configured.",
            )

        try:
            paired = self.television_manager.paired()
        except Exception:
            paired = False

        if not paired:
            return self._check(
                "television",
                "Television monitor",
                "warning",
                "The LG television is configured but has not approved StreamGaffer.",
                "Turn on the television and pair the read-only monitor in Setup.",
                report_detail="Television monitoring is configured but not paired.",
            )

        try:
            observed = self.television_manager.observe()
        except Exception:
            observed = None

        if not isinstance(observed, dict) or not observed.get("available"):
            return self._check(
                "television",
                "Television monitor",
                "warning",
                "The configured LG television did not answer safely.",
                (
                    "Confirm the television is on and on the same local "
                    "network, then refresh Diagnostics."
                ),
                report_detail="The paired television did not answer a read-only check.",
            )

        parts = [
            observed.get("model"),
            observed.get("power"),
            observed.get("picture_mode"),
        ]
        detail = " · ".join(str(part) for part in parts if part)
        return self._check(
            "television",
            "Television monitor",
            "healthy",
            "StreamGaffer can read the LG television without controlling it.",
            "No action is required.",
            detail or "Read-only LG webOS status is available.",
            "Read-only LG webOS status is available; the address is excluded.",
        )

    def _output_signal_check(self):

        # Signal reporting is a capability of the equipment the user
        # configured. When no configured television or receiver can report
        # the signal it receives there is nothing to check, so the row is
        # omitted entirely rather than shown as a warning.
        try:
            television = self.television_manager.configured()
            receiver = self.receiver_manager.configured()
            capabilities = self.output_signal.configured_capabilities(
                television_adapter=television,
                receiver_adapter=receiver,
            )
        except Exception:
            return self._check(
                "output_signal_capability",
                "Signal reporting",
                "warning",
                "StreamGaffer could not safely read the configured signal capabilities.",
                "Review the television and receiver selections in Setup.",
                report_detail=(
                    "Configured signal capabilities could not be read safely."
                ),
            )

        if not capabilities["any_available"]:
            return None

        picture = capabilities["picture"]
        audio = capabilities["audio"]
        parts = []

        if capabilities["picture_available"]:
            picture_facts = [
                label
                for available, label in (
                    (picture["resolution"], "resolution"),
                    (picture["refresh_rate"], "refresh rate"),
                    (picture["dynamic_range"], "HDR/Dolby Vision"),
                )
                if available
            ]
            parts.append("Television: " + " · ".join(picture_facts))

        if capabilities["audio_available"]:
            parts.append("Receiver: audio format")

        detail = " · ".join(parts)

        if capabilities["picture_available"] and capabilities[
            "audio_available"
        ]:
            summary = (
                "Your television and receiver can report the picture and "
                "audio signal they receive."
            )
        elif capabilities["picture_available"]:
            summary = (
                "Your television can report the picture signal it receives."
            )
        else:
            summary = (
                "Your receiver can report the audio format it receives."
            )

        return self._check(
            "output_signal_capability",
            "Signal reporting",
            "healthy",
            summary,
            "Results appear in Playback History after a completed playback session.",
            detail,
            (
                "Signal reporting is available; no source, device or "
                "address details are included."
            ),
        )

    def _spatial_audio_tools_check(self):

        # Only applies when Automatic spatial-audio switching is actually
        # turned on. Guided mode needs neither tool, so this check would
        # have nothing to say - omit the row entirely rather than show a
        # check that doesn't apply to this setup.
        try:
            automatic = self.spatial_audio_controller.mode() == "automatic"
        except Exception:
            return None

        if not automatic:
            return None

        if self.spatial_audio_controller.tools.available():
            return self._check(
                "spatial_audio_tools",
                "Automatic spatial-audio switching",
                "healthy",
                "The two helper tools Automatic mode needs are installed.",
                "No action is required.",
            )

        return self._check(
            "spatial_audio_tools",
            "Automatic spatial-audio switching",
            "warning",
            (
                "Automatic spatial-audio switching is turned on, but its "
                "helper tools are not installed."
            ),
            (
                "Install SoundVolumeView and SoundVolumeCommandLine (see "
                "Setup), or change spatial-audio switching to Guided."
            ),
        )

    @staticmethod
    def _is_orion_command(command_line):

        for part in command_line or []:

            filename = (
                str(part)
                .strip('"')
                .replace("/", "\\")
                .rsplit("\\", 1)[-1]
                .lower()
            )

            if filename in {
                "background.py",
                "background.exe",
                "main.py",
            }:

                return True

        return False

    def _instance_check(self):

        matches = []

        for process in self.process_iter(
            ["pid", "ppid", "name", "cmdline"]
        ):

            try:

                info = process.info

                if not self._is_orion_command(
                    info.get("cmdline")
                ):

                    continue

                matches.append(
                    (
                        int(info.get("pid")),
                        int(info.get("ppid") or 0),
                    )
                )

            except (
                KeyError,
                TypeError,
                ValueError,
                psutil.Error,
            ):

                continue

        process_ids = {
            process_id
            for process_id, _ in matches
        }

        root_instances = [
            process_id
            for process_id, parent_id in matches
            if parent_id not in process_ids
        ]

        if len(root_instances) > 1:

            return self._check(
                "single_instance",
                "StreamGaffer runtime",
                "action_required",
                "More than one StreamGaffer runtime appears to be running.",
                (
                    "Close the extra StreamGaffer instance, then restart "
                    "StreamGaffer once from its normal shortcut."
                ),
                f"StreamGaffer runtimes detected: {len(root_instances)}.",
            )

        if not root_instances:

            return self._check(
                "single_instance",
                "StreamGaffer runtime",
                "warning",
                "The web server is running, but its background process could not be confirmed.",
                (
                    "If playback monitoring is not working, "
                    "restart StreamGaffer from its normal shortcut."
                ),
            )

        return self._check(
            "single_instance",
            "StreamGaffer runtime",
            "healthy",
            "One StreamGaffer runtime is running.",
            "No action is required.",
        )

    def _stremio_check(self):

        if not self.stremio.is_running():

            try:

                installed = self.stremio.executable.is_file()

            except OSError:

                installed = False

            if installed:

                return self._check(
                    "stremio",
                    "AIOStreams detection",
                    "healthy",
                    "Stremio is installed and ready to be launched by StreamGaffer.",
                    "No action is required.",
                )

            return self._check(
                "stremio",
                "AIOStreams detection",
                "action_required",
                "StreamGaffer cannot find the Stremio application.",
                (
                    "Install Stremio in the current Windows "
                    "account, then restart StreamGaffer."
                ),
            )

        status = self.stremio.status()

        if status.get("ready"):

            return self._check(
                "stremio",
                "AIOStreams detection",
                "healthy",
                "AIOStreams playback detection is ready.",
                "No action is required.",
            )

        # Self-contained rather than reaching into StremioController's
        # own internals - deliberately not just status.get("ready")
        # alone above, since status() can report "restart_required"
        # distinctly from "no detection at all" and this check tells
        # the two apart with its own summary/guidance wording. Found
        # live 2026-10-02: this used to hardcode mpv directly, so
        # configuring MPC-HC/MPC-BE as Stremio's external player in
        # Setup still produced a false "mpv isn't running"
        # action-required warning here forever, even when the
        # configured player was genuinely running and reachable.
        player_name = self._stremio_external_player_name()
        controller = self._stremio_external_player_controller()

        if self._stremio_external_player_configured():

            try:
                reachable = bool(
                    controller is not None and controller.is_reachable()
                )
            except Exception:
                reachable = False

            if reachable:

                return self._check(
                    "stremio",
                    "AIOStreams detection",
                    "healthy",
                    (
                        "Stremio is open, and StreamGaffer is detecting "
                        f"its playback through {player_name}."
                    ),
                    "No action is required.",
                )

            # A warning, not "Action required": the player is simply closed
            # between films and starts with the next playback, so there is
            # nothing broken to fix (test PC, 6 October 2026).
            return self._check(
                "stremio",
                "AIOStreams detection",
                "warning",
                f"Stremio is open, but {player_name} isn't currently running.",
                (
                    "StreamGaffer detects Stremio's playback through "
                    f"{player_name}, but {player_name} isn't running "
                    "right now. Start or resume playback in Stremio to "
                    "restore detection."
                ),
            )

        return self._check(
            "stremio",
            "AIOStreams detection",
            "action_required",
            "Stremio is open without StreamGaffer playback detection.",
            (
                "StreamGaffer detects playback for the Stremio it "
                "opened with its own Launch button. If Stremio was "
                "opened another way, close it and launch it from "
                "StreamGaffer - or, to keep detecting either way, turn "
                "on External Player in Stremio's settings, set mpv as "
                "your Windows default for .m3u files, and enable mpv in "
                "Setup's player connections."
            ),
        )

    # Maps Setup's "Stremio's external player" choice onto the matching
    # entry in the separate playback-provider checklist (app/managers/
    # provider_manager.py's PROVIDERS keys) and the controller to check
    # reachability on - same mapping StremioController itself uses, kept
    # as its own small copy here rather than reaching into that class's
    # private internals, since self.stremio can be a test double that
    # only implements status()/is_running().
    _STREMIO_EXTERNAL_PLAYER_PROVIDER_NAMES = {
        "mpv": "mpv",
        "mpc-hc": "MPC-HC",
        "mpc-be": "MPC-BE",
        "vlc": "VLC",
    }

    def _stremio_configured_external_player(self):

        try:
            playback = (
                self.configuration.read("media").get("playback") or {}
            )
            configured = str(
                playback.get("stremio_external_player") or ""
            ).strip()
        except Exception:
            configured = ""

        return configured or "mpv"

    def _stremio_external_player_name(self):

        return self._STREMIO_EXTERNAL_PLAYER_PROVIDER_NAMES.get(
            self._stremio_configured_external_player(), "mpv"
        )

    def _stremio_external_player_controller(self):

        return {
            "mpv": self.mpv,
            "mpc-hc": self.mpc_hc,
            "mpc-be": self.mpc_be,
            "vlc": self.vlc,
        }.get(self._stremio_configured_external_player())

    def _stremio_external_player_configured(self):

        try:
            providers = self.configuration.read("providers").get(
                "providers", []
            )
        except Exception:
            return False

        return self._stremio_external_player_name() in providers

    def _potplayer_check(self):

        try:
            providers = self.configuration.read("providers").get(
                "providers", []
            )
        except Exception:
            return None

        if "PotPlayer" not in providers:
            return None

        status = self.potplayer.status()

        if status.get("ready"):
            return self._check(
                "potplayer",
                "PotPlayer monitoring",
                "healthy",
                "PotPlayer getter-only playback monitoring is ready.",
                "No action is required.",
            )

        message = str(status.get("message") or "").strip()
        summary = (
            message
            or "StreamGaffer cannot safely monitor PotPlayer."
        )
        return self._check(
            "potplayer",
            "PotPlayer monitoring",
            "action_required",
            summary,
            (
                "Open exactly one supported, non-elevated PotPlayer x64 "
                "instance in this Windows session, then refresh diagnostics."
            ),
        )

    def _connection_check(self):
        """Only present when something is wrong: Windows has reserved
        a port a player (or StreamGaffer's own phone connection) needs.
        Found live 2026-10-03 - before this, Richard's MPC-HC simply
        stopped being detected after a reboot and nothing said why."""

        problems = []

        for name, controller in self.player_connection_sources:
            try:
                # MPC-HC/MPC-BE say whether they are installed; Kodi
                # and VLC only matter once an address has been saved.
                applies = (
                    controller.is_installed
                    if hasattr(controller, "is_installed")
                    else controller.is_configured
                )

                if not applies():
                    continue

                problem = controller.port_problem()
            except Exception:
                continue

            if problem:
                problems.append(problem["message"])

        try:
            mobile = self.mobile_connection_problem()
        except Exception:
            mobile = None

        if mobile:
            problems.append(mobile)

        # Players StreamGaffer can repair itself - see
        # app/player_port_fix.py. Each becomes one button on the row.
        fixes = []

        for fix in self.player_port_fixes:
            try:
                if not fix.controller.is_installed():
                    continue

                plan = fix.plan()
            except Exception:
                continue

            if not plan:
                continue

            # A reserved port was already described by the loop above.
            if plan["kind"] != "reserved":
                problems.append(plan["message"])

            if plan["can_fix"]:
                fixes.append(
                    {"player_id": fix.player_id, "name": fix.name}
                )

        if not problems:
            return None

        check = self._check(
            "connections",
            "Player and phone connections",
            "action_required",
            " ".join(problems),
            (
                (
                    "Press the Fix button and StreamGaffer will sort "
                    "it out for you. Nothing is wrong with the "
                    "player or with StreamGaffer's own files."
                )
                if fixes
                else (
                    "After changing a player's number in both "
                    "places, close and reopen that player, then "
                    "refresh diagnostics. Nothing is wrong with the "
                    "player or with StreamGaffer's own files."
                )
            ),
        )
        check["fixes"] = fixes

        return check

    def _nuvio_version_check(self):
        """Only present when Nuvio is installed and StreamGaffer has not
        yet seen playback signals from that version. Detection is
        attempted for every installed version (there is no
        supported-version list any more), so this row is the on-screen
        note for a version that has not been seen to work yet - Richard's
        PC updating to Nuvio 0.1.27-alpha on 2026-10-03 and detection
        silently stopping is what this replaces."""

        if self.nuvio_controller is None:
            return None

        status = self.nuvio_controller.status()

        if not status.get("installed") or status.get(
            "telemetry_confirmed"
        ):
            return None

        version = status.get("version")

        return self._check(
            "nuvio_version",
            "Nuvio version",
            "warning",
            (
                (
                    f"Nuvio {version}: StreamGaffer is trying playback "
                    "detection, but has not seen playback signals from "
                    "this version yet, so cinema mode may not start for "
                    "Nuvio."
                    if version
                    else (
                        "StreamGaffer could not read which version of "
                        "Nuvio is installed, and has not seen playback "
                        "signals from it, so cinema mode may not start "
                        "for Nuvio."
                    )
                )
                + " Detection stays on, and Nuvio itself still works "
                "normally."
            ),
            (
                "Play something in Nuvio once - StreamGaffer confirms the "
                "version automatically the first time it sees playback "
                "signals. If cinema switching still does not start, "
                "update StreamGaffer and send the safe diagnostic report "
                "so this Nuvio version can be checked."
            ),
        )

    def _protection_check(self):
        """Whether Windows has been told to leave StreamGaffer's and
        the players' ports alone - see app/port_protection.py. The
        prevention for what _connection_check() reports after the
        fact."""

        if self.port_protection is None:
            return None

        status = self.port_protection.status()
        unprotected = status["unprotected"]

        if not unprotected:
            if not status["protected"]:
                return None

            return self._check(
                "connection_protection",
                "Connection protection",
                "healthy",
                (
                    "Windows has been told to leave the connections "
                    "StreamGaffer and your players use alone."
                ),
                "No action is required.",
            )

        names = [entry["name"] for entry in unprotected]
        listed = (
            names[0]
            if len(names) == 1
            else ", ".join(names[:-1]) + " and " + names[-1]
        )
        at_risk = status["at_risk"]

        check = self._check(
            "connection_protection",
            "Connection protection",
            "warning" if at_risk else "healthy",
            (
                (
                    "This PC runs software (such as Docker or WSL) "
                    "that lets Windows take over connections other "
                    "programs use, usually after a restart. "
                    if at_risk
                    else "Optional. "
                )
                + f"Not yet protected: {listed}."
                + (
                    " Protection will finish the next time "
                    "StreamGaffer starts."
                    if status["pending"]
                    else ""
                )
            ),
            (
                (
                    "Press Restart StreamGaffer. Windows will ask "
                    "for permission once more as it starts."
                )
                if status["pending"]
                else (
                    "Press Protect my connections. Windows will ask "
                    "for permission once."
                )
            ),
        )
        # Half done: only a restart is left, so that is the button.
        check["protect"] = not status["pending"]
        check["restart"] = bool(status["pending"])

        return check

    def protect_connections(self):

        if self.port_protection is None:
            return {
                "ok": False,
                "message": "Connection protection is not available.",
            }

        result = self.port_protection.protect()

        with self._cache_lock:
            self._cache = None

        return result

    def fix_player_connection(self, player_id):
        """Runs the one-click repair for one player and forgets the
        cached snapshot, so the page that follows shows the result."""

        for fix in self.player_port_fixes:
            if fix.player_id == player_id:
                result = fix.fix()

                with self._cache_lock:
                    self._cache = None

                return result

        return {
            "ok": False,
            "message": "StreamGaffer cannot fix that player itself.",
        }

    def _service_check(self, services):

        if services is None:

            if self.service_status is None:

                services = []

            else:

                services = self.service_status.get_all()

        total = len(services)
        healthy = sum(
            1
            for service in services
            if service.get("healthy")
        )

        if total == 0:

            return self._check(
                "services",
                "Configured services",
                "healthy",
                "Nothing is being monitored.",
                (
                    "Add a service from Operations when "
                    "StreamGaffer should watch one."
                ),
            )

        if healthy != total:

            return self._check(
                "services",
                "Configured services",
                "warning",
                f"{healthy} of {total} configured services are responding.",
                (
                    "Open the affected service pages and confirm "
                    "their containers are running."
                ),
            )

        return self._check(
            "services",
            "Configured services",
            "healthy",
            f"All {total} configured services are responding.",
            "No action is required.",
        )

    def cached_snapshot(self):
        # Read-only peek at the cache - never runs a fresh check, so
        # it's safe to call from a fast/synchronous request path. Lets
        # the homepage render the real Diagnostics status immediately
        # on most visits instead of a "Checking..." placeholder that
        # only lasts as long as the async poll takes to resolve.
        now = self.clock()

        with self._cache_lock:

            if (
                self._cache is not None
                and now - self._cached_at
                < self.CACHE_SECONDS
            ):

                return copy.deepcopy(self._cache)

        return None

    def run(self, services=None, force=False):

        now = self.clock()

        with self._cache_lock:

            if (
                not force
                and self._cache is not None
                and now - self._cached_at
                < self.CACHE_SECONDS
            ):

                return copy.deepcopy(self._cache)

        tasks = (
            (
                "configuration",
                "Configuration files",
                self._config_check,
            ),
            ("docker", "Docker engine", self._docker_check),
            (
                "ffprobe",
                "Playback analysis",
                self._ffprobe_check,
            ),
            ("display", "Display control", self._display_check),
            (
                "audio_output",
                "Windows audio output",
                self._audio_check,
            ),
            (
                "television",
                "Television monitor",
                self._television_check,
            ),
            (
                "output_signal_capability",
                "Signal reporting",
                self._output_signal_check,
            ),
            (
                "spatial_audio_tools",
                "Automatic spatial-audio switching",
                self._spatial_audio_tools_check,
            ),
            (
                "single_instance",
                "StreamGaffer runtime",
                self._instance_check,
            ),
            (
                "stremio",
                "AIOStreams detection",
                self._stremio_check,
            ),
            (
                "potplayer",
                "PotPlayer monitoring",
                self._potplayer_check,
            ),
            (
                "connections",
                "Player and phone connections",
                self._connection_check,
            ),
            (
                "connection_protection",
                "Connection protection",
                self._protection_check,
            ),
            (
                "nuvio_version",
                "Nuvio version",
                self._nuvio_version_check,
            ),
            (
                "services",
                "Configured services",
                lambda: self._service_check(services),
            ),
        )

        with ThreadPoolExecutor(
            max_workers=len(tasks)
        ) as executor:

            futures = [
                executor.submit(
                    self._safe_check,
                    check_id,
                    name,
                    function,
                )
                for check_id, name, function in tasks
            ]

            # A check that does not apply to this setup returns None and is
            # left out completely (no row, no count, no report line).
            checks = [
                check
                for check in (
                    future.result()
                    for future in futures
                )
                if check is not None
            ]

        counts = {
            status: sum(
                1
                for check in checks
                if check["status"] == status
            )
            for status in self.STATUS_LABELS
        }

        if counts["action_required"]:

            status = "action_required"

        elif counts["warning"]:

            status = "warning"

        else:

            status = "healthy"

        snapshot = {
            "status": status,
            "label": self.STATUS_LABELS[status],
            "generated_at": datetime.now(
                timezone.utc
            ).isoformat(),
            "counts": counts,
            "checks": checks,
        }

        with self._cache_lock:

            self._cache = copy.deepcopy(snapshot)
            self._cached_at = now

        return snapshot

    @staticmethod
    def _redact(text):

        return redact_report_text(text)

    def report(self, snapshot):

        lines = [
            "STREAMGAFFER SAFE DIAGNOSTIC REPORT",
            f"Version: {VERSION}",
            f"Generated: {snapshot['generated_at']}",
            f"Overall status: {snapshot['label']}",
            "",
            (
                "Privacy: configuration values, credentials, "
                "account names, host addresses, stream URLs, "
                "and playback history are excluded."
            ),
            "",
            "CHECKS",
        ]

        for check in snapshot["checks"]:

            lines.append(
                f"[{check['label'].upper()}] "
                f"{check['name']}: {check['summary']}"
            )

            report_detail = check.get("report_detail")

            if report_detail is None:

                report_detail = check.get("detail")

            if report_detail:

                lines.append(
                    f"  Detail: {report_detail}"
                )

            if check["status"] != "healthy":

                lines.append(
                    f"  Suggested action: {check['guidance']}"
                )

        return self._redact(
            "\n".join(lines) + "\n"
        )
