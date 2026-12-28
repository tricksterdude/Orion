import copy
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

from app.output_signal import OutputSignalReadModel
from app.recovery_status import display_recovery_status
from app.system_diagnostics import redact_report_text
from app.technical.video_signal import VideoSignalVerifier
from config.version import VERSION as APP_VERSION


class CinemaCheckupError(RuntimeError):
    pass


class CinemaCheckup:

    VERSION = 3
    STATUS_LABELS = {
        "healthy": "Ready",
        "warning": "Ready with notes",
        "action_required": "Needs attention",
    }
    CATEGORIES = {
        "configuration": "Foundation",
        "docker": "Foundation",
        "ffprobe": "Playback",
        "display": "Picture",
        "television": "Picture",
        "output_signal_capability": "Signal",
        "audio_output": "Audio",
        "single_instance": "Foundation",
        "stremio": "Playback",
        "services": "Services",
    }

    def __init__(
        self,
        diagnostics,
        setup_profile,
        display,
        display_recovery,
        spatial_audio,
        history,
        video_signal=None,
        output_signal=None,
        receiver_coordinator=None,
        nuvio=None,
        path="data/cinema_checkup.json",
    ):

        self.diagnostics = diagnostics
        self.setup_profile = setup_profile
        self.display = display
        self.display_recovery = display_recovery
        self.spatial_audio = spatial_audio
        self.history = history
        self.video_signal = (
            video_signal or VideoSignalVerifier()
        )
        self.output_signal = (
            output_signal or OutputSignalReadModel()
        )
        self.receiver_coordinator = receiver_coordinator
        self.nuvio = nuvio
        self.path = Path(path)
        self._lock = threading.Lock()

    @staticmethod
    def _check(
        identifier,
        category,
        name,
        status,
        summary,
        guidance,
        detail=None,
        acknowledgeable=True,
        report_detail=None,
        label=None,
    ):

        return {
            "id": identifier,
            "category": category,
            "name": name,
            "status": status,
            "label": label or CinemaCheckup.STATUS_LABELS[status],
            "summary": summary,
            "guidance": guidance,
            "detail": detail,
            "acknowledgeable": bool(acknowledgeable),
            "report_detail": report_detail,
        }

    def _profile_check(self, profile):

        if not self.setup_profile.completed():
            return self._check(
                "profile",
                "Foundation",
                "System setup",
                "warning",
                "The local system profile has not been confirmed yet.",
                "Open Setup, review the detected values, and confirm them once.",
            )

        return self._check(
            "profile",
            "Foundation",
            "System setup",
            "healthy",
            "The local system profile is confirmed.",
            "No action is required.",
            (
                f"{len(profile['providers'])} playback monitoring "
                "connection(s) and "
                f"{len(profile['services'])} service(s) are configured."
            ),
        )

    def _nuvio_check(self, profile):

        playback = profile.get("media", {}).get("playback", {})
        player = str(playback.get("player") or "")

        if "nuvio" not in player.casefold():
            return None

        if self.nuvio is None:
            return self._check(
                "nuvio",
                "Playback",
                "Nuvio Desktop",
                "action_required",
                "Nuvio Desktop detection is unavailable.",
                "Restart StreamGaffer and run Cinema Checkup again.",
            )

        try:
            status = self.nuvio.status()
        except Exception:
            status = {}

        if not status.get("installed"):
            return self._check(
                "nuvio",
                "Playback",
                "Nuvio Desktop",
                "action_required",
                "The selected Nuvio Desktop application was not found.",
                "Install Nuvio Desktop or select another playback app in Setup.",
            )

        if status.get("running") and not status.get(
            "playback_capture_active"
        ):
            return self._check(
                "nuvio",
                "Playback",
                "Nuvio Desktop",
                "action_required",
                (
                    "Nuvio Desktop is running without StreamGaffer's playback "
                    "detection."
                ),
                (
                    "Close Nuvio Desktop fully, then launch it again from "
                    "StreamGaffer's homepage or tray icon to restore automatic "
                    "cinema switching. This happens whenever Nuvio was "
                    "already open before StreamGaffer started or restarted."
                ),
            )

        version = status.get("version")
        detail = f"Installed version: {version}." if version else None

        if not status.get("telemetry_confirmed"):
            return self._check(
                "nuvio",
                "Playback",
                "Nuvio Desktop",
                "warning",
                (
                    "StreamGaffer has not seen playback signals from this "
                    "Nuvio version yet, so it cannot confirm automatic "
                    "cinema switching works with it."
                ),
                (
                    "Detection stays on - StreamGaffer tries every version. "
                    "Play something in Nuvio once and run Cinema Checkup "
                    "again; the first playback StreamGaffer sees confirms "
                    "this version automatically. If cinema switching still "
                    "does not start after that, update StreamGaffer."
                ),
                detail,
            )

        if status.get("running") and status.get(
            "playback_capture_active"
        ):
            return self._check(
                "nuvio",
                "Playback",
                "Nuvio Desktop",
                "healthy",
                (
                    "Nuvio Desktop is running with StreamGaffer's playback "
                    "detection active."
                ),
                "No action is required.",
                detail,
            )

        # Installed but not open is the normal resting state between films,
        # not something to act on, so it is plain Ready. The two real
        # problems (a version not seen to work yet, running without
        # detection) are handled above.
        return self._check(
            "nuvio",
            "Playback",
            "Nuvio Desktop",
            "healthy",
            "Nuvio Desktop is installed and can be launched by StreamGaffer.",
            "No action is required.",
            " ".join(
                part
                for part in (
                    detail,
                    (
                        "StreamGaffer starts playback detection when you "
                        "open Nuvio from its homepage or tray icon."
                    ),
                )
                if part
            ),
        )

    def _display_target_check(self):

        status = display_recovery_status.get()

        if status.get("status") == "display_target_unavailable":
            return self._check(
                "display_target",
                "Picture",
                "Configured display",
                "action_required",
                (
                    status.get("message")
                    or (
                        "StreamGaffer could not find the display "
                        "selected in Setup."
                    )
                ),
                (
                    "Open Setup, confirm the display is connected, "
                    "and reselect it (or choose a different one) so "
                    "StreamGaffer can manage it again. This also "
                    "explains a desktop mode stuck at a playback "
                    "refresh rate with nothing playing - StreamGaffer "
                    "can't restore it while its display target is lost."
                ),
            )

        return self._check(
            "display_target",
            "Picture",
            "Configured display",
            "healthy",
            (
                "The display selected in Setup is connected and "
                "StreamGaffer can manage it."
            ),
            "No action is required.",
        )

    def _baseline_check(self, profile):

        try:
            mode = self.display.current_mode()
        except Exception:
            mode = None

        if mode is None:
            return self._check(
                "desktop_baseline",
                "Picture",
                "Desktop restoration baseline",
                "action_required",
                "StreamGaffer could not read the current Windows display mode.",
                "Confirm the television is connected and restart StreamGaffer.",
            )

        display = profile["media"]["display"]
        expected_resolution = str(display["resolution"])
        current_resolution = f"{mode.width}x{mode.height}"
        expected_refresh = float(display["desktop_refresh_rate"])
        current_refresh = float(mode.refresh)
        matches = (
            current_resolution == expected_resolution
            and abs(current_refresh - expected_refresh) <= 1.0
        )
        detail = (
            f"Current: {current_resolution} at {mode.refresh} Hz. "
            f"Configured desktop: {expected_resolution} at "
            f"{display['desktop_refresh_rate']} Hz."
        )

        if not matches:
            return self._check(
                "desktop_baseline",
                "Picture",
                "Desktop restoration baseline",
                "warning",
                "The current display mode differs from StreamGaffer's desktop baseline.",
                (
                    "When no video is playing, confirm the normal desktop "
                    "mode in Setup before testing playback."
                ),
                detail,
            )

        return self._check(
            "desktop_baseline",
            "Picture",
            "Desktop restoration baseline",
            "healthy",
            "The current display matches StreamGaffer's restoration baseline.",
            "No action is required.",
            detail,
        )

    def _recovery_check(self, profile):

        display_error = False

        try:
            display_pending = bool(
                self.display_recovery.has_saved_mode()
            )
        except Exception:
            display_pending = False
            display_error = True

        audio_error = False

        try:
            audio = self.spatial_audio.status()
        except Exception:
            audio = {
                "mode": "unknown",
                "helpers_available": False,
                "checkpoint_pending": False,
            }
            audio_error = True

        receiver_error = False
        receiver = {
            "mode": "observe",
            "checkpoint_pending": False,
        }

        if self.receiver_coordinator is not None:

            try:

                receiver = self.receiver_coordinator.status()

            except Exception:

                receiver_error = True

        if display_error or audio_error or receiver_error:
            unavailable = []

            if display_error:
                unavailable.append("display recovery")

            if audio_error:
                unavailable.append("spatial-audio recovery")

            if receiver_error:
                unavailable.append("receiver recovery")

            return self._check(
                "recovery",
                "Safety",
                "Recovery checkpoints",
                "action_required",
                "StreamGaffer could not verify all recovery checkpoints.",
                "Restart StreamGaffer and run Cinema Checkup again.",
                "Unavailable: " + ", ".join(unavailable) + ".",
            )

        audio_pending = bool(
            audio.get("checkpoint_pending")
        )
        receiver_pending = bool(
            receiver.get("checkpoint_pending")
        )

        if display_pending or audio_pending or receiver_pending:
            pending = []

            if display_pending:
                pending.append("display")

            if audio_pending:
                pending.append("spatial audio")

            if receiver_pending:
                pending.append("receiver state")

            return self._check(
                "recovery",
                "Safety",
                "Recovery checkpoints",
                "action_required",
                "An unfinished cinema recovery checkpoint is present.",
                (
                    "Restart StreamGaffer and confirm the desktop and Windows "
                    "spatial format and receiver state are restored before playback."
                ),
                "Pending: " + ", ".join(pending) + ".",
            )

        spatial_mode = profile["media"]["audio"].get(
            "spatial_control",
            "guided",
        )

        if (
            spatial_mode == "automatic"
            and not audio.get("helpers_available")
        ):
            return self._check(
                "recovery",
                "Safety",
                "Recovery checkpoints",
                "action_required",
                "Automatic spatial audio is enabled but its helpers are unavailable.",
                (
                    "Install the configured SoundVolume helpers or change "
                    "spatial-audio switching to Guided in Setup."
                ),
            )

        return self._check(
            "recovery",
            "Safety",
            "Recovery checkpoints",
            "healthy",
            "No unfinished display, spatial-audio or receiver recovery is pending.",
            "No action is required.",
            (
                "Spatial audio: "
                + (
                    "automatic switching ready"
                    if spatial_mode == "automatic"
                    else "guided mode"
                )
                + "."
                + " Receiver coordination: "
                + (
                    "automatic"
                    if receiver.get("mode") == "automatic"
                    else "observe only"
                )
                + "."
            ),
        )

    def _playback_evidence_check(self):

        try:
            sessions = self.history.read(limit=1)
        except Exception:
            sessions = []

        if not sessions:
            # Nothing has been played yet. That is not a fault, so it is
            # shown as plain information and never lowers the headline.
            return self._check(
                "playback_evidence",
                "Playback",
                "Recent playback",
                "healthy",
                "No playback has been recorded yet.",
                "No action is required.",
                (
                    "Play and stop one title, then run Cinema Checkup again "
                    "to add its recovery, picture and audio results."
                ),
                label="Not yet",
            )

        session = sessions[0]
        playback = session.get("playback") or {}
        display_restored = session.get("display_restored")
        audio_restored = session.get("audio_restored")
        receiver_restored = session.get("receiver_restored")

        if (
            display_restored is not True
            or audio_restored is False
            or receiver_restored is False
        ):
            failed = [
                "display"
                if display_restored is not True
                else None,
                "spatial audio"
                if audio_restored is False
                else None,
                "receiver"
                if receiver_restored is False
                else None,
            ]
            failed = [item for item in failed if item]

            return self._check(
                "playback_evidence",
                "Safety",
                "Recent playback recovery",
                "action_required",
                "The most recent playback did not confirm full recovery.",
                (
                    "Restart StreamGaffer, restore the affected setting, and "
                    "review Playback History before trying another title."
                ),
                "Not confirmed: " + ", ".join(failed) + ".",
            )

        evidence = [
            str(playback.get("source") or "Unknown source"),
        ]

        if playback.get("fps") is not None:
            evidence.append(f"{playback['fps']} fps")

        audio = (
            playback.get("audio_profile")
            or playback.get("audio_codec")
        )

        if audio:
            evidence.append(str(audio))

        return self._check(
            "playback_evidence",
            "Safety",
            "Recent playback recovery",
            "healthy",
            "The most recent playback completed with recovery confirmed.",
            "No action is required.",
            " · ".join(evidence),
        )

    def _picture_signal_check(self, profile):

        try:
            sessions = self.history.read(limit=1)
        except Exception:
            sessions = []

        if not sessions:
            # The "Recent playback" entry already explains that nothing has
            # been played yet.
            return None

        session = sessions[0]
        playback = session.get("playback") or {}
        assessment = self.video_signal.assess(
            playback,
            display_hdr_capable=profile[
                "media"
            ]["display"]["hdr"],
        )

        status = assessment.get("status", "warning")

        if status not in self.STATUS_LABELS:
            status = "warning"

        detail = [
            str(
                assessment.get("dynamic_range")
                or "Unknown signal"
            )
        ]

        if assessment.get("detail"):
            detail.append(str(assessment["detail"]))

        return self._check(
            "picture_signal",
            "Picture",
            "Recent picture signal",
            status,
            str(
                assessment.get("summary")
                or "The recent source signal could not be assessed."
            ),
            str(
                assessment.get("guidance")
                or "Review Playback History for the source details."
            ),
            " · ".join(detail),
        )

    def _audio_signal_check(self):

        try:
            sessions = self.history.read(limit=1)
        except Exception:
            sessions = []

        if not sessions:
            return None

        session = sessions[0]
        playback = session.get("playback") or {}
        output = session.get("audio_output") or {}
        receiver = session.get("receiver") or {}
        audio = (
            playback.get("audio_profile")
            or playback.get("audio_codec")
        )
        immersive = playback.get("immersive_audio")
        receiver_mode = receiver.get("sound_mode")
        match_quality = receiver.get(
            "listening_mode_match_quality"
        )
        matches = receiver.get(
            "listening_mode_matches_source"
        )
        details = []
        report_details = []

        if audio:
            details.append(str(audio))
            report_details.append(str(audio))

        if output.get("name"):
            details.append(str(output["name"]))

        if receiver_mode:
            details.append("Receiver: " + str(receiver_mode))
            report_details.append(
                "Receiver: " + str(receiver_mode)
            )

        if not audio:
            status = "warning"
            summary = "The recent source audio format was not identified."
            guidance = (
                "This does not block playback. Review another title if "
                "an audio format should have been detected."
            )
        elif immersive and (
            matches is True
            or match_quality in {"exact", "compatible"}
        ):
            status = "healthy"
            summary = (
                "The source audio and the receiver's listening mode agree."
            )
            guidance = "No action is required."
        elif immersive and matches is False:
            status = "warning"
            summary = (
                "The receiver's listening mode differs from the immersive "
                "source audio."
            )
            guidance = (
                "Check the receiver's listening mode, or review Playback "
                "History for this session."
            )
        elif not output.get("name"):
            status = "warning"
            summary = (
                "The source audio was identified, but Windows output was "
                "not observed."
            )
            guidance = "Confirm the default Windows audio output."
        elif immersive:
            status = "healthy"
            summary = (
                "The immersive source audio was identified and the Windows "
                "audio output was observed."
            )
            guidance = "No action is required."
        else:
            status = "healthy"
            summary = (
                "The recent source audio and Windows audio output were "
                "observed."
            )
            guidance = "No action is required."

        return self._check(
            "audio_signal",
            "Audio",
            "Recent audio path",
            status,
            summary,
            guidance,
            " · ".join(details) or None,
            report_detail=" · ".join(report_details) or None,
        )

    def _output_signal_check(self):

        # Signal reporting exists only when the television or receiver the
        # user configured declares that it can report the signal it
        # receives. With equipment that cannot (or before any playback) there
        # is nothing to say, so no row is produced at all.
        try:
            sessions = self.history.read(limit=1)
        except Exception:
            sessions = []

        if not sessions:
            return None

        observation = self.output_signal.from_session(sessions[0])
        components = [
            (name, observation[key])
            for name, key in (("Picture", "picture"), ("Audio", "audio"))
            if observation[key].get("capable")
        ]

        if not components:
            return None

        outcomes = {
            "verified": "verified",
            "ambiguous": "unclear",
            "unavailable": "not read this time",
        }
        detail = " · ".join(
            f"{name}: {outcomes[component['status']]}"
            for name, component in components
        )
        statuses = {component["status"] for _, component in components}

        if "ambiguous" in statuses:
            return self._check(
                "output_signal",
                "Signal",
                "Signal reported by your devices",
                "warning",
                "Some device readings were unclear and were not used.",
                (
                    "StreamGaffer hid the unclear values. Play another "
                    "title; if this repeats, check that the device is on "
                    "and reachable from this PC."
                ),
                detail,
            )

        if "unavailable" in statuses:
            return self._check(
                "output_signal",
                "Signal",
                "Signal reported by your devices",
                "warning",
                "Your device could not report the signal this time.",
                (
                    "Check that the television or receiver is on and "
                    "reachable from this PC, then play another title."
                ),
                detail,
            )

        return self._check(
            "output_signal",
            "Signal",
            "Signal reported by your devices",
            "healthy",
            "Your devices reported the signal they received.",
            "No action is required.",
            detail,
        )

    @staticmethod
    def _diagnostic_checks(snapshot):

        checks = []

        for source in snapshot.get("checks", []):
            check = copy.deepcopy(source)
            check["category"] = CinemaCheckup.CATEGORIES.get(
                check.get("id"),
                "Foundation",
            )
            status = check.get("status")

            if status in CinemaCheckup.STATUS_LABELS:
                check["label"] = CinemaCheckup.STATUS_LABELS[
                    status
                ]

            checks.append(check)

        return checks

    @classmethod
    def _summary(cls, checks):

        counts = {
            status: sum(
                1
                for check in checks
                if check.get("status") == status
            )
            for status in cls.STATUS_LABELS
        }

        if any(
            check.get("status") == "action_required"
            for check in checks
        ):
            status = "action_required"
        elif cls._has_acknowledgeable_notes({"checks": checks}):
            status = "warning"
        else:
            status = "healthy"

        return status, counts

    def _write(self, snapshot):

        self.path.parent.mkdir(
            parents=True,
            exist_ok=True,
        )
        temporary = self.path.with_suffix(
            self.path.suffix + ".tmp"
        )

        try:
            temporary.write_text(
                json.dumps(
                    snapshot,
                    indent=2,
                    ensure_ascii=False,
                )
                + "\n",
                encoding="utf-8",
            )
            os.replace(temporary, self.path)
        except OSError as error:
            try:
                temporary.unlink(missing_ok=True)
            except OSError:
                pass

            raise CinemaCheckupError(
                "StreamGaffer completed the checkup but could not save its result."
            ) from error

    def run(self, services=None, playback_active=False):

        if playback_active:
            raise CinemaCheckupError(
                "Cinema Checkup cannot run during playback. Stop the title "
                "and wait for StreamGaffer to restore the desktop first."
            )

        if not self._lock.acquire(blocking=False):
            raise CinemaCheckupError(
                "Cinema Checkup is already running."
            )

        try:
            try:
                profile = self.setup_profile.snapshot()
            except Exception as error:
                raise CinemaCheckupError(
                    "StreamGaffer could not read the local system profile."
                ) from error

            try:
                diagnostics = self.diagnostics.run(
                    services=services,
                    force=True,
                )
            except Exception as error:
                raise CinemaCheckupError(
                    "StreamGaffer could not complete the system checks."
                ) from error

            checks = [self._profile_check(profile)]
            nuvio_check = self._nuvio_check(profile)

            if nuvio_check is not None:
                checks.append(nuvio_check)

            diagnostic_checks = self._diagnostic_checks(diagnostics)

            if nuvio_check is not None:
                diagnostic_checks = [
                    check
                    for check in diagnostic_checks
                    if check.get("id") != "stremio"
                ]

            checks.extend(diagnostic_checks)
            checks.extend(
                check
                for check in [
                    self._display_target_check(),
                    self._baseline_check(profile),
                    self._recovery_check(profile),
                    self._playback_evidence_check(),
                    self._picture_signal_check(profile),
                    self._audio_signal_check(),
                    self._output_signal_check(),
                ]
                if check is not None
            )
            status, counts = self._summary(checks)
            snapshot = {
                "version": self.VERSION,
                "generated_at": datetime.now(
                    timezone.utc
                ).isoformat(timespec="seconds"),
                "status": status,
                "display_status": status,
                "label": self.STATUS_LABELS[status],
                "counts": counts,
                "checks": checks,
                "notes_acknowledged": False,
                "has_acknowledgeable_notes": (
                    self._has_acknowledgeable_notes(
                        {"checks": checks}
                    )
                ),
            }
            self._write(snapshot)
            return copy.deepcopy(snapshot)
        finally:
            self._lock.release()

    def _read_latest(self):

        try:
            document = json.loads(
                self.path.read_text(encoding="utf-8")
            )
        except (OSError, ValueError, TypeError):
            return None

        if (
            not isinstance(document, dict)
            or document.get("version") != self.VERSION
            or document.get("status") not in self.STATUS_LABELS
            or not isinstance(document.get("checks"), list)
        ):
            return None

        return copy.deepcopy(document)

    @classmethod
    def _without_notes(cls, snapshot):

        result = copy.deepcopy(snapshot)
        result["checks"] = [
            check
            for check in result["checks"]
            if (
                check.get("status") != "warning"
                or check.get("acknowledgeable") is False
            )
        ]
        status, counts = cls._summary(result["checks"])
        result["status"] = status
        result["display_status"] = status
        result["label"] = cls.STATUS_LABELS[status]
        result["counts"] = counts
        result["notes_acknowledged"] = False
        result["has_acknowledgeable_notes"] = False
        return result

    @staticmethod
    def _has_acknowledgeable_notes(snapshot):

        return any(
            check.get("status") == "warning"
            and check.get("acknowledgeable") is not False
            for check in snapshot.get("checks", [])
        )

    def latest(self):

        result = self._read_latest()

        if result is None:
            return None

        if (
            result["status"] == "warning"
            and result.get("notes_acknowledged")
        ):
            result = self._without_notes(result)
        else:
            result["notes_acknowledged"] = False

        result["has_acknowledgeable_notes"] = (
            self._has_acknowledgeable_notes(result)
        )
        status, counts = self._summary(result["checks"])
        result["status"] = status
        result["display_status"] = status
        result["label"] = self.STATUS_LABELS[status]
        result["counts"] = counts
        return result

    def report(self, snapshot):

        lines = [
            f"Version: {APP_VERSION}",
            f"Generated: {snapshot['generated_at']}",
            f"Overall status: {snapshot['label']}",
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

        return redact_report_text(
            "\n".join(lines) + "\n"
        )

    def acknowledge_notes(self):

        if not self._lock.acquire(blocking=False):
            raise CinemaCheckupError(
                "Cinema Checkup is already running."
            )

        try:
            latest = self._read_latest()

            if latest is None:
                raise CinemaCheckupError(
                    "Run Cinema Checkup before marking notes as read."
                )

            if latest["status"] != "warning":
                return False

            if not self._has_acknowledgeable_notes(latest):
                return False

            cleared = self._without_notes(latest)
            cleared["notes_cleared_at"] = (
                datetime.now(timezone.utc).isoformat(
                    timespec="seconds"
                )
            )
            cleared.pop("notes_acknowledged_at", None)
            self._write(cleared)
            return True
        finally:
            self._lock.release()
