import threading
import time
from datetime import datetime, timezone

from app.audio.spatial_control import SpatialAudioController
from app.audio.windows_output import WindowsAudioOutput
from app.cinema.state_observers import (
    AudioStateObserver,
    DisplayStateObserver,
    ReceiverStateObserver,
    TelevisionStateObserver,
    component_state,
    display_mode,
    format_display_mode,
    format_receiver,
    normalise,
    normalise_guid,
    safe_text,
    spatial_name,
)
from app.display.adapter import DisplayAdapter
from app.display.controller import DisplayController
from app.local_configuration import local_configuration
from app.push_notifications import push_notifier as default_push_notifier
from app.receivers.manager import ReceiverManager
from app.secure_settings import SecureSettingsStore
from app.televisions.manager import TelevisionManager


class CinemaStateMonitor:

    INTERVAL_SECONDS = 5.0
    MISMATCH_OBSERVATIONS = 3
    MAX_ATTEMPTS = 2
    COOLDOWN_SECONDS = 30.0
    EMBY_MISMATCH_SECONDS = 12.0

    _component = staticmethod(component_state)
    _safe_text = staticmethod(safe_text)
    _mode = staticmethod(display_mode)
    _format_mode = staticmethod(format_display_mode)
    _normalise = staticmethod(normalise)
    _normalise_guid = staticmethod(normalise_guid)
    _spatial_name = staticmethod(spatial_name)
    _format_receiver = staticmethod(format_receiver)

    def __init__(
        self,
        display=None,
        audio_output=None,
        spatial_audio=None,
        receiver_manager=None,
        television_manager=None,
        interval=None,
        configuration=None,
        healing_enabled=None,
        display_restore=None,
        receiver_coordinator=None,
        clock=None,
        mismatch_observations=None,
        max_attempts=None,
        cooldown=None,
        push_notifier=None,
        secure_settings=None,
    ):

        self.display = display or DisplayAdapter()
        self.audio_output = audio_output or WindowsAudioOutput()
        self.spatial_audio = spatial_audio or SpatialAudioController()
        self.receiver_manager = receiver_manager or ReceiverManager()
        self.television_manager = television_manager or TelevisionManager()
        self._observers = {
            "display": DisplayStateObserver(self.display),
            "audio": AudioStateObserver(
                self.audio_output,
                self.spatial_audio,
            ),
            "receiver": ReceiverStateObserver(self.receiver_manager),
            "television": TelevisionStateObserver(
                self.television_manager,
            ),
        }
        self.interval = float(interval or self.INTERVAL_SECONDS)
        self.configuration = configuration or local_configuration
        self.healing_enabled = healing_enabled
        self.display_restore = display_restore
        # Called after refresh_hdmi_link bounces the link, so the runtime can
        # make a player (MPC-BE, mpv) reopen its audio output.
        self.link_refreshed_hook = None
        self.receiver_coordinator = receiver_coordinator
        self.clock = clock or time.monotonic
        self.mismatch_observations = int(
            mismatch_observations or self.MISMATCH_OBSERVATIONS
        )
        self.max_attempts = int(max_attempts or self.MAX_ATTEMPTS)
        self.cooldown = float(
            self.COOLDOWN_SECONDS if cooldown is None else cooldown
        )
        self.push_notifier = push_notifier or default_push_notifier
        self.secure_settings = secure_settings or SecureSettingsStore()
        self._lock = threading.RLock()
        self._generation = 0
        self._stop_event = None
        self._intent = self._empty_intent()
        self._healing_active = False
        self._healing_tracking = self._empty_healing_tracking()
        self._state = self._inactive_state()
        self._emby_mismatch_since = None
        self._mismatch_streaks = {}

    @staticmethod
    def _empty_healing_tracking():

        return {
            name: {
                "eligible": False,
                "signature": None,
                "observations": 0,
                "attempts": 0,
                "last_attempt": None,
                "status": "disabled",
                "message": "Bounded self-healing is disabled.",
            }
            for name in ("display", "audio", "receiver")
        }

    def configure_healing(
        self,
        display_restore=None,
        spatial_audio=None,
        receiver_coordinator=None,
    ):

        with self._lock:
            self.display_restore = display_restore
            if spatial_audio is not None:
                self.spatial_audio = spatial_audio
                self._observers["audio"].spatial_audio = spatial_audio
            self.receiver_coordinator = receiver_coordinator

    def configure_link_refresh(self, hook):

        with self._lock:
            self.link_refreshed_hook = hook

    def refresh_hdmi_link(self):
        """Bounces the HDMI link once, in the background, so the receiver
        re-reads the audio format Windows is now sending. Used after the
        home page's format buttons change Windows' Spatial sound mid-film;
        without it the receiver kept showing its old format (DSUR after an
        Atmos click, found 25 October 2026). Skipped when no film is being
        tracked or when the player owns the display, the same rule the
        film-start refresh follows. Returns True when a refresh was
        started."""

        with self._lock:
            restore = self.display_restore
            hook = self.link_refreshed_hook
            allowed = (
                self._state["active"]
                and not self._intent["display_player_managed"]
            )

        reconnect = getattr(restore, "reconnect", None)

        if not allowed or not callable(reconnect):
            return False

        def refresh():

            try:
                if reconnect():
                    print("✓ HDMI audio link refreshed after a format change")

                    if callable(hook):
                        try:
                            hook()
                        except Exception:
                            pass
                else:
                    print("✗ HDMI audio link could not be refreshed")
            except Exception:
                print("✗ HDMI audio link could not be refreshed")

        threading.Thread(
            target=refresh,
            daemon=True,
            name="orion-hdmi-link-refresh",
        ).start()

        return True

    def configure_display(self, display):

        with self._lock:
            self.display = display
            self._observers["display"] = DisplayStateObserver(self.display)

    def _configured_healing(self):

        if isinstance(self.healing_enabled, bool):
            return self.healing_enabled

        try:
            playback = self.configuration.read("media").get(
                "playback",
                {},
            )
            return playback.get("state_healing_enabled") is True
        except Exception:
            return False

    @staticmethod
    def _empty_intent():

        return {
            "display": None,
            "display_player_managed": False,
            "display_player": None,
            "display_fps": None,
            "audio_name": None,
            "audio_form_factor": None,
            "spatial_guid": None,
            "spatial_name": None,
            "receiver": None,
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
            "healing": {
                "enabled": False,
                "status": "disabled",
                "message": "Bounded self-healing is off by default.",
            },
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
                "television": cls._component(
                    "not_monitored", None, None, "No television monitor is configured."
                ),
            },
        }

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
        healing_active = self._configured_healing()

        with self._lock:
            if self._stop_event is not None:
                self._stop_event.set()

            self._generation += 1
            generation = self._generation
            self._stop_event = stop_event
            self._intent = intent
            self._emby_mismatch_since = None
            self._mismatch_streaks = {}
            self._healing_active = healing_active
            self._healing_tracking = self._empty_healing_tracking()

            for tracking in self._healing_tracking.values():
                if healing_active:
                    tracking["status"] = "watching"
                    tracking["message"] = (
                        "Waiting for a verified automatic session target."
                    )

            if isinstance(intent["receiver"], dict) and intent["receiver"]:
                self._healing_tracking["receiver"]["eligible"] = True
                self._healing_tracking["receiver"]["message"] = (
                    "Waiting for repeated AVR observations."
                )

            self._state = {
                "active": True,
                "status": "checking",
                "label": "Checking",
                "summary": "StreamGaffer is comparing the intended and observed cinema state.",
                "checked_at": None,
                "mismatch_count": 0,
                "healing": self._healing_summary(),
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
                    "television": self._component(
                        "checking",
                        None,
                        None,
                        "Waiting for read-only television status.",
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

    def update_intent(
        self,
        cinema=None,
        audio=None,
        handover=False,
        display_player_managed=None,
        display_player=None,
        display_fps=None,
    ):

        with self._lock:
            if not self._state["active"]:
                return self.get()

            if isinstance(cinema, dict):
                target = self._mode(cinema.get("target"))
                if (
                    target is not None
                    and cinema.get("switched") is True
                ):
                    changed = target != self._intent["display"]
                    self._intent["display"] = target
                    if changed:
                        self._arm_healing("display")

            if isinstance(display_player_managed, bool):
                self._intent["display_player_managed"] = (
                    display_player_managed
                )

                if display_player_managed:
                    self._intent["display"] = None
                    self._intent["display_player"] = display_player
                    self._intent["display_fps"] = display_fps
                    self._emby_mismatch_since = None
                    tracking = self._healing_tracking["display"]
                    tracking["eligible"] = False
                    tracking["signature"] = None
                    tracking["observations"] = 0

            if isinstance(audio, dict):
                if audio.get("status") == "restored":
                    # spatial_control.transition()'s own "release_plain"
                    # path: a real, successful action just put Windows
                    # audio back to its plain/non-spatial format for a
                    # plain track in the same title - there is no
                    # target_guid in this dict because there is no
                    # longer a spatial target at all, not because
                    # nothing changed. Found live 2026-10-01 from a real
                    # Emby session: a DTS target was set, the title then
                    # changed to a plain TrueHD track ("restored", no
                    # target_guid), and because this branch previously
                    # did nothing without a target_guid, the stale DTS
                    # target stayed expected for the rest of the
                    # session - a real false "audio didn't switch as
                    # expected" phone alert, not a transient blip.
                    # "retained" is deliberately left alone below (falls
                    # through to the no-target_guid case, which already
                    # does nothing) - it means the current format,
                    # spatial or not, continues unchanged, so the
                    # existing intent is still correct.
                    changed = self._intent["spatial_guid"] is not None
                    self._intent["spatial_guid"] = None
                    self._intent["spatial_name"] = None
                    if changed:
                        self._arm_healing("audio")
                else:
                    target_guid = self._normalise_guid(
                        audio.get("target_guid")
                    )
                    if target_guid:
                        changed = (
                            target_guid != self._intent["spatial_guid"]
                        )
                        self._intent["spatial_guid"] = target_guid
                        self._intent["spatial_name"] = self._spatial_name(
                            target_guid
                        )
                        if changed:
                            self._arm_healing("audio")

            if handover:
                for tracking in self._healing_tracking.values():
                    tracking["signature"] = None
                    tracking["observations"] = 0

    def _arm_healing(self, component):

        tracking = self._healing_tracking[component]
        tracking["eligible"] = True
        tracking["signature"] = None
        tracking["observations"] = 0
        if self._healing_active:
            tracking["status"] = "watching"
            tracking["message"] = (
                "Waiting for repeated observations before any correction."
            )

        return self.get()

    def end(self):

        with self._lock:
            self._generation += 1
            if self._stop_event is not None:
                self._stop_event.set()
            self._stop_event = None
            self._intent = self._empty_intent()
            self._emby_mismatch_since = None
            self._mismatch_streaks = {}
            self._healing_active = False
            self._healing_tracking = self._empty_healing_tracking()
            self._state = self._inactive_state()

        return self.get()

    def _run(self, generation, stop_event):

        while not stop_event.is_set():
            self.observe_once(generation=generation)
            stop_event.wait(self.interval)

    def _emby_mismatch_elapsed(self, generation, mismatched):

        with self._lock:
            if generation != self._generation or not self._state["active"]:
                return 0.0
            if not mismatched:
                self._emby_mismatch_since = None
                return 0.0
            now = self.clock()
            if self._emby_mismatch_since is None:
                self._emby_mismatch_since = now
            return max(0.0, now - self._emby_mismatch_since)

    def _observe_display(
        self,
        expected,
        player_managed=False,
        player=None,
        fps=None,
        generation=None,
    ):

        if player_managed:
            player = str(player or "").strip() or "Kodi"
            try:
                observed = self._mode(self.display.current_mode())
                observed_text = self._format_mode(observed)
            except Exception:
                if player == "Emby":
                    self._emby_mismatch_elapsed(generation, False)
                return self._component(
                    "unavailable",
                    f"{player}-managed",
                    None,
                    (
                        f"{player} owns refresh-rate switching, but the current "
                        "Windows display mode could not be observed safely."
                    ),
                )

            if observed is None:
                if player == "Emby":
                    self._emby_mismatch_elapsed(generation, False)
                return self._component(
                    "unavailable",
                    f"{player}-managed",
                    None,
                    "The current Windows display mode could not be observed safely.",
                )

            if player == "Emby":
                target = DisplayController().choose_refresh(fps)
                if target is None:
                    self._emby_mismatch_elapsed(generation, False)
                    return self._component(
                        "not_monitored",
                        "Emby-managed",
                        observed_text,
                        "This title has no usable frame rate for a Windows refresh comparison.",
                    )
                if target is not None and observed is not None:
                    if observed["refresh"] == target:
                        self._emby_mismatch_elapsed(generation, False)
                        return self._component(
                            "healthy",
                            f"Windows refresh {target} Hz",
                            observed_text,
                            "Windows is showing the expected refresh rate for this Emby title; the final HDMI signal is not independently measured.",
                        )
                    if self._emby_mismatch_elapsed(
                        generation, True
                    ) >= self.EMBY_MISMATCH_SECONDS:
                        return self._component(
                            "warning",
                            f"Windows refresh {target} Hz",
                            observed_text,
                            "Emby is selected for display switching, but Windows has not reached the expected refresh rate for this title. Check Display Control for this screen in the Emby app, or choose StreamGaffer in Setup.",
                        )
                    return self._component(
                        "checking",
                        f"Windows refresh {target} Hz",
                        observed_text,
                        "Waiting to see whether Emby's refresh mismatch persists.",
                    )

            return self._component(
                "healthy",
                f"{player}-managed",
                observed_text,
                (
                    f"{player} owns refresh-rate switching; StreamGaffer is "
                    "observing the current Windows mode without correcting it."
                ),
            )

        return self._observers["display"].observe(expected)

    def _observe_audio(self, intent):

        return self._observers["audio"].observe(intent)

    def _observe_receiver(self, expected):

        return self._observers["receiver"].observe(expected)

    def _observe_television(self):

        return self._observers["television"].observe()

    def _notify_if_receiver_disconnected(self, previous_status, new_status):

        # Only a real drop mid-session is worth waking someone up for -
        # not "not_monitored" (nothing was ever configured) and not a
        # mere mismatch persisting as unavailable on a later poll.
        if previous_status not in ("healthy", "mismatch"):
            return

        if new_status != "unavailable":
            return

        try:
            if (
                self.secure_settings.get(
                    SecureSettingsStore.MOBILE_NOTIFY_RECEIVER_DISCONNECT
                )
                == "off"
            ):
                return

            self.push_notifier.broadcast(
                "StreamGaffer",
                "The receiver disconnected during playback.",
                notification_type="receiver_disconnect",
            )
        except Exception:
            # A failed notification must never interrupt the actual
            # cinema-state observation this method is called from.
            pass

    _MISMATCH_COMPONENT_LABELS = {
        "display": "The display",
        "audio": "Audio",
        "receiver": "The receiver",
        "television": "The television",
    }

    def _notify_if_cinema_mismatch(self, new_components):

        # Found live 2026-10-02 from a real Jellyfin session: a single
        # poll's mismatch can be a transient snapshot of StreamGaffer's
        # own deliberate, expected action - specifically, the ~1-3
        # second HDMI reconnect flip this same code triggers after a
        # track/title change - rather than a genuine problem. The old
        # version here notified the moment any component was newly
        # "mismatch" on one poll, with no debounce at all, so a poll
        # that happened to land mid-reconnect produced a real but false
        # "display, audio didn't switch as expected" alert even though
        # everything was correct a couple of seconds later. Self-healing
        # already requires several consistent observations
        # (mismatch_observations) before attempting any actual
        # correction - this applies the same principle to notifications,
        # with a shorter bar (one confirming poll, not several) since
        # this only gates an alert, not a hardware action: a component
        # must be freshly mismatched for two consecutive polls in a row
        # before it's worth telling the user about, which reliably
        # rides through a transient reconnect dip while still catching
        # a real, persistent mismatch promptly.
        streaks = self._mismatch_streaks
        newly_confirmed = []

        for name, component in new_components.items():
            if component.get("status") == "mismatch":
                streak = streaks.get(name, 0) + 1
                streaks[name] = streak
                if streak == 2:
                    newly_confirmed.append(
                        self._MISMATCH_COMPONENT_LABELS.get(name, name)
                    )
            else:
                streaks.pop(name, None)

        if not newly_confirmed:
            return

        try:
            if (
                self.secure_settings.get(
                    SecureSettingsStore.MOBILE_NOTIFY_CINEMA_MISMATCH
                )
                == "off"
            ):
                return

            self.push_notifier.broadcast(
                "StreamGaffer",
                f"{', '.join(newly_confirmed)} didn't switch as "
                "expected during playback.",
                notification_type="cinema_mismatch",
            )
        except Exception:
            pass

    def _healing_summary(self):

        if not self._healing_active:
            return {
                "enabled": False,
                "status": "disabled",
                "message": "Bounded self-healing is off; observation remains active.",
            }

        statuses = {
            tracking["status"]
            for tracking in self._healing_tracking.values()
        }

        if "corrected" in statuses:
            status = "corrected"
            message = "A bounded correction was verified; observation continues."
        elif "limited" in statuses:
            status = "limited"
            message = "A correction reached its per-session retry limit."
        elif "manual" in statuses:
            status = "manual"
            message = "A likely manual choice is authoritative for this session."
        elif "unsupported" in statuses:
            status = "unsupported"
            message = "An unverified or unsupported target was left unchanged."
        elif "cooldown" in statuses:
            status = "cooldown"
            message = "A bounded correction is waiting for its cooldown."
        elif "watching" in statuses or "observation_failed" in statuses:
            status = "watching"
            message = "Corrections require repeated matching observations."
        else:
            status = "ready"
            message = "Verified targets are stable; later changes are preserved."

        return {
            "enabled": True,
            "status": status,
            "message": message,
        }

    @staticmethod
    def _healing_public(tracking):

        return {
            "status": tracking["status"],
            "attempts": tracking["attempts"],
            "observations": tracking["observations"],
            "message": tracking["message"],
        }

    def _attempt_correction(self, name, intent):

        if name == "display":
            controller = self.display_restore
            target = intent["display"]
        elif name == "audio":
            controller = self.spatial_audio
            target = intent["spatial_guid"]
        else:
            controller = self.receiver_coordinator
            target = intent["receiver"]

        action = getattr(controller, "heal_active_target", None)

        if not callable(action) or target is None:
            return {
                "status": "unsupported",
                "attempted": False,
                "message": (
                    "Correction was skipped because no verified control path "
                    "is available."
                ),
            }

        try:
            result = action(target)
        except Exception:
            result = None

        if not isinstance(result, dict) or result.get("status") not in {
            "corrected",
            "current",
            "failed",
            "manual",
            "unsupported",
        }:
            return {
                "status": "failed",
                "attempted": False,
                "message": "Correction stopped safely without a verified result.",
            }

        labels = {
            "display": "display",
            "audio": "Windows audio",
            "receiver": "AVR",
        }
        label = labels[name]
        messages = {
            "corrected": (
                f"StreamGaffer verified one bounded {label} correction."
            ),
            "current": (
                f"The verified {label} target already matches."
            ),
            "failed": (
                f"The bounded {label} correction was not verified."
            ),
            "manual": (
                f"The {label} change appears manual and was preserved."
            ),
            "unsupported": (
                f"The {label} target or control path is not verified for correction."
            ),
        }

        return {
            "status": result["status"],
            "attempted": result.get("attempted") is True,
            "message": messages[result["status"]],
        }

    def _apply_healing(self, components, intent, generation):

        with self._lock:

            if (
                not self._state["active"]
                or self._generation != generation
            ):
                return components

            for name, component in components.items():
                tracking = self._healing_tracking[name]
                status = component["status"]

                if name == "display" and intent["display_player_managed"]:
                    tracking["eligible"] = False
                    tracking["signature"] = None
                    tracking["observations"] = 0
                    tracking["status"] = "not_configured"
                    tracking["message"] = (
                        "The player-managed display is observed, not corrected."
                    )
                    component["healing"] = self._healing_public(tracking)
                    continue

                if not self._healing_active:
                    tracking["status"] = "disabled"
                    tracking["message"] = (
                        "Bounded self-healing is disabled."
                    )

                elif status == "healthy":
                    tracking["eligible"] = False
                    tracking["signature"] = None
                    tracking["observations"] = 0
                    tracking["status"] = "stable"
                    tracking["message"] = (
                        "The verified target is stable; later user changes "
                        "will be preserved."
                    )

                elif status in {"unavailable", "not_monitored"}:
                    tracking["signature"] = None
                    tracking["observations"] = 0
                    tracking["status"] = (
                        "observation_failed"
                        if status == "unavailable"
                        else "not_configured"
                    )
                    tracking["message"] = (
                        "No correction can run without a fresh safe observation."
                        if status == "unavailable"
                        else "No automatic target is configured for this component."
                    )

                elif tracking["attempts"] >= self.max_attempts:
                    tracking["eligible"] = False
                    tracking["status"] = "limited"
                    tracking["message"] = (
                        "The per-session correction limit was reached."
                    )

                elif not tracking["eligible"]:
                    if tracking["status"] not in {
                        "manual",
                        "unsupported",
                        "limited",
                    }:
                        tracking["status"] = "manual"
                        tracking["message"] = (
                            "The change occurred after the target was stable and "
                            "is treated as manual."
                        )

                else:
                    signature = (
                        component.get("expected"),
                        component.get("observed"),
                    )

                    if tracking["signature"] == signature:
                        tracking["observations"] += 1
                    else:
                        tracking["signature"] = signature
                        tracking["observations"] = 1

                    tracking["status"] = "watching"
                    tracking["message"] = (
                        "Waiting for repeated identical mismatch observations."
                    )

                    if (
                        tracking["observations"]
                        >= self.mismatch_observations
                    ):
                        now = self.clock()
                        last_attempt = tracking["last_attempt"]

                        if (
                            last_attempt is None
                            or now - last_attempt >= self.cooldown
                        ):
                            result = self._attempt_correction(name, intent)
                            outcome = result["status"]

                            if outcome in {"corrected", "failed"}:
                                tracking["attempts"] += 1
                                tracking["last_attempt"] = now
                                tracking["signature"] = None
                                tracking["observations"] = 0

                            tracking["status"] = outcome
                            tracking["message"] = result["message"]

                            if outcome in {"manual", "unsupported", "current"}:
                                tracking["eligible"] = False

                            if (
                                tracking["attempts"] >= self.max_attempts
                                and outcome == "failed"
                            ):
                                tracking["eligible"] = False
                                tracking["status"] = "limited"
                                tracking["message"] = (
                                    "The per-session correction limit was reached."
                                )
                        else:
                            tracking["status"] = "cooldown"
                            tracking["message"] = (
                                "The correction cooldown is active."
                            )

                component["healing"] = self._healing_public(tracking)

                if (
                    self._healing_active
                    and status == "mismatch"
                    and tracking["status"] != "watching"
                ):
                    component["message"] = tracking["message"]

            return components

    def observe_once(self, generation=None):

        with self._lock:
            current_generation = self._generation
            if not self._state["active"]:
                return self.get()
            if generation is not None and generation != current_generation:
                return self.get()
            previous_receiver_status = self._state["components"].get(
                "receiver", {}
            ).get("status")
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
            "display": self._observe_display(
                intent["display"],
                intent["display_player_managed"],
                intent["display_player"],
                intent["display_fps"],
                current_generation,
            ),
            "audio": self._observe_audio(intent),
            "receiver": self._observe_receiver(intent["receiver"]),
        }
        components = self._apply_healing(
            components,
            intent,
            current_generation,
        )
        components["television"] = self._observe_television()
        self._notify_if_receiver_disconnected(
            previous_receiver_status,
            components["receiver"]["status"],
        )
        self._notify_if_cinema_mismatch(components)
        mismatches = sum(
            component["status"] == "mismatch"
            for component in components.values()
        )
        unavailable = sum(
            component["status"] == "unavailable"
            for component in components.values()
        )
        warnings = sum(
            component["status"] == "warning"
            for component in components.values()
        )

        if mismatches:
            status = "mismatch"
            label = "Attention needed"
            prefix = (
                f"{mismatches} cinema component"
                + ("s differ" if mismatches != 1 else " differs")
                + " from StreamGaffer's active-session target. "
            )
            healing_statuses = {
                component["healing"]["status"]
                for component in components.values()
                if "healing" in component
            }

            if "corrected" in healing_statuses:
                summary = (
                    prefix
                    + "A bounded correction was verified; fresh observation is pending."
                )
            elif self._healing_active and "watching" in healing_statuses:
                summary = (
                    prefix
                    + "StreamGaffer is waiting for repeated observations before any correction."
                )
            else:
                summary = prefix + "No changes were made."
        elif warnings:
            status = "warning"
            label = "Check Emby display setting"
            summary = components["display"]["message"]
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
            summary = "Observed cinema state matches StreamGaffer's active-session intent."

        state = {
            "active": True,
            "status": status,
            "label": label,
            "summary": summary,
            "checked_at": datetime.now(timezone.utc).isoformat(timespec="seconds"),
            "mismatch_count": mismatches,
            "healing": self._healing_summary(),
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
                "healing": dict(self._state.get("healing") or {}),
                "components": {
                    name: {
                        **component,
                        "healing": dict(component.get("healing") or {}),
                    }
                    for name, component in self._state["components"].items()
                },
            }


cinema_state_monitor = CinemaStateMonitor()
