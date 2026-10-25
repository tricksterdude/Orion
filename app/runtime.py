import time
from queue import Empty, Queue
from threading import Event, Thread

from app.api.routes import (
    mpc_be_controller,
    mpv_controller,
    secure_settings_store,
    service_status,
)
from app.api.server import OrionAPIServer
from app.audio.guidance_status import audio_guidance_status
from app.audio.nuvio_keepalive import AudioKeepalive
from app.audio.spatial_control import SpatialAudioController
from app.cinema.engine import CinemaEngine
from app.cinema.session import CinemaSession
from app.cinema.state_monitor import cinema_state_monitor
from app.desktop_window import close_existing_window
from app.lifecycle import window_kept_through_restart
from app.display.adapter import DisplayAdapter
from app.display.restore import DisplayRestore
from app.display.selection import resolve_device_name
from app.display.switcher import DisplaySwitcher
from app.managers.provider_manager import ProviderManager
from app.media_manager import MediaManager
from app.media.session import MediaSession
from app.orion import OrionEngine
from app.playback.detector import PlaybackDetector
from app.playback.history import PlaybackHistory
from app.receivers.coordinator import ReceiverCoordinator
from app.recovery.manager import PlaybackRecoveryManager
from app.recovery_status import display_recovery_status
from app.service_health_notifier import ServiceHealthNotifier


class OrionRuntime:

    PLAYBACK_REQUEST_MAX_AGE = 60

    # How long to let the HDMI link settle after a refresh-rate switch
    # before nudging MPC-BE's audio (see _nudge_mpc_be_audio).
    AUDIO_NUDGE_SETTLE_SECONDS = 2.5

    def __init__(self, stop_requested=None):

        self.mpc_be_controller = mpc_be_controller
        self.mpv_controller = mpv_controller
        self.detector = PlaybackDetector()
        self.media_manager = MediaManager()

        selected_monitor_id = (
            self.media_manager.get_selected_monitor_id()
        )
        device_name = resolve_device_name(selected_monitor_id)
        # A monitor_id was saved but no longer resolves to exactly one
        # connected display (missing or ambiguous). Never fall back to
        # whatever Windows currently calls primary in that case — treat
        # the display as unavailable so playback proceeds without any
        # display switching, the same safe path already used when a
        # display can't be read for any other reason.
        display_target_unavailable = (
            bool(selected_monitor_id) and device_name is None
        )

        if display_target_unavailable:
            message = (
                "StreamGaffer could not find the display you selected in "
                "Setup (it may be disconnected or no longer unique). "
                "Display switching is paused until it's reconnected or "
                "a different one is chosen in Setup."
            )
            print(message)
            display_recovery_status.set(
                {
                    "status": "display_target_unavailable",
                    "message": message,
                }
            )

        self.restore = DisplayRestore(
            adapter=DisplayAdapter(
                device_name,
                unavailable=display_target_unavailable,
            ),
            switcher=DisplaySwitcher(
                device_name,
                unavailable=display_target_unavailable,
            ),
            desktop_refresh=(
                self.media_manager
                .get_desktop_refresh_rate()
            )
        )
        self.media = MediaSession()
        self.engine = OrionEngine(
            cinema=CinemaSession(
                engine=CinemaEngine(
                    adapter=DisplayAdapter(
                        device_name,
                        unavailable=display_target_unavailable,
                    ),
                    switcher=DisplaySwitcher(
                        device_name,
                        unavailable=display_target_unavailable,
                    ),
                )
            )
        )
        self.history = PlaybackHistory()
        self.spatial_audio = SpatialAudioController()
        self.nuvio_audio_keepalive = AudioKeepalive()
        self.receiver_coordinator = ReceiverCoordinator()
        self.state_monitor = cinema_state_monitor
        configure_healing = getattr(
            self.state_monitor,
            "configure_healing",
            None,
        )

        if callable(configure_healing):
            configure_healing(
                display_restore=self.restore,
                spatial_audio=self.spatial_audio,
                receiver_coordinator=self.receiver_coordinator,
            )

        configure_link_refresh = getattr(
            self.state_monitor,
            "configure_link_refresh",
            None,
        )

        if callable(configure_link_refresh):
            configure_link_refresh(
                self._nudge_after_manual_link_refresh
            )

        configure_display = getattr(
            self.state_monitor,
            "configure_display",
            None,
        )

        if callable(configure_display):
            configure_display(
                DisplayAdapter(
                    device_name,
                    unavailable=display_target_unavailable,
                )
            )

        self.display_checkpoint_ready = False
        self.player_managed_display = False
        self.restore_after_player_handover = False
        self.stop_requested = stop_requested or (lambda: False)

        # Watches the actual desktop mode (any connected display, not the
        # one selected in Setup - that one may be unavailable) whenever no
        # cinema session is active, so a change nothing here caused (a
        # dropped/renegotiated HDMI link, a driver quirk, anything outside
        # StreamGaffer) still leaves a timestamped trace instead of being
        # invisible. Playback-driven changes are already logged elsewhere
        # and are excluded by resetting the baseline around every session.
        self._idle_display_adapter = DisplayAdapter()
        self._idle_display_last_mode = None

        self.playback_requests = Queue()
        self.provider_stop_event = Event()
        self.pending_stop_deadline = None
        self.current_content_type = None
        self.last_request_received_at = None

        self.api = OrionAPIServer()

        self.dashboard_window_closer = close_existing_window
        self.service_health_notifier = ServiceHealthNotifier(
            service_status=service_status,
            secure_settings=secure_settings_store,
        )

        self.providers = ProviderManager(
            self.media,
            self.playback_received,
            self.playback_stopped_received,
        )

        self.playback_recovery = PlaybackRecoveryManager(
            self.has_pending_playback_recovery,
            self.next_playback_request,
            stop_requested=self.stop_requested,
        )

        self.media.subscribe(self.movie_selected)

    def playback_received(self, request):

        self.playback_requests.put(
            (time.monotonic(), request)
        )

    def playback_stopped_received(self):

        self.provider_stop_event.set()

    @staticmethod
    def _is_nuvio_request(request):

        source = str(
            getattr(request, "source", "") or ""
        )
        return source.startswith("Nuvio")

    def _nuvio_keepalive_enabled(self):

        enabled = getattr(
            getattr(self, "media_manager", None),
            "nuvio_audio_keepalive_enabled",
            None,
        )

        try:
            return callable(enabled) and enabled() is True
        except Exception:
            return False

    def _nuvio_keepalive_active(self):

        keepalive = getattr(
            self,
            "nuvio_audio_keepalive",
            None,
        )

        try:
            return bool(
                keepalive is not None
                and getattr(keepalive, "active", False)
            )
        except Exception:
            return False

    def _start_nuvio_keepalive(self, request):

        if (
            not self._is_nuvio_request(request)
            or not self._nuvio_keepalive_enabled()
        ):
            return False

        keepalive = getattr(
            self,
            "nuvio_audio_keepalive",
            None,
        )
        start = getattr(keepalive, "start", None)

        try:
            started = callable(start) and start() is True
            if started:
                self._nuvio_keepalive_audio_format = str(
                    getattr(request, "immersive_audio", None) or ""
                ).strip()
            return started
        except Exception:
            return False

    def _stop_nuvio_keepalive(self):

        keepalive = getattr(
            self,
            "nuvio_audio_keepalive",
            None,
        )
        stop = getattr(keepalive, "stop", None)

        try:
            stopped = not callable(stop) or stop() is True
            if stopped:
                self._nuvio_keepalive_audio_format = None
            return stopped
        except Exception:
            return False

    def _restart_nuvio_keepalive(self, request):

        if (
            not self._is_nuvio_request(request)
            or not self._nuvio_keepalive_enabled()
        ):
            self._stop_nuvio_keepalive()
            return False

        keepalive = getattr(
            self,
            "nuvio_audio_keepalive",
            None,
        )
        restart = getattr(keepalive, "restart", None)

        try:
            restarted = callable(restart) and restart() is True
            if restarted:
                self._nuvio_keepalive_audio_format = str(
                    getattr(request, "immersive_audio", None) or ""
                ).strip()
            return restarted
        except Exception:
            return False

    def next_playback_request(self):

        latest = None
        received_at_latest = None
        now = time.monotonic()

        try:

            while True:

                received_at, request = (
                    self.playback_requests.get_nowait()
                )

                if (
                    now - received_at
                    <= self.PLAYBACK_REQUEST_MAX_AGE
                ):

                    latest = request
                    received_at_latest = received_at

        except Empty:

            if latest is not None:
                self.last_request_received_at = received_at_latest
            return latest

    def _stop_grace_seconds(self):

        manager = getattr(self, "media_manager", None)
        if manager is not None:
            return manager.stop_grace_seconds(
                getattr(self, "current_content_type", None)
            )

        # Older test doubles may construct a runtime without its manager.
        from app.playback.grace import STOP_GRACE_FIELDS

        field = {
            "episode": "episode_stop_grace_seconds",
            "movie": "movie_stop_grace_seconds",
        }.get(
            getattr(self, "current_content_type", None),
            "unknown_stop_grace_seconds",
        )
        return STOP_GRACE_FIELDS[field][1]

    # Players that never go through Stremio. Stremio (or its background
    # service) exiting says nothing about a film playing in these, so it
    # must not start the stop countdown for them. Anything else - Stremio
    # itself, its stream providers and the external players it hands
    # films to (mpv, VLC, MPC) - keeps the old behaviour.
    STREMIO_INDEPENDENT_SOURCES = frozenset(
        {"plex", "jellyfin", "emby", "kodi"}
    )

    def _stremio_stop_applies(self):

        source = getattr(self, "session_source", None)

        return (
            str(source or "").strip().lower()
            not in self.STREMIO_INDEPENDENT_SOURCES
        )

    def _advance_playback(
        self,
        playback,
        provider_stopped,
        request,
        session_active,
        cinema_active,
        now,
    ):

        deadline = getattr(self, "pending_stop_deadline", None)
        request_received_at = getattr(
            self, "last_request_received_at", None
        )

        # A request that arrived after the deadline starts a fresh
        # session. One received before it retains all recovery points,
        # even if the one-second loop processes it a little later.
        if (
            session_active
            and deadline is not None
            and now >= deadline
            and (
                request is None
                or request_received_at is None
                or request_received_at > deadline
            )
        ):
            self.stop_playback_session()
            session_active = False
            cinema_active = False
            self.current_content_type = None
            self.session_source = None
            self.pending_stop_deadline = None
            deadline = None

        if request is not None:
            self.pending_stop_deadline = None
            self.session_source = getattr(request, "source", None)

            if not session_active:
                self.start_playback_session()
                session_active = True
                cinema_active = False

            if cinema_active:
                cinema_active = self.continue_cinema_session(request)
            else:
                cinema_active = self.begin_cinema_session(request)

            content_type = getattr(request, "content_type", None)
            self.current_content_type = (
                content_type
                if content_type in {"episode", "movie"}
                else None
            )
            return session_active, cinema_active

        if playback["started"] and deadline is not None:
            self.pending_stop_deadline = None
            return session_active, cinema_active

        if session_active and (
            (playback["stopped"] and self._stremio_stop_applies())
            or provider_stopped
        ):
            if deadline is None:
                deadline = now + self._stop_grace_seconds()
                self.pending_stop_deadline = deadline
                print(
                    "Playback stop reported; waiting "
                    f"{self._stop_grace_seconds()} seconds for a "
                    "resume or next title."
                )

        elif playback["started"] and not session_active:
            self.start_playback_session()
            session_active = True
            cinema_active = False

        if (
            session_active
            and deadline is not None
            and now >= deadline
        ):
            self.stop_playback_session()
            session_active = False
            cinema_active = False
            self.current_content_type = None
            self.session_source = None
            self.pending_stop_deadline = None

        return session_active, cinema_active

    def clear_playback_requests(self):

        try:

            while True:

                self.playback_requests.get_nowait()

        except Empty:

            return

    @staticmethod
    def _component_recovery_pending(
        component,
        method_name,
    ):

        checker = getattr(
            component,
            method_name,
            None,
        )

        if not callable(checker):

            return False

        try:

            return bool(checker())

        except Exception:

            return True

    def _record_history(self, method_name, *arguments):

        method = getattr(
            self.history,
            method_name,
            None,
        )

        if callable(method):

            try:

                method(*arguments)

            # Timeline recording must never interrupt playback or recovery.
            except Exception:

                return

    def _receiver_intent(self):

        coordinator = getattr(
            self,
            "receiver_coordinator",
            None,
        )
        intended_state = getattr(
            coordinator,
            "intended_state",
            None,
        )

        if not callable(intended_state):
            return None

        try:
            return intended_state()
        except Exception:
            return None

    def _start_state_monitoring(self):

        monitor = getattr(self, "state_monitor", None)
        begin = getattr(monitor, "begin", None)

        if callable(begin):
            try:
                begin(receiver=self._receiver_intent())
            except Exception:
                return

    def _update_state_monitoring(
        self,
        cinema=None,
        audio=None,
        handover=False,
        display_player_managed=None,
        display_player=None,
        display_fps=None,
    ):

        monitor = getattr(self, "state_monitor", None)
        update = getattr(monitor, "update_intent", None)

        if callable(update):
            try:
                intent = {
                    "cinema": cinema,
                    "audio": audio,
                    "handover": handover,
                }

                if isinstance(display_player_managed, bool):
                    intent["display_player_managed"] = (
                        display_player_managed
                    )
                if display_player_managed:
                    intent["display_player"] = display_player
                    intent["display_fps"] = display_fps

                update(**intent)
            except Exception:
                return

    def _stop_state_monitoring(self):

        monitor = getattr(self, "state_monitor", None)
        end = getattr(monitor, "end", None)

        if callable(end):
            try:
                end()
            except Exception:
                return

    def has_pending_playback_recovery(self):

        return any(
            (
                self._component_recovery_pending(
                    self.restore,
                    "has_saved_mode",
                ),
                self._component_recovery_pending(
                    self.spatial_audio,
                    "has_pending_recovery",
                ),
                self._component_recovery_pending(
                    self.receiver_coordinator,
                    "has_pending_recovery",
                ),
            )
        )

    @staticmethod
    def _player_manages_display_refresh(request):

        source = str(
            getattr(request, "source", None) or ""
        ).strip().casefold()
        managed = getattr(
            request,
            "display_refresh_managed",
            None,
        )

        # A provider may report a setting it read directly (Kodi's
        # "Adjust display refresh rate", live through JSON-RPC) or an
        # explicit user choice carried on the request (MPC-HC/madVR,
        # PotPlayer, or Emby's Display Control - Emby's own server API
        # exposes no live setting field, so its Setup choice stands in).
        # StreamGaffer stands aside only for a definite True, so an off
        # or unreadable setting never silently disables its normal
        # switching. Audio ownership remains a separate decision.
        return (
            source in {"kodi", "mpc-hc", "potplayer", "emby"}
            and managed is True
        )

    @staticmethod
    def _display_skip_reason(request):

        return (
            "emby_managed"
            if str(getattr(request, "source", "")).casefold() == "emby"
            else "player_managed"
        )

    def _release_display_to_player(self):

        release = getattr(
            self.restore,
            "release",
            None,
        )
        released = bool(
            callable(release)
            and release()
        )

        # Never perform an external display switch once the player has
        # claimed ownership, even if the local checkpoint could not be
        # discarded. A retained checkpoint remains available for cautious
        # cleanup instead of being silently lost.
        self.display_checkpoint_ready = False
        self.player_managed_display = True

        return released

    def _keep_desktop_checkpoint_for_player(self):

        # A handover from a StreamGaffer-managed title to a player-managed
        # one happens after StreamGaffer has already switched the display,
        # so its checkpoint holds the only copy of the real desktop mode.
        # The player takes over switching, but the checkpoint must survive
        # so the stop can still put the desktop back, rather than leaving
        # whatever mode the player found.
        self.player_managed_display = True
        self.restore_after_player_handover = True

    def start_playback_session(self):

        self.player_managed_display = False
        self.restore_after_player_handover = False
        self.engine.playback_started()

        print("✓ Playback started")
        print(
            "Waiting for playback metadata..."
        )

        self.display_checkpoint_ready = (
            self.restore.save()
        )

        if self.display_checkpoint_ready:

            print(
                "✓ Display recovery checkpoint saved"
            )

        else:

            print(
                "✗ Display recovery checkpoint could "
                "not be saved"
            )
            print(
                "Automatic display switching is "
                "disabled for this session."
            )

            display_recovery_status.set(
                {
                    "status": "failed",
                    "message": (
                        "StreamGaffer could not save a display "
                        "recovery checkpoint. Automatic "
                        "display switching is disabled "
                        "for this playback session."
                    ),
                }
            )

        self.history.start()
        self._record_history(
            "record_display_checkpoint",
            self.display_checkpoint_ready,
        )

        receiver_control = {
            "status": "observe",
            "changed": False,
            "actions": [],
            "message": "Automatic AVR coordination is unavailable.",
        }
        receiver_coordinator = getattr(
            self,
            "receiver_coordinator",
            None,
        )

        if receiver_coordinator is not None:

            receiver_control = receiver_coordinator.begin()

        if receiver_control["status"] == "prepared":

            actions = ", ".join(
                receiver_control.get("actions") or []
            )
            print(
                "✓ Receiver prepared"
                + (f": {actions}" if actions else "")
            )

        elif receiver_control["status"] == "failed":

            print("✗ Receiver preparation was skipped")
            print(receiver_control["message"])

        attach_receiver_control = getattr(
            self.history,
            "attach_receiver_control",
            None,
        )

        if attach_receiver_control is not None:

            attach_receiver_control(receiver_control)

        self._start_state_monitoring()

        return self.display_checkpoint_ready

    def resume_playback_session(self, request):

        print("✓ Active playback found during startup")
        print("Existing recovery checkpoints retained")

        self.engine.playback_started()
        self.history.start()

        retain_pending = getattr(
            self.restore,
            "retain_pending",
            None,
        )
        retained = (
            retain_pending()
            if callable(retain_pending)
            else {
                "status": "none",
                "message": None,
            }
        )
        self.display_checkpoint_ready = (
            retained.get("status") == "retained"
        )

        retained_status = retained.get("status")

        self._record_history(
            "record_startup_retry",
            retained_status != "failed",
        )

        if retained_status != "none":

            display_recovery_status.set(retained)

        receiver_control = {
            "status": "observe",
            "changed": False,
            "actions": [],
            "message": (
                "The active receiver state was left unchanged "
                "during startup recovery."
            ),
        }

        if self._component_recovery_pending(
            self.receiver_coordinator,
            "has_pending_recovery",
        ):

            receiver_control = (
                self.receiver_coordinator.begin(request)
            )

        attach_receiver_control = getattr(
            self.history,
            "attach_receiver_control",
            None,
        )

        if attach_receiver_control is not None:

            attach_receiver_control(
                receiver_control
            )

        audio_control = {
            "status": "retained",
            "changed": False,
            "message": (
                "The active Windows audio path was left "
                "unchanged during startup recovery."
            ),
        }

        if self._component_recovery_pending(
            self.spatial_audio,
            "has_pending_recovery",
        ):

            audio_control = (
                self.spatial_audio.transition(request)
            )

        self._start_state_monitoring()

        cinema_result = None

        player_managed_display = (
            self._player_manages_display_refresh(
                request
            )
        )

        if player_managed_display:
            self._release_display_to_player()

        if (
            request.fps is not None
            and self.display_checkpoint_ready
            and not player_managed_display
        ):

            print("✓ Playback metadata recovered")
            print(f"Source: {request.source}")
            print(
                "Using reported FPS: "
                f"{request.fps}"
            )

            cinema_result = self.engine.begin_cinema(
                request.fps
            )

            self._start_nuvio_keepalive(request)
            self._nudge_mpc_be_audio(request, cinema_result)

        elif retained_status == "failed":

            print(
                "✗ Active playback found, but the "
                "display recovery checkpoint is invalid"
            )
            print(retained.get("message"))

        elif player_managed_display:

            self._record_history(
                "record_display_skipped",
                self._display_skip_reason(request),
            )
            print(
                f"✓ {request.source or 'The player'} retained ownership "
                "of display refresh switching"
            )

        elif request.fps is None:

            print(
                "✗ Recovered playback metadata has "
                "no FPS value"
            )

        else:

            print(
                "✓ Playback rejoined without changing "
                "the display"
            )

        self.history.attach_metadata(
            request,
            cinema_result,
        )
        self._attach_audio_control(audio_control)
        self._update_state_monitoring(
            cinema=cinema_result,
            audio=audio_control,
            display_player_managed=(
                player_managed_display
            ),
            display_player=request.source,
            display_fps=request.fps,
        )

        if retained_status == "failed":

            print(
                "✗ StreamGaffer is monitoring active playback "
                "with display recovery requiring attention"
            )

        else:

            print("✓ StreamGaffer rejoined the active cinema session")
        print()

        return (
            cinema_result is not None
            or player_managed_display
        )

    def _same_film_with_chosen_format(self, request):

        if not audio_guidance_status.override_label():
            return False

        previous = getattr(self, "session_request", None)

        if previous is None:
            return False

        previous_name = str(
            getattr(previous, "filename", None) or ""
        ).strip()
        current_name = str(
            getattr(request, "filename", None) or ""
        ).strip()

        return bool(previous_name) and previous_name == current_name

    def _plain_track_in_same_film(self, request):

        previous = getattr(self, "session_request", None)

        if previous is None:
            return False

        previous_name = str(
            getattr(previous, "filename", None) or ""
        ).strip()
        current_name = str(
            getattr(request, "filename", None) or ""
        ).strip()

        if not previous_name or previous_name != current_name:
            return False

        return (
            str(getattr(previous, "audio_codec", None) or "")
            != str(getattr(request, "audio_codec", None) or "")
            or str(getattr(previous, "immersive_audio", None) or "")
            != str(getattr(request, "immersive_audio", None) or "")
        )

    def recover_display_if_needed(self):

        result = self._isolated_recovery(
            "Display",
            self.restore.recover_pending,
        )

        spatial_audio = getattr(
            self,
            "spatial_audio",
            None,
        )

        if spatial_audio is not None:

            audio_recovery = self._isolated_recovery(
                "Spatial-audio",
                spatial_audio.recover_pending,
            )

            if audio_recovery["status"] == "restored":

                audio_guidance_status.clear()
                print("✓ Interrupted spatial-audio session recovered")
                print(audio_recovery["message"])
                print()

            elif audio_recovery["status"] == "failed":

                audio_guidance_status.recovery_failed()
                print("✗ Spatial-audio recovery requires attention")
                print(audio_recovery["message"])
                print()

        receiver_coordinator = getattr(
            self,
            "receiver_coordinator",
            None,
        )

        if receiver_coordinator is not None:

            receiver_recovery = self._isolated_recovery(
                "Receiver",
                receiver_coordinator.recover_pending,
            )

            if receiver_recovery["status"] == "restored":

                print("✓ Interrupted AVR session recovered")
                print(receiver_recovery["message"])
                print()

            elif receiver_recovery["status"] == "failed":

                print("✗ AVR recovery requires attention")
                print(receiver_recovery["message"])
                print()

        display_recovery_status.set(result)
        self.display_checkpoint_ready = False

        if result["status"] == "restored":

            print(
                "✓ Interrupted display session "
                "recovered"
            )
            print(result["message"])
            print()

        elif result["status"] == "failed":

            print(
                "✗ Display recovery requires "
                "attention"
            )
            print(result["message"])
            print()

        return result

    def _watch_idle_display(self, session_active):

        if session_active:
            # A cinema session owns the display now - its own switch and
            # restore logging already covers this, and comparing against
            # a pre-session baseline would just misreport an intended
            # change as unexplained. Drop the baseline so it's rebuilt
            # fresh once idle again.
            self._idle_display_last_mode = None
            return

        try:
            mode = self._idle_display_adapter.current_mode()
        except Exception:
            return

        if mode is None:
            return

        if self._idle_display_last_mode is None:
            self._idle_display_last_mode = mode
            return

        if mode != self._idle_display_last_mode:

            previous = self._idle_display_last_mode

            print(
                "Desktop display mode changed with no active cinema "
                f"session: was {previous.width}x{previous.height} at "
                f"{previous.refresh} Hz, now {mode.width}x{mode.height} "
                f"at {mode.refresh} Hz."
            )

            self._idle_display_last_mode = mode

    def begin_cinema_session(self, request):

        audio_control = {
            "status": "guided",
            "changed": False,
            "message": "Automatic spatial-audio switching is unavailable.",
        }
        spatial_audio = getattr(
            self,
            "spatial_audio",
            None,
        )

        if spatial_audio is not None:

            audio_control = spatial_audio.begin(request)

        self.session_request = request

        if self._player_manages_display_refresh(request):

            released = self._release_display_to_player()
            self.history.attach_metadata(
                request,
            )
            self._attach_audio_control(audio_control)
            self._update_state_monitoring(
                audio=audio_control,
                display_player_managed=True,
                display_player=request.source,
                display_fps=request.fps,
            )
            self._record_history(
                "record_display_skipped",
                self._display_skip_reason(request),
            )

            if released:
                print(
                    f"✓ {request.source or 'The player'} owns display "
                    "refresh switching for this session"
                )
            else:
                print(
                    f"✗ {request.source or 'The player'} owns display "
                    "refresh switching, but the local "
                    "display checkpoint could not be released"
                )

            print()

            return True

        if request.fps is None:

            self.history.attach_metadata(
                request,
            )
            self._attach_audio_control(audio_control)
            self._update_state_monitoring(
                audio=audio_control,
            )
            self._record_history(
                "record_display_skipped",
                "missing_fps",
            )

            print(
                "✗ Playback metadata has "
                "no FPS value"
            )

            return False

        if not self.display_checkpoint_ready:

            self.history.attach_metadata(
                request,
            )
            self._attach_audio_control(audio_control)
            self._update_state_monitoring(
                audio=audio_control,
            )
            self._record_history(
                "record_display_skipped",
                "no_checkpoint",
            )

            print(
                "✗ Display switching skipped because "
                "no recovery checkpoint is available"
            )

            return False

        print(
            "✓ Playback metadata received"
        )
        print(
            f"Source: {request.source}"
        )
        print(
            f"Using reported FPS: "
            f"{request.fps}"
        )

        result = self.engine.begin_cinema(
            request.fps
        )

        self._start_nuvio_keepalive(request)
        self._nudge_mpc_be_audio(request, result)

        self.history.attach_metadata(
            request,
            result,
        )
        self._attach_audio_control(audio_control)
        self._update_state_monitoring(
            cinema=result,
            audio=audio_control,
        )

        print()

        return result["switched"]

    def _nudge_mpc_be_audio(self, request, result, after_link_refresh=False):
        # Found live 2026-10-05: with MPC-BE bitstreaming, the refresh-rate
        # switch at the start of a film drops the HDMI link and MPC-BE's
        # audio never comes back (heard briefly, then silence) until
        # something makes it reopen its output - a tap of fast-forward or
        # a track change. Nothing to do when the screen did not change
        # mode, so this only runs after a real switch.
        #
        # The same thing happens when the HDMI audio link is refreshed
        # for a track change made from the phone (found live 2026-10-10:
        # MPC-BE lost its sound after each phone audio-track switch, MPC-HC
        # kept it). That refresh happens without any screen switch, so it
        # asks for the nudge directly with after_link_refresh.
        if str(getattr(request, "source", "") or "") != "MPC-BE":
            return False

        if not after_link_refresh and (
            not result.get("switched")
            or result.get("current") == result.get("target")
        ):
            return False

        controller = getattr(self, "mpc_be_controller", None)
        restart = getattr(controller, "restart_audio_output", None)

        if not callable(restart):
            return False

        def nudge():
            time.sleep(self.AUDIO_NUDGE_SETTLE_SECONDS)

            try:
                outcome = restart()
            except Exception as error:
                outcome = {"ok": False, "message": str(error)}

            mark = "✓" if outcome.get("ok") else "✗"
            print(f"{mark} MPC-BE audio nudge: {outcome.get('message')}")

        Thread(target=nudge, daemon=True).start()
        return True

    def _nudge_after_manual_link_refresh(self):
        # The home page's format buttons bounce the HDMI link mid-film. As
        # after a film-start or phone track-change refresh, MPC-BE then
        # keeps a dead audio output until it reopens it (found live
        # 2026-10-25: sound only returned after tapping fast-forward).
        request = getattr(self, "session_request", None)

        if request is None:
            return False

        self._nudge_mpc_be_audio(
            request,
            {},
            after_link_refresh=True,
        )
        self._nudge_mpv_audio(request)

        return True

    def _nudge_mpv_audio(self, request):
        # Found live 2026-10-11: after an audio-track change in a film
        # Stremio plays through mpv, the sound can take 10 to 20 seconds
        # to start (mpv fetching the stream again). A one-second jump
        # forward and back makes it fetch at once; it does nothing for a
        # local file (see MpvController.nudge_audio).
        if str(getattr(request, "source", "") or "") != "mpv":
            return False

        controller = getattr(self, "mpv_controller", None)
        nudge = getattr(controller, "nudge_audio", None)

        if not callable(nudge):
            return False

        def run():
            time.sleep(self.AUDIO_NUDGE_SETTLE_SECONDS)

            try:
                sent = nudge()
            except Exception:
                sent = False

            if sent:
                print("✓ mpv audio nudge: jumped 1 s forward and back")

        Thread(target=run, daemon=True).start()
        return True

    def _attach_audio_control(self, result):

        attach = getattr(
            self.history,
            "attach_audio_control",
            None,
        )

        if attach is not None:

            attach(result)

    def continue_cinema_session(self, request):

        print("✓ Continuing directly to the next title")
        print("Display and recovery checkpoints retained")

        spatial_audio = getattr(
            self,
            "spatial_audio",
            None,
        )

        # Decide before the history hands over: finishing and restarting it
        # clears the status panel, which would forget the chosen format.
        keep_chosen_format = (
            spatial_audio is not None
            and self._same_film_with_chosen_format(request)
        )

        if keep_chosen_format:
            audio_guidance_status.carry_override()

        nuvio_request = self._is_nuvio_request(request)
        keepalive_ready = (
            nuvio_request
            and self._nuvio_keepalive_enabled()
            and self._nuvio_keepalive_active()
        )

        # A different audio requirement may reset the Windows endpoint. Let
        # that transition finish before opening a fresh silent stream.
        if keepalive_ready and (
            getattr(self, "_nuvio_keepalive_audio_format", None)
            != str(getattr(request, "immersive_audio", None) or "").strip()
        ):
            self._stop_nuvio_keepalive()
            keepalive_ready = False

        if not nuvio_request:
            self._stop_nuvio_keepalive()

        self.history.finish(
            None,
            continued=True,
        )
        self.history.start()

        attach_receiver_control = getattr(
            self.history,
            "attach_receiver_control",
            None,
        )

        if attach_receiver_control is not None:
            attach_receiver_control(
                {
                    "status": "retained",
                    "changed": False,
                    "actions": [],
                    "message": (
                        "The prepared receiver state was retained for "
                        "the next title."
                    ),
                }
            )

        audio_control = {
            "status": "guided",
            "changed": False,
            "message": "Automatic spatial-audio switching is unavailable.",
        }
        if keep_chosen_format:
            # The player blipped and the same film carried on after the user
            # picked a format on the panel: keep their choice, do not put
            # the file's own format back.
            audio_control = {
                "status": "retained",
                "changed": False,
                "message": (
                    "The audio format you chose for this film was kept."
                ),
            }
        elif spatial_audio is not None:
            transition = getattr(
                spatial_audio,
                "transition",
                None,
            )
            audio_control = (
                transition(
                    request,
                    release_plain=self._plain_track_in_same_film(
                        request
                    ),
                )
                if callable(transition)
                else spatial_audio.begin(request)
            )
        self.session_request = request

        cinema_result = None
        player_managed_display = (
            self._player_manages_display_refresh(
                request
            )
        )

        if player_managed_display:
            if self.display_checkpoint_ready:
                self._keep_desktop_checkpoint_for_player()
                print(
                    f"✓ {request.source or 'The player'} now owns display "
                    "switching; the desktop checkpoint is kept so stopping "
                    "still restores it"
                )
            else:
                self._release_display_to_player()
        elif getattr(self, "restore_after_player_handover", False):
            # Back to a title StreamGaffer manages: it takes the display
            # over again, with the same checkpoint still in place.
            self.player_managed_display = False
            self.restore_after_player_handover = False

        if (
            request.fps is not None
            and self.display_checkpoint_ready
            and not player_managed_display
        ):
            cinema_result = self.engine.begin_cinema(
                request.fps
            )
            self._nudge_mpc_be_audio(request, cinema_result)

            current = cinema_result.get("current")
            target = cinema_result.get("target")
            audio_format_changed = (
                audio_control.get("changed") is True
            )
            if (
                (nuvio_request or audio_format_changed)
                and current is not None
                and current == target
            ):
                reconnect = getattr(
                    self.restore,
                    "reconnect",
                    None,
                )

                use_keepalive = (
                    nuvio_request
                    and
                    keepalive_ready
                    and audio_control.get("status") != "failed"
                    and audio_control.get("changed") is not True
                )

                if use_keepalive:
                    cinema_result["audio_keepalive"] = True
                    print(
                        "✓ Nuvio audio kept active without changing the screen"
                    )
                elif callable(reconnect) and reconnect():
                    cinema_result["audio_reconnected"] = True
                    print("✓ HDMI audio link refreshed for the next title")
                    self._nudge_mpc_be_audio(
                        request,
                        cinema_result,
                        after_link_refresh=True,
                    )
                    self._nudge_mpv_audio(request)
                else:
                    cinema_result["audio_reconnected"] = False
                    print("✗ HDMI audio link could not be refreshed")

            if nuvio_request and self._nuvio_keepalive_enabled():
                if audio_control.get("changed") is True:
                    self._restart_nuvio_keepalive(request)
                elif not keepalive_ready:
                    self._start_nuvio_keepalive(request)

        self.history.attach_metadata(
            request,
            cinema_result,
        )
        self._attach_audio_control(audio_control)
        self._update_state_monitoring(
            cinema=cinema_result,
            audio=audio_control,
            handover=True,
            display_player_managed=(
                player_managed_display
            ),
            display_player=request.source,
            display_fps=request.fps,
        )

        if player_managed_display:

            self._record_history(
                "record_display_skipped",
                self._display_skip_reason(request),
            )

        elif request.fps is None:

            self._record_history(
                "record_display_skipped",
                "missing_fps",
            )

        elif not self.display_checkpoint_ready:

            self._record_history(
                "record_display_skipped",
                "no_checkpoint",
            )

        print("✓ Next-title metadata applied without restoring the desktop")
        print()

        return True

    def _close_dashboard_window(self):

        # The on-screen window belongs to a StreamGaffer that is going
        # away, so leaving it open shows a dead or stale dashboard. Every
        # stop, restart and exit ends here, except a restart from the
        # dashboard or the phone, which reloads the same window. Only a
        # runtime built by __init__ has a closer, so tests that build a
        # bare runtime can never close a real window.
        closer = getattr(self, "dashboard_window_closer", None)

        if closer is None or window_kept_through_restart():

            return False

        try:

            return bool(closer())

        except Exception:

            return False

    @staticmethod
    def _isolated_restore(label, action):

        # One component failing to restore must never stop the others
        # from being restored, or stop the session being recorded. A
        # failure counts as "not restored", so its recovery checkpoint
        # is kept for the next stop or startup.
        try:

            return action()

        except Exception as error:

            print(
                f"✗ {label} restoration raised "
                f"{type(error).__name__}: {error}"
            )

            return False

    @staticmethod
    def _isolated_recovery(label, action):

        try:

            return action()

        except Exception as error:

            return {
                "status": "failed",
                "message": (
                    f"{label} recovery raised "
                    f"{type(error).__name__}: {error}"
                ),
            }

    def stop_playback_session(self, reason="player"):

        print("✓ Playback stopped")
        self._stop_nuvio_keepalive()
        self._stop_state_monitoring()
        self._record_history(
            "record_playback_stopped",
            reason,
        )

        checkpoint_was_pending = (
            (
                not getattr(
                    self,
                    "player_managed_display",
                    False,
                )
                or getattr(
                    self,
                    "restore_after_player_handover",
                    False,
                )
            )
            and (
                self.display_checkpoint_ready
                or self._component_recovery_pending(
                    self.restore,
                    "has_saved_mode",
                )
            )
        )

        display_intentionally_retained = False

        restore_preference = getattr(
            getattr(self, "media_manager", None),
            "restore_desktop_enabled",
            None,
        )
        keep_display = (
            reason == "player"
            and callable(restore_preference)
            and restore_preference() is False
        )

        if checkpoint_was_pending and keep_display:
            # Release only after normal playback. If clearing the
            # checkpoint fails, restore instead so startup recovery
            # never mistakes an intentional retained mode for a crash.
            display_intentionally_retained = self._isolated_restore(
                "Display release",
                self.restore.release,
            )
            restored = (
                True if display_intentionally_retained
                else self._isolated_restore(
                    "Display",
                    self.restore.restore,
                )
            )
        elif checkpoint_was_pending:
            restored = self._isolated_restore(
                "Display",
                self.restore.restore,
            )
        else:
            restored = True

        self.display_checkpoint_ready = False
        self.player_managed_display = False
        self.restore_after_player_handover = False

        if display_intentionally_retained:
            self._record_history("attach_display_retained")
        else:
            self._record_history(
                "attach_display_restoration",
                restored,
                checkpoint_was_pending,
            )

        audio_restored = True
        spatial_audio = getattr(
            self,
            "spatial_audio",
            None,
        )

        if spatial_audio is not None:

            audio_restored = self._isolated_restore(
                "Windows spatial audio",
                spatial_audio.restore,
            )

        if not audio_restored:

            print(
                "✗ The previous Windows spatial-audio format could not be restored"
            )
            print(
                "The recovery checkpoint was retained for the next StreamGaffer startup."
            )

        receiver_restored = True
        receiver_coordinator = getattr(
            self,
            "receiver_coordinator",
            None,
        )

        if receiver_coordinator is not None:

            receiver_restored = self._isolated_restore(
                "Receiver",
                receiver_coordinator.restore,
            )

        if not receiver_restored:

            print(
                "✗ The previous receiver state could not be restored"
            )
            print(
                "The AVR recovery checkpoint was retained for the next StreamGaffer startup."
            )

        if display_intentionally_retained:

            print("✓ Playback display mode retained by Setup preference")

        elif restored and checkpoint_was_pending:

            print(
                "✓ Desktop display mode restored"
            )

        elif restored:

            print(
                "✓ Display remained unchanged; "
                "no restoration was required"
            )

        else:

            print(
                "✗ Display restoration failed"
            )

            display_recovery_status.set(
                {
                    "status": "failed",
                    "message": (
                        "StreamGaffer could not restore the "
                        "saved display mode after "
                        "playback. The recovery "
                        "checkpoint was retained and "
                        "StreamGaffer will retry at startup."
                    ),
                }
            )

        attach_audio_restoration = getattr(
            self.history,
            "attach_audio_restoration",
            None,
        )

        if attach_audio_restoration is not None:

            attach_audio_restoration(
                audio_restored
            )

        attach_receiver_restoration = getattr(
            self.history,
            "attach_receiver_restoration",
            None,
        )

        if attach_receiver_restoration is not None:

            attach_receiver_restoration(
                receiver_restored
            )

        self.history.finish(
            None if display_intentionally_retained else restored
        )
        self.engine.playback_stopped()

        self.clear_playback_requests()
        self.providers.reset()

    def movie_selected(self, context):

        print()
        print("=" * 60)
        print("MOVIE SELECTED")
        print("=" * 60)
        print()

        print("Title :", context.media.title)
        print("IMDb  :", context.media.imdb_id)

        context = self.engine.analyse(context)

        if context.metadata:

            print()
            print("=" * 60)
            print("METADATA")
            print("=" * 60)
            print()

            print(
                "TMDb   :",
                context.metadata.tmdb_id,
            )
            print(
                "Rating :",
                context.metadata.vote_average,
            )

        if context.technical:

            print()
            print("=" * 60)
            print("TECHNICAL")
            print("=" * 60)
            print()

            print(
                "FPS        :",
                context.technical.fps,
            )
            print(
                "Resolution :",
                context.technical.resolution,
            )
            print(
                "HDR        :",
                context.technical.hdr,
            )
            print(
                "Video      :",
                context.technical.video_codec,
            )
            print(
                "Audio      :",
                context.technical.audio_codec,
            )

    def run(self):

        print()
        print("=" * 60)
        print("                     ORION")
        print("=" * 60)
        print()

        Thread(
            target=self.api.start,
            daemon=True,
        ).start()

        # self.api is a real OrionAPIServer at runtime, but some tests
        # substitute a lighter stand-in without this method - fall back
        # to the safe, localhost-only default description rather than
        # assuming its shape.
        bind_host = (
            self.api._bind_host()
            if hasattr(self.api, "_bind_host")
            else "127.0.0.1"
        )
        print(
            "✓ StreamGaffer API listening on "
            f"http://{bind_host}:8765"
            + (
                " (reachable from other devices on this network)"
                if bind_host == "0.0.0.0"
                else ""
            )
        )
        print()

        self.providers.start()
        self.service_health_notifier.start()

        startup_recovery = (
            self.playback_recovery.recover()
        )

        session_active = False
        cinema_active = False

        if startup_recovery["status"] == "active":

            self.current_content_type = getattr(
                startup_recovery["request"], "content_type", None
            )
            cinema_active = self.resume_playback_session(
                startup_recovery["request"]
            )
            session_active = True

        else:

            self.recover_display_if_needed()

        print()
        print("Monitoring playback...")
        print()

        try:

            while not self.stop_requested():

                playback = self.detector.update()

                provider_stopped = (
                    self.provider_stop_event.is_set()
                )

                if provider_stopped:

                    self.provider_stop_event.clear()

                request = self.next_playback_request()
                session_active, cinema_active = self._advance_playback(
                    playback,
                    provider_stopped,
                    request,
                    session_active,
                    cinema_active,
                    time.monotonic(),
                )

                if session_active:

                    self.history.refresh_receiver()

                self._watch_idle_display(session_active)

                refresh_providers = getattr(
                    self.providers,
                    "refresh",
                    None,
                )

                if callable(refresh_providers):
                    refresh_providers(
                        session_active=session_active
                    )

                time.sleep(1)

        except KeyboardInterrupt:

            print()
            print("Stopping StreamGaffer...")

        else:

            print()
            print("Stopping StreamGaffer safely...")

        finally:

            self._close_dashboard_window()

            if session_active:

                self.stop_playback_session(
                    reason="shutdown"
                )

            self._stop_nuvio_keepalive()

            self.clear_playback_requests()
            self.providers.reset()
            self.providers.stop()
            self.service_health_notifier.stop()

            print("✓ StreamGaffer stopped")
