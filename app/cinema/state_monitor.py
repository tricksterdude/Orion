import threading
from datetime import datetime, timezone

from app.audio.spatial_control import SpatialAudioController
from app.audio.windows_output import WindowsAudioOutput
from app.display.adapter import DisplayAdapter
from app.receivers.manager import ReceiverManager


class CinemaStateMonitor:

    INTERVAL_SECONDS = 5.0

    def __init__(
        self,
        display=None,
        audio_output=None,
        spatial_audio=None,
        receiver_manager=None,
        interval=None,
    ):

        self.display = display or DisplayAdapter()
        self.audio_output = audio_output or WindowsAudioOutput()
        self.spatial_audio = spatial_audio or SpatialAudioController()
        self.receiver_manager = receiver_manager or ReceiverManager()
        self.interval = float(interval or self.INTERVAL_SECONDS)
        self._lock = threading.RLock()
        self._generation = 0
        self._stop_event = None
        self._intent = self._empty_intent()
        self._state = self._inactive_state()

    @staticmethod
    def _empty_intent():

        return {
            "display": None,
            "audio_name": None,
            "audio_form_factor": None,
            "spatial_guid": None,
            "spatial_name": None,
            "receiver": None,
        }

    @classmethod
    def _component(
        cls,
        status,
        expected,
        observed,
        message,
    ):

        return {
            "status": status,
            "expected": cls._safe_text(expected),
            "observed": cls._safe_text(observed),
            "message": message,
        }

    @classmethod
    def _inactive_state(cls):

        return {
            "active": False,
            "status": "inactive",
            "label": "Not monitoring",
            "summary": "Cinema state monitoring starts with active playback.",
            "checked_at": None,
            "mismatch_count": 0,
            "components": {
                "display": cls._component(
                    "not_monitored", None, None, "No active display target."
                ),
                "audio": cls._component(
                    "not_monitored", None, None, "No active Windows audio target."
                ),
                "receiver": cls._component(
                    "not_monitored", None, None, "No active AVR target."
                ),
            },
        }

    @staticmethod
    def _safe_text(value):

        if value is None:
            return None

        text = " ".join(str(value).split())
        return text[:160] or None

    @staticmethod
    def _mode(mode):

        if mode is None:
            return None

        try:
            return {
                "width": int(mode.width),
                "height": int(mode.height),
                "refresh": int(mode.refresh),
                "bits": int(mode.bits),
            }
        except (AttributeError, TypeError, ValueError):
            return None

    @staticmethod
    def _format_mode(mode):

        if not mode:
            return None

        return (
            f"{mode['width']}×{mode['height']} @ "
            f"{mode['refresh']} Hz"
        )

    @staticmethod
    def _normalise(value):

        return str(value or "").strip().casefold()

    @staticmethod
    def _normalise_guid(value):

        return str(value or "").strip().upper()

    @classmethod
    def _spatial_name(cls, guid):

        expected = cls._normalise_guid(guid)

        for name, known_guid in SpatialAudioController.FORMAT_GUIDS.items():
            if cls._normalise_guid(known_guid) == expected:
                return name

        return "Configured spatial audio" if expected else None

    def _baseline(self):

        intent = self._empty_intent()

        try:
            intent["display"] = self._mode(self.display.current_mode())
        except Exception:
            pass

        try:
            endpoint = self.audio_output.default_endpoint()
            intent["audio_name"] = self._safe_text(endpoint.name)
            intent["audio_form_factor"] = self._safe_text(
                endpoint.form_factor
            )
        except Exception:
            pass

        return intent

    def begin(self, receiver=None, background=True):

        intent = self._baseline()
        intent["receiver"] = (
            dict(receiver)
            if isinstance(receiver, dict)
            else None
        )
        stop_event = threading.Event()

        with self._lock:
            if self._stop_event is not None:
                self._stop_event.set()

            self._generation += 1
            generation = self._generation
            self._stop_event = stop_event
            self._intent = intent
            self._state = {
                "active": True,
                "status": "checking",
                "label": "Checking",
                "summary": "Orion is comparing the intended and observed cinema state.",
                "checked_at": None,
                "mismatch_count": 0,
                "components": {
                    "display": self._component(
                        "checking",
                        self._format_mode(intent["display"]),
                        None,
                        "Waiting for the current Windows display mode.",
                    ),
                    "audio": self._component(
                        "checking",
                        intent["audio_name"],
                        None,
                        "Waiting for the current Windows audio output.",
                    ),
                    "receiver": self._component(
                        "checking" if receiver is not None else "not_monitored",
                        self._format_receiver(receiver),
                        None,
                        (
                            "Waiting for the configured receiver."
                            if receiver is not None
                            else "No receiver is configured."
                        ),
                    ),
                },
            }

        if background:
            threading.Thread(
                target=self._run,
                args=(generation, stop_event),
                daemon=True,
                name="orion-cinema-state-monitor",
            ).start()

        return self.get()

    def update_intent(self, cinema=None, audio=None):

        with self._lock:
            if not self._state["active"]:
                return self.get()

            if isinstance(cinema, dict):
                target = self._mode(cinema.get("target"))
                if (
                    target is not None
                    and cinema.get("switched") is True
                ):
                    self._intent["display"] = target

            if isinstance(audio, dict):
                target_guid = self._normalise_guid(
                    audio.get("target_guid")
                )
                if target_guid:
                    self._intent["spatial_guid"] = target_guid
                    self._intent["spatial_name"] = self._spatial_name(
                        target_guid
                    )

        return self.get()

    def end(self):

        with self._lock:
            self._generation += 1
            if self._stop_event is not None:
                self._stop_event.set()
            self._stop_event = None
            self._intent = self._empty_intent()
            self._state = self._inactive_state()

        return self.get()

    def _run(self, generation, stop_event):

        while not stop_event.is_set():
            self.observe_once(generation=generation)
            stop_event.wait(self.interval)

    def _observe_display(self, expected):

        expected_text = self._format_mode(expected)

        try:
            observed = self._mode(self.display.current_mode())
        except Exception:
            observed = None

        if observed is None:
            return self._component(
                "unavailable",
                expected_text,
                None,
                "Orion could not safely read the current Windows display mode.",
            )

        observed_text = self._format_mode(observed)

        if expected is None:
            return self._component(
                "unavailable",
                None,
                observed_text,
                "No safe active-session display target was available.",
            )

        if observed != expected:
            return self._component(
                "mismatch",
                expected_text,
                observed_text,
                "The Windows display mode differs from Orion's active-session target.",
            )

        return self._component(
            "healthy",
            expected_text,
            observed_text,
            "The Windows display mode matches the active-session target.",
        )

    def _observe_audio(self, intent):

        expected_name = intent.get("audio_name")
        expected_spatial = intent.get("spatial_name")
        expected_parts = [part for part in (expected_name, expected_spatial) if part]
        expected_text = " · ".join(expected_parts) or None

        try:
            endpoint = self.audio_output.default_endpoint()
            observed_name = self._safe_text(endpoint.name)
            active = bool(endpoint.active)
        except Exception:
            return self._component(
                "unavailable",
                expected_text,
                None,
                "Orion could not safely read the default Windows audio output.",
            )

        observed_parts = [observed_name]
        spatial_matches = True
        spatial_unavailable = False

        if intent.get("spatial_guid"):
            try:
                spatial = self.spatial_audio.tools.default_multimedia_endpoint()
                observed_guid = self._normalise_guid(
                    spatial.get("spatial_guid")
                )
                observed_parts.append(self._spatial_name(observed_guid) or "Spatial audio off")
                spatial_matches = observed_guid == intent["spatial_guid"]
            except Exception:
                spatial_unavailable = True

        observed_text = " · ".join(part for part in observed_parts if part)

        if expected_name is None:
            return self._component(
                "unavailable",
                expected_text,
                observed_text,
                "No safe active-session Windows audio target was available.",
            )

        if spatial_unavailable:
            return self._component(
                "unavailable",
                expected_text,
                observed_text,
                "The audio output is available, but its intended spatial format could not be observed.",
            )

        if (
            not active
            or self._normalise(observed_name) != self._normalise(expected_name)
            or not spatial_matches
        ):
            return self._component(
                "mismatch",
                expected_text,
                observed_text,
                "The default Windows audio path differs from Orion's active-session target.",
            )

        return self._component(
            "healthy",
            expected_text,
            observed_text,
            "The default Windows audio path matches the active-session target.",
        )

    @classmethod
    def _format_receiver(cls, state):

        if not isinstance(state, dict):
            return None

        parts = []
        name = cls._safe_text(state.get("name"))
        if name:
            parts.append(name)
        if state.get("power"):
            parts.append(str(state["power"]).title())
        if state.get("selected_input"):
            parts.append("Input " + cls._safe_text(state["selected_input"]))
        if isinstance(state.get("muted"), bool):
            parts.append("Muted" if state["muted"] else "Unmuted")
        if state.get("sound_mode"):
            parts.append(cls._safe_text(state["sound_mode"]))
        return " · ".join(parts) or None

    def _observe_receiver(self, expected):

        if expected is None:
            return self._component(
                "not_monitored",
                None,
                None,
                "No receiver is configured.",
            )

        try:
            observed = self.receiver_manager.observe()
        except Exception:
            observed = None

        expected_text = self._format_receiver(expected)

        if not isinstance(observed, dict) or not observed.get("available"):
            return self._component(
                "unavailable",
                expected_text,
                None,
                "Orion could not safely read the configured receiver.",
            )

        safe_observed = {
            "name": observed.get("name"),
            "power": observed.get("power"),
            "selected_input": observed.get("selected_input"),
            "muted": observed.get("muted"),
            "sound_mode": observed.get("sound_mode"),
        }
        observed_text = self._format_receiver(safe_observed)
        mismatched = False

        for key in ("power", "selected_input"):
            if expected.get(key) is not None:
                mismatched = mismatched or (
                    self._normalise(observed.get(key))
                    != self._normalise(expected.get(key))
                )

        if isinstance(expected.get("muted"), bool):
            mismatched = mismatched or (
                observed.get("muted") is not expected["muted"]
            )

        if mismatched:
            return self._component(
                "mismatch",
                expected_text,
                observed_text,
                "The receiver differs from Orion's active-session target; Orion left it unchanged.",
            )

        if expected_text:
            message = "The receiver matches the active-session target."
        else:
            message = "The configured receiver is available in observe-only mode."

        return self._component(
            "healthy",
            expected_text,
            observed_text,
            message,
        )

    def observe_once(self, generation=None):

        with self._lock:
            current_generation = self._generation
            if not self._state["active"]:
                return self.get()
            if generation is not None and generation != current_generation:
                return self.get()
            intent = {
                **self._intent,
                "display": (
                    dict(self._intent["display"])
                    if self._intent["display"] is not None
                    else None
                ),
                "receiver": (
                    dict(self._intent["receiver"])
                    if self._intent["receiver"] is not None
                    else None
                ),
            }

        components = {
            "display": self._observe_display(intent["display"]),
            "audio": self._observe_audio(intent),
            "receiver": self._observe_receiver(intent["receiver"]),
        }
        mismatches = sum(
            component["status"] == "mismatch"
            for component in components.values()
        )
        unavailable = sum(
            component["status"] == "unavailable"
            for component in components.values()
        )

        if mismatches:
            status = "mismatch"
            label = "Attention needed"
            summary = (
                f"{mismatches} cinema component"
                + ("s differ" if mismatches != 1 else " differs")
                + " from Orion's active-session target. No changes were made."
            )
        elif unavailable:
            status = "unavailable"
            label = "Observation incomplete"
            summary = (
                "Some active cinema state could not be observed safely. "
                "Playback was left unchanged."
            )
        else:
            status = "healthy"
            label = "State matches"
            summary = "Observed cinema state matches Orion's active-session intent."

        state = {
            "active": True,
            "status": status,
            "label": label,
            "summary": summary,
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mismatch_count": mismatches,
            "components": components,
        }

        with self._lock:
            if (
                not self._state["active"]
                or self._generation != current_generation
            ):
                return self.get()
            self._state = state

        return self.get()

    def get(self):

        with self._lock:
            return {
                **self._state,
                "components": {
                    name: dict(component)
                    for name, component in self._state["components"].items()
                },
            }


cinema_state_monitor = CinemaStateMonitor()
