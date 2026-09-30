import json
import os
import threading
import time
from dataclasses import asdict
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4

from app.audio.guidance_status import audio_guidance_status
from app.audio.spatial_control import SpatialAudioController
from app.audio.spatial_processors import SpatialAudioProcessors
from app.audio.windows_output import WindowsAudioOutput
from app.media.title import friendly_media_title
from app.now_playing_status import now_playing_status
from app.output_signal import OutputSignalReadModel
from app.push_notifications import push_notifier as default_push_notifier
from app.receivers.manager import ReceiverManager
from app.secure_settings import SecureSettingsStore
from app.technical.video_signal import VideoSignalVerifier
from app.televisions.manager import TelevisionManager


class PlaybackHistory:

    MAX_ENTRIES = 15
    MAX_TIMELINE_EVENTS = 32
    RECEIVER_SETTLE_SECONDS = 3.0
    RECEIVER_REFRESH_SECONDS = 10.0

    def __init__(
        self,
        path="data/playback_history.jsonl",
        audio_output=None,
        spatial_processors=None,
        receiver_manager=None,
        guidance_status=None,
        video_signal=None,
        television_manager=None,
        output_signal=None,
        spatial_audio=None,
        push_notifier=None,
        secure_settings=None,
    ):

        self.path = Path(path)
        self.current = None
        self.started_monotonic = None
        self.audio_output = (
            audio_output or WindowsAudioOutput()
        )
        self.spatial_processors = (
            spatial_processors or SpatialAudioProcessors()
        )
        self.receiver_manager = (
            receiver_manager or ReceiverManager()
        )
        self.guidance_status = (
            guidance_status or audio_guidance_status
        )
        self.video_signal = (
            video_signal or VideoSignalVerifier()
        )
        self.television_manager = (
            television_manager or TelevisionManager()
        )
        self.output_signal = (
            output_signal or OutputSignalReadModel()
        )
        # Used only for its read-only guided_recommendation() lookup -
        # the actual switch/restore for Automatic mode is owned and
        # invoked separately, by the runtime.
        self.spatial_audio = (
            spatial_audio or SpatialAudioController()
        )
        self.push_notifier = push_notifier or default_push_notifier
        self.secure_settings = secure_settings or SecureSettingsStore()
        self._receiver_request = None
        self._receiver_attached_monotonic = None
        self._receiver_refreshed_monotonic = None
        self._receiver_settled = False
        self._display_restoration_recorded = False
        self._lock = threading.Lock()

    @staticmethod
    def timestamp():

        return datetime.now(
            timezone.utc
        ).isoformat(timespec="seconds")

    @staticmethod
    def display_mode(mode):

        if mode is None:

            return None

        return {
            "width": mode.width,
            "height": mode.height,
            "refresh": mode.refresh,
            "bits": mode.bits,
        }

    def _add_timeline_event(
        self,
        category,
        status,
        title,
        detail,
    ):

        if self.current is None:

            return

        elapsed = 0.0

        if self.started_monotonic is not None:

            elapsed = max(
                0.0,
                time.monotonic()
                - self.started_monotonic,
            )

        self.current["timeline"].append(
            {
                "at": self.timestamp(),
                "elapsed_seconds": round(elapsed, 1),
                "category": category,
                "status": status,
                "title": title,
                "detail": detail,
            }
        )
        self.current["timeline"] = self.current[
            "timeline"
        ][-self.MAX_TIMELINE_EVENTS:]

    def record_display_checkpoint(self, saved):

        if saved:

            self._add_timeline_event(
                "display",
                "success",
                "Display recovery point saved",
                (
                    "StreamGaffer saved the desktop display mode before "
                    "making any cinema change."
                ),
            )

        else:

            self._add_timeline_event(
                "display",
                "failed",
                "Display recovery point unavailable",
                (
                    "StreamGaffer could not safely save the desktop mode, "
                    "so automatic display changes are blocked."
                ),
            )

    def record_display_skipped(self, reason):

        details = {
            "missing_fps": (
                "The stream did not report a usable frame rate, so "
                "StreamGaffer left the display unchanged."
            ),
            "no_checkpoint": (
                "No safe display recovery point was available, so "
                "StreamGaffer left the display unchanged."
            ),
            "player_managed": (
                "Kodi retained ownership of its native refresh-rate "
                "switching, so StreamGaffer did not make a competing "
                "Windows display change."
            ),
            "emby_managed": (
                "Emby was selected to manage display switching, so "
                "StreamGaffer did not make a competing Windows display change."
            ),
        }

        self._add_timeline_event(
            "display",
            "skipped",
            "Display change skipped",
            details.get(
                reason,
                "StreamGaffer left the display unchanged for this playback.",
            ),
        )

    def record_startup_retry(self, retained):

        if retained:

            self._add_timeline_event(
                "retry",
                "success",
                "Active playback re-detected after restart",
                (
                    "StreamGaffer retained the recovery points still relevant "
                    "to playback instead of restoring mid-stream."
                ),
            )

        else:

            self._add_timeline_event(
                "retry",
                "failed",
                "Startup recovery point could not be retained",
                (
                    "StreamGaffer continued monitoring playback without a "
                    "safe automatic display change."
                ),
            )

    def record_handover(self):

        self._add_timeline_event(
            "handover",
            "success",
            "Recovery points retained for the next title",
            (
                "StreamGaffer kept the display, audio and AVR session active "
                "while playback moved directly to the next title."
            ),
        )

    def record_playback_stopped(self, reason="player"):

        if reason == "shutdown":

            title = "StreamGaffer stopped monitoring"
            detail = (
                "StreamGaffer shut down safely and began restoration; this does "
                "not claim that the player itself stopped."
            )

        else:

            title = "Playback ended"
            detail = "StreamGaffer detected that the active player had stopped."

        self._add_timeline_event(
            "playback",
            "info",
            title,
            detail,
        )

    def _record_playback_source(self, request):

        source = str(
            getattr(request, "source", "") or ""
        ).strip()

        if source == "Nuvio via AIOStreams":

            title = "Nuvio playback identified"
            detail = (
                "Nuvio is playing through the local “AIOStreams via "
                "StreamGaffer” bridge; StreamGaffer matched the selected stream."
            )

        elif source == "AIOStreams":

            title = "Stremio playback identified"
            detail = (
                "Stremio is playing through its own direct AIOStreams "
                "add-on; StreamGaffer is monitoring the selected stream."
            )

        else:

            title = "Playback details received"
            detail = (
                "StreamGaffer received media details from the active playback "
                "connection."
            )

        self._add_timeline_event(
            "playback",
            "success",
            title,
            detail,
        )

    @staticmethod
    def _refresh(mode):

        return getattr(mode, "refresh", None)

    def _record_display_result(self, result):

        current = result.get("current")
        target = result.get("target")
        current_refresh = self._refresh(current)
        target_refresh = self._refresh(target)

        if result.get("supported") is False:

            if result.get("reason") == "unsupported_fps":

                detail = (
                    "The stream frame rate was not close enough to a "
                    "supported native playback rate, so StreamGaffer left the "
                    "display unchanged rather than guessing."
                )

            elif result.get("reason") == "display_unavailable":

                detail = (
                    "StreamGaffer could not read the active Windows display mode, "
                    "so it left the display unchanged."
                )

            else:

                detail = (
                    "The requested refresh rate is not supported by the "
                    "active display."
                )

            self._add_timeline_event(
                "display",
                "skipped",
                "Display change skipped",
                detail,
            )

        elif (
            result.get("switch_verified") is False
            and not result.get("switched")
        ):

            self._add_timeline_event(
                "display",
                "failed",
                "Display change blocked",
                (
                    "Windows did not approve the requested display mode, "
                    "so StreamGaffer left the display unchanged."
                ),
            )

        elif current is not None and current == target:

            self._add_timeline_event(
                "display",
                "skipped",
                "Display already matched",
                (
                    "Windows was already using the best available "
                    "refresh rate for this stream."
                ),
            )

        elif result.get("switched"):

            detail = "StreamGaffer changed the display for this stream."

            if (
                current_refresh is not None
                and target_refresh is not None
            ):

                detail = (
                    f"StreamGaffer changed the display from {current_refresh} Hz "
                    f"to the stream's native {target_refresh} Hz rate."
                )

                if result.get("qms_candidate"):
                    detail += (
                        " Only the refresh rate was requested to change, "
                        "which is compatible with QMS when the full HDMI "
                        "chain supports it; StreamGaffer cannot verify that QMS "
                        "engaged."
                    )

            self._add_timeline_event(
                "display",
                "success",
                "Display changed for playback",
                detail,
            )

        else:

            self._add_timeline_event(
                "display",
                "failed",
                "Display change was not confirmed",
                (
                    "StreamGaffer could not confirm the requested display mode "
                    "and kept the recovery point available."
                ),
            )

        if result.get("audio_reconnected") is True:

            self._add_timeline_event(
                "audio",
                "success",
                "HDMI audio link refreshed",
                (
                    "StreamGaffer refreshed the display audio link during the "
                    "playback handover."
                ),
            )

        elif result.get("audio_keepalive") is True:

            self._add_timeline_event(
                "audio",
                "success",
                "Nuvio handover helper was active",
                (
                    "StreamGaffer's silent Windows sound helper was already "
                    "active, so it left the display unchanged during the "
                    "Nuvio handover. Audible sound still requires a real "
                    "playback check."
                ),
            )

        elif result.get("audio_reconnected") is False:

            self._add_timeline_event(
                "audio",
                "failed",
                "HDMI audio refresh was not confirmed",
                (
                    "StreamGaffer could not confirm the display audio refresh "
                    "during the playback handover."
                ),
            )

    def start(self):

        self.started_monotonic = time.monotonic()
        self.guidance_status.clear()
        self._receiver_request = None
        self._receiver_attached_monotonic = None
        self._receiver_refreshed_monotonic = None
        self._receiver_settled = False
        self._display_restoration_recorded = False

        self.current = {
            "session_id": str(uuid4()),
            "started_at": self.timestamp(),
            "ended_at": None,
            "duration_seconds": None,
            "playback": None,
            "video_signal": None,
            "television": None,
            "audio_output": None,
            "audio_processing": None,
            "audio_control": None,
            "audio_restored": None,
            "receiver": None,
            "output_signal": None,
            "guided_recommendation": None,
            "receiver_control": None,
            "receiver_restored": None,
            "cinema": None,
            "display_restored": None,
            "continued_to_next": False,
            "timeline": [],
        }

        self._add_timeline_event(
            "playback",
            "info",
            "Playback activity detected",
            "StreamGaffer began monitoring a supported local player.",
        )

    def attach_metadata(
        self,
        request,
        cinema_result=None,
    ):

        if self.current is None:

            self.start()

        self.current["playback"] = asdict(
            request
        )
        self._record_playback_source(request)

        # Best-effort only, for the mobile app's status endpoint - must
        # never interrupt playback history itself.
        try:
            title = getattr(request, "title", None)

            # Some providers (mpv, when it has no proper media title) fall
            # back to the raw filename as the title - dotted/underscored,
            # with resolution and codec tags still in it. Only clean that
            # up when the title actually is the filename; a real title is
            # left exactly as reported; friendly_media_title() always
            # re-cases its result, which would otherwise mangle an
            # already-good title's capitalisation.
            #
            # mpv itself never hands back the filename verbatim here - its
            # own media-title property strips the extension whenever a
            # file has no embedded title tag (confirmed live, 2026-09-28:
            # a real session showed title without ".mkv" and filename
            # with it, for the exact same file), so the filename's own
            # extension-stripped stem is checked too, not just an exact
            # byte match.
            #
            # MPC-HC's own request never matches either byte-for-byte
            # form: its title is the bare file name MPC-HC itself
            # reports ("Film.mkv"), while filename is the full path
            # ("C:\Media\Film.mkv") - confirmed live, 2026-09-28, "all
            # files" through MPC-HC showing raw/uncleaned. The path's
            # own bare name is checked too, so a title that's really
            # just "the file name, however that provider happened to
            # report it" is always recognised.
            filename = getattr(request, "filename", None)

            if title and filename and (
                title == filename
                or title == Path(filename).stem
                or title == Path(filename).name
            ):
                title = friendly_media_title(filename) or title

            # Only Atmos/DTS:X tracks are "immersive" - a plain track
            # (Dolby Digital, DTS-HD Master Audio, TrueHD, ...) is real
            # audio StreamGaffer already identified, not a gap, so the
            # mobile badge falls back to the plain codec label rather
            # than showing nothing.
            audio_format = getattr(
                request, "immersive_audio", None
            ) or getattr(request, "audio_codec", None)

            now_playing_status.set(
                title,
                resolution=getattr(request, "resolution", None),
                dynamic_range=getattr(request, "dynamic_range", None),
                immersive_audio=audio_format,
            )
        except Exception:
            pass

        # Recorded before the video-signal/television checks below, not
        # after: those can each take real time (a television status read
        # in particular can involve a live network round-trip), and this
        # timestamp anchors the receiver's settle window. Capturing it
        # late let a slow television check silently borrow from that
        # window - confirmed live (23 September 2026) to correlate with a
        # receiver audio-format switch not landing correctly.
        self._receiver_request = request
        self._receiver_attached_monotonic = time.monotonic()
        self._receiver_settled = False

        try:
            self.current["video_signal"] = (
                self.video_signal.assess(request)
            )

        # Source-signal assessment must never interrupt playback.
        except Exception:
            self.current["video_signal"] = None

        try:
            self.current["television"] = self.television_manager.observe()
        except Exception:
            self.current["television"] = {
                "available": False,
                "error": "Television status was not available.",
            }

        try:

            endpoint = self.audio_output.default_endpoint()
            self.current["audio_output"] = endpoint.as_dict()

        # Audio observation must never interrupt playback history.
        except Exception:

            self.current["audio_output"] = None

        try:

            self.current["audio_processing"] = (
                self.spatial_processors.recommendation(
                    getattr(
                        request,
                        "immersive_audio",
                        None,
                    )
                )
            )

        # Optional app detection must never interrupt playback.
        except Exception:

            self.current["audio_processing"] = None

        try:

            self.current["receiver"] = (
                self.receiver_manager.observe(request)
            )

        # Receiver monitoring is optional and must never delay recovery.
        except Exception:

            self.current["receiver"] = {
                "available": False,
                "error": "Receiver status was not available.",
            }

        try:

            self.current["guided_recommendation"] = (
                self.spatial_audio.guided_recommendation(request)
            )

        # A recommendation is a nicety; it must never interrupt playback.
        except Exception:

            self.current["guided_recommendation"] = None

        self._refresh_output_signal()

        self._receiver_refreshed_monotonic = time.monotonic()
        self._publish_audio_guidance(
            settled=self._receiver_settled
        )

        if cinema_result is None:

            self.current["cinema"] = None
            return

        self.current["cinema"] = {
            "current_mode": self.display_mode(
                cinema_result.get("current")
            ),
            "target_mode": self.display_mode(
                cinema_result.get("target")
            ),
            "supported": cinema_result.get(
                "supported"
            ),
            "switch_verified": cinema_result.get(
                "switch_verified"
            ),
            "switched": cinema_result.get(
                "switched"
            ),
            "audio_reconnected": cinema_result.get(
                "audio_reconnected"
            ),
            "audio_keepalive": cinema_result.get(
                "audio_keepalive"
            ),
            "native_rate": cinema_result.get(
                "native_rate"
            ),
            "refresh_only": cinema_result.get(
                "refresh_only"
            ),
            "qms_candidate": cinema_result.get(
                "qms_candidate"
            ),
            "reason": cinema_result.get("reason"),
        }
        self._record_display_result(cinema_result)

    def _refresh_output_signal(self):

        if self.current is None:
            return

        try:
            self.current["output_signal"] = (
                self.output_signal.from_session(self.current)
            )
        except Exception:
            self.current["output_signal"] = (
                OutputSignalReadModel.from_session({})
            )

    def attach_audio_control(self, result):

        if self.current is None:

            return

        self.current["audio_control"] = (
            dict(result)
            if isinstance(result, dict)
            else None
        )
        status = (
            str(result.get("status") or "")
            if isinstance(result, dict)
            else ""
        )

        if status == "switched":

            self._add_timeline_event(
                "audio",
                "success",
                "Windows spatial audio changed",
                (
                    "StreamGaffer selected the spatial-audio format required "
                    "by this stream."
                ),
            )

        elif status == "current":

            self._add_timeline_event(
                "audio",
                "skipped",
                "Audio format already matched",
                "No Windows spatial-audio change was needed.",
            )

        elif status == "retained":

            self._add_timeline_event(
                "handover",
                "success",
                "Audio path retained",
                (
                    "StreamGaffer kept the active Windows audio path through "
                    "the playback handover."
                ),
            )

        elif status == "not_required":

            self._add_timeline_event(
                "audio",
                "skipped",
                "Spatial-audio change not needed",
                (
                    "The stream did not require an immersive Windows "
                    "spatial-audio format."
                ),
            )

        elif status == "player_managed":

            self._add_timeline_event(
                "audio",
                "skipped",
                "Audio managed by Jellyfin's desktop player",
                (
                    "StreamGaffer left Windows spatial audio unchanged so the "
                    "player could keep its direct HDMI connection."
                ),
            )

        elif status == "kodi_passthrough":

            self._add_timeline_event(
                "audio",
                "skipped",
                "Audio passthrough managed by Kodi",
                (
                    "StreamGaffer left Windows spatial audio unchanged "
                    "while Kodi held its direct audio connection."
                ),
            )

        elif status == "kodi_audio_unknown":

            self._add_timeline_event(
                "audio",
                "skipped",
                "Kodi audio ownership was not confirmed",
                (
                    "StreamGaffer left Windows spatial audio unchanged "
                    "because Kodi's live passthrough state was unavailable."
                ),
            )

        elif status == "guided":

            self._add_timeline_event(
                "audio",
                "skipped",
                "Automatic audio change skipped",
                (
                    "Automatic spatial-audio switching is off; StreamGaffer "
                    "kept audio control read-only."
                ),
            )

        elif status == "failed":

            detail = (
                "StreamGaffer could not confirm the requested Windows "
                "spatial-audio format."
            )

            if result.get("restored"):

                detail += " The previous format was restored safely."

            self._add_timeline_event(
                "audio",
                "failed",
                "Spatial-audio change failed",
                detail,
            )

        self._publish_audio_guidance(
            settled=self._receiver_settled
        )

    def attach_audio_restoration(self, restored):

        if self.current is not None:

            self.current["audio_restored"] = bool(restored)

            changed = bool(
                (self.current.get("audio_control") or {}).get(
                    "changed"
                )
            )

            if not restored:

                self._add_timeline_event(
                    "restoration",
                    "failed",
                    "Audio restoration needs attention",
                    (
                        "StreamGaffer kept the audio recovery point and will "
                        "retry it after restart."
                    ),
                )

            elif changed:

                self._add_timeline_event(
                    "restoration",
                    "success",
                    "Previous audio format restored",
                    (
                        "StreamGaffer restored the Windows spatial-audio format "
                        "that was active before playback."
                    ),
                )

            else:

                self._add_timeline_event(
                    "restoration",
                    "skipped",
                    "Audio restoration not needed",
                    "StreamGaffer had not changed the Windows spatial-audio format.",
                )

    def attach_receiver_control(self, result):

        if self.current is not None:

            self.current["receiver_control"] = (
                dict(result)
                if isinstance(result, dict)
                else None
            )

            status = (
                str(result.get("status") or "")
                if isinstance(result, dict)
                else ""
            )
            changed = bool(
                result.get("changed")
                if isinstance(result, dict)
                else False
            )

            if status == "prepared" and changed:

                action_names = {
                    "power": "powering it on",
                    "input": "selecting the approved input",
                    "unmute": "unmuting it",
                }
                actions = [
                    action_names[action]
                    for action in result.get("actions") or []
                    if action in action_names
                ]
                detail = "StreamGaffer prepared the AVR for playback."

                if actions:

                    detail = (
                        "StreamGaffer prepared the AVR by "
                        + ", ".join(actions)
                        + "."
                    )

                self._add_timeline_event(
                    "avr",
                    "success",
                    "AVR prepared",
                    detail,
                )

            elif status in {"prepared", "current"}:

                self._add_timeline_event(
                    "avr",
                    "skipped",
                    "AVR already prepared",
                    "No AVR change was needed for this playback.",
                )

            elif status == "retained":

                self._add_timeline_event(
                    "handover",
                    "success",
                    "AVR state retained",
                    (
                        "StreamGaffer kept the prepared AVR state through the "
                        "playback handover."
                    ),
                )

            elif status == "observe":

                self._add_timeline_event(
                    "avr",
                    "skipped",
                    "Automatic AVR actions skipped",
                    (
                        "Automatic AVR coordination is off; StreamGaffer only "
                        "observed the receiver."
                    ),
                )

            elif status == "failed":

                self._add_timeline_event(
                    "avr",
                    "failed",
                    "AVR preparation failed",
                    (
                        "StreamGaffer could not confirm the requested AVR "
                        "actions; raw device errors were not saved."
                    ),
                )

    def attach_receiver_restoration(self, restored):

        if self.current is not None:

            self.current["receiver_restored"] = bool(restored)

            changed = bool(
                (self.current.get("receiver_control") or {}).get(
                    "changed"
                )
            )

            if not restored:

                self._add_timeline_event(
                    "restoration",
                    "failed",
                    "AVR restoration needs attention",
                    (
                        "StreamGaffer kept the AVR recovery point and will retry "
                        "it after restart."
                    ),
                )

            elif changed:

                self._add_timeline_event(
                    "restoration",
                    "success",
                    "Reversible AVR changes restored",
                    (
                        "StreamGaffer safely completed input or mute restoration; "
                        "an AVR powered on by StreamGaffer stays on."
                    ),
                )

            else:

                self._add_timeline_event(
                    "restoration",
                    "skipped",
                    "AVR restoration not needed",
                    "StreamGaffer had not made a reversible AVR change.",
                )

    def attach_display_retained(self):

        if self.current is None:
            return

        self._display_restoration_recorded = True
        self._add_timeline_event(
            "restoration",
            "skipped",
            "Playback display mode retained",
            (
                "Setup is configured to keep the playback display mode "
                "after a normal stop. The recovery point was cleared."
            ),
        )

    def attach_display_restoration(self, restored, required):

        if self.current is None:

            return

        self._display_restoration_recorded = True

        if not restored:

            self._add_timeline_event(
                "restoration",
                "failed",
                "Display restoration needs attention",
                (
                    "StreamGaffer kept the display recovery point and will retry "
                    "it after restart."
                ),
            )

        elif required:

            self._add_timeline_event(
                "restoration",
                "success",
                "Desktop display restored",
                (
                    "StreamGaffer restored the desktop display mode that was "
                    "active before playback."
                ),
            )

        else:

            self._add_timeline_event(
                "restoration",
                "skipped",
                "Display restoration not needed",
                "StreamGaffer had not changed the desktop display mode.",
            )

    def refresh_receiver(self):

        if (
            self.current is None
            or self._receiver_request is None
            or self._receiver_attached_monotonic is None
        ):

            return False

        now = time.monotonic()

        if (
            now - self._receiver_attached_monotonic
            < self.RECEIVER_SETTLE_SECONDS
        ):

            return False

        if (
            self._receiver_settled and
            self._receiver_refreshed_monotonic is not None
            and now - self._receiver_refreshed_monotonic
            < self.RECEIVER_REFRESH_SECONDS
        ):

            return False

        self._receiver_refreshed_monotonic = now

        try:

            observed = self.receiver_manager.observe(
                self._receiver_request
            )

        # Receiver monitoring remains optional and read-only.
        except Exception:

            return False

        if not observed:

            return False

        self.current["receiver"] = observed
        self._refresh_output_signal()
        self._receiver_settled = True
        self._publish_audio_guidance(
            settled=True
        )

        return True

    def _publish_audio_guidance(self, settled):

        if (
            self.current is None
            or self._receiver_request is None
        ):

            return

        try:

            self.guidance_status.update(
                self._receiver_request,
                audio_output=self.current.get(
                    "audio_output"
                ),
                processing=self.current.get(
                    "audio_processing"
                ),
                receiver=self.current.get("receiver"),
                control=self.current.get("audio_control"),
                settled=settled,
                session_id=self.current.get("session_id"),
                guided_recommendation=self.current.get(
                    "guided_recommendation"
                ),
            )

        # Live guidance must never interrupt playback.
        except Exception:

            return

    @staticmethod
    def _format_duration(seconds):

        if not seconds or seconds < 60:
            return "less than a minute"

        minutes = int(seconds // 60)
        hours, minutes = divmod(minutes, 60)

        if hours and minutes:
            return f"{hours}h {minutes}m"

        if hours:
            return f"{hours}h"

        return f"{minutes}m"

    def _notify_session_ended(self, title, duration_seconds):

        # Best-effort only, for the mobile app - a real stop was already
        # recorded above regardless of whether this succeeds.
        if not title:
            return

        try:
            fcm_token = self.secure_settings.get(
                SecureSettingsStore.MOBILE_PUSH_TOKEN
            )

            if not fcm_token:
                return

            if (
                self.secure_settings.get(
                    SecureSettingsStore.MOBILE_NOTIFY_SESSION_RECAP
                )
                == "off"
            ):
                return

            self.push_notifier.send(
                fcm_token,
                "StreamGaffer",
                (
                    f"You watched {title} - "
                    f"{self._format_duration(duration_seconds)}."
                ),
            )
        except Exception:
            pass

    def finish(self, restored, continued=False):

        if self.current is None:

            return False

        self.current["ended_at"] = self.timestamp()
        self.current["display_restored"] = restored
        self.current["continued_to_next"] = bool(continued)

        if continued:

            self.record_handover()

        elif not self._display_restoration_recorded:

            self.attach_display_restoration(
                restored,
                required=bool(
                    (self.current.get("cinema") or {}).get(
                        "switched"
                    )
                ),
            )

        if self.started_monotonic is not None:

            self.current["duration_seconds"] = round(
                time.monotonic()
                - self.started_monotonic,
                1,
            )

        audio_restored = self.current.get("audio_restored")
        saved = self._append(self.current)

        if not continued:
            self._notify_session_ended(
                (self.current.get("playback") or {}).get("title"),
                self.current.get("duration_seconds"),
            )

        try:
            now_playing_status.clear()
        except Exception:
            pass

        self.current = None
        self.started_monotonic = None
        self._receiver_request = None
        self._receiver_attached_monotonic = None
        self._receiver_refreshed_monotonic = None
        self._receiver_settled = False
        self._display_restoration_recorded = False
        if audio_restored is False:

            self.guidance_status.recovery_failed()

        else:

            self.guidance_status.clear()

        return saved

    def read(self, limit=MAX_ENTRIES):

        try:

            limit = int(limit)

        except (
            TypeError,
            ValueError,
        ):

            limit = self.MAX_ENTRIES

        if limit <= 0:

            return []

        limit = min(
            limit,
            self.MAX_ENTRIES,
        )

        if not self.path.exists():

            return []

        try:

            records = self._read_records()

        except OSError:

            return []

        return list(
            reversed(records[-limit:])
        )

    def _read_records(self):

        if not self.path.exists():

            return []

        lines = self.path.read_text(
            encoding="utf-8"
        ).splitlines()

        records = []

        for line in lines:

            try:

                record = json.loads(line)

            except (
                json.JSONDecodeError,
                TypeError,
            ):

                continue

            if isinstance(record, dict):

                records.append(record)

        return records

    def _write_records(self, records):

        self.path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )

        temporary_path = self.path.with_name(
            f"{self.path.name}.tmp"
        )

        with temporary_path.open(
            "w",
            encoding="utf-8",
        ) as history_file:

            for record in records:

                json.dump(
                    record,
                    history_file,
                    ensure_ascii=False,
                )

                history_file.write("\n")

        os.replace(
            temporary_path,
            self.path,
        )

    def delete(self, session_id):

        requested_id = str(
            session_id or ""
        ).strip()

        if not requested_id:

            return False

        with self._lock:

            try:

                records = self._read_records()

                remaining = [
                    record
                    for record in records
                    if str(
                        record.get("session_id")
                        or ""
                    )
                    != requested_id
                ]

                if len(remaining) == len(records):

                    return False

                self._write_records(
                    remaining[-self.MAX_ENTRIES:]
                )

                return True

            except OSError:

                return None

    def clear(self):

        with self._lock:

            try:

                records = self._read_records()

                if self.path.exists():

                    self.path.unlink()

                return len(records)

            except OSError:

                return None

    def _append(self, record):

        try:

            with self._lock:

                records = self._read_records()

                records.append(record)

                self._write_records(
                    records[-self.MAX_ENTRIES:]
                )

            return True

        except OSError as error:

            print()
            print(
                "✗ Playback history could not "
                "be saved:"
            )
            print(error)
            print()

            return False
