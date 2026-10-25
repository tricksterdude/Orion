import threading
import time


class AudioGuidanceStatus:

    # How long a carried choice may wait for the same film's new session to
    # report in. The history clears this status twice while it hands over.
    CARRY_SECONDS = 60

    def __init__(self):

        self._lock = threading.Lock()
        self._result = self._inactive()
        # The latest reading before any user choice was applied to it.
        self._raw = self._result
        # The format the user chose on the panel for the film now playing,
        # as (label, session_id). It lasts until the film (session) changes.
        self._override = None
        # Set when the same film carries straight on after a blip in the
        # player: the choice is kept and moves to the new session.
        self._carry_override = False
        self._carry_until = 0.0

    @staticmethod
    def _inactive():

        return {
            "active": False,
            "state": "inactive",
            "title": None,
            "stream_picture": None,
            "picture_signal_source": None,
            "stream_audio": None,
            "expected_audio": None,
            "processor": None,
            "processor_installed": None,
            "output_name": None,
            "receiver_name": None,
            "receiver_mode": None,
            "receiver_input": None,
            "matches": None,
            "match_quality": None,
            "control_status": None,
            "automatic": False,
            "settled": False,
            "session_id": None,
            "guided_recommendation": None,
            "override": None,
        }

    @staticmethod
    def _text(value, limit=200):

        text = str(value or "").strip()

        return text[:limit] or None

    def update(
        self,
        request,
        audio_output=None,
        processing=None,
        receiver=None,
        control=None,
        settled=False,
        session_id=None,
        guided_recommendation=None,
    ):

        audio_output = audio_output or {}
        processing = processing or {}
        receiver = receiver or {}
        control = control or {}

        expected = self._text(
            getattr(request, "immersive_audio", None)
        )
        matches = receiver.get(
            "listening_mode_matches_source"
        )
        match_quality = receiver.get(
            "listening_mode_match_quality"
        )

        if expected and not receiver.get("available"):

            state = "unavailable"

        elif expected and not settled:

            state = "checking"

        elif expected and match_quality == "compatible":

            state = "compatible"

        elif expected and matches is True:

            state = "matched"

        elif expected and matches is False:

            state = "mismatch"

        else:

            state = "observing"

        stream_audio = (
            self._text(
                getattr(request, "audio_profile", None)
            )
            or self._text(
                getattr(request, "audio_codec", None)
            )
        )
        dynamic_range = self._text(
            getattr(request, "dynamic_range", None)
        )

        if not dynamic_range:
            if getattr(request, "dolby_vision", False):
                dynamic_range = "Dolby Vision"
            elif getattr(request, "hdr10_plus", False):
                dynamic_range = "HDR10+"
            elif getattr(request, "hdr", False):
                dynamic_range = "HDR"

        picture = [
            dynamic_range,
            (
                f"{getattr(request, 'video_bit_depth', None)}-bit"
                if getattr(request, "video_bit_depth", None)
                else None
            ),
            self._text(
                getattr(request, "chroma_subsampling", None)
            ),
            self._text(
                getattr(request, "color_primaries", None)
            ),
        ]

        result = {
            "active": True,
            "state": state,
            "title": self._text(
                getattr(request, "title", None)
            ),
            "stream_picture": (
                " · ".join(
                    item for item in picture if item
                )
                or None
            ),
            "picture_signal_source": self._text(
                getattr(
                    request,
                    "video_signal_source",
                    None,
                )
            ),
            "stream_audio": stream_audio,
            "expected_audio": expected,
            "processor": self._text(
                processing.get("processor")
            ),
            "processor_installed": processing.get(
                "installed"
            ),
            "output_name": self._text(
                audio_output.get("name")
            ),
            "receiver_name": self._text(
                receiver.get("name")
            ),
            "receiver_mode": self._text(
                receiver.get("sound_mode")
            ),
            "receiver_input": self._text(
                receiver.get("selected_input")
            ),
            "matches": matches,
            "match_quality": match_quality,
            "control_status": self._text(
                control.get("status")
            ),
            "automatic": control.get("status") in {
                "current",
                "switched",
            },
            "settled": bool(settled),
            "session_id": self._text(session_id, limit=64),
            "guided_recommendation": self._text(
                guided_recommendation,
                limit=400,
            ),
            "override": None,
        }

        with self._lock:

            self._raw = result
            self._result = self._apply_override(result)

        return dict(result)

    def _apply_override(self, result):
        # Caller holds the lock. A choice made for an earlier film is
        # dropped as soon as a different session reports in.
        if self._override is None:
            return result

        label, session_id = self._override

        if result.get("session_id") != session_id:

            carrying = self._carrying()

            if carrying and result.get("session_id"):
                session_id = result.get("session_id")
                self._override = (label, session_id)
                self._carry_override = False

            elif carrying:
                # The new session has not reported in yet: keep waiting.
                return result

            else:
                self._override = None
                return result

        result = dict(result)
        result["override"] = label
        result["guided_recommendation"] = None

        # While the receiver agrees with the chosen format the panel is
        # content; if it stops agreeing (the user changed track again) the
        # normal mismatch state comes back, and with it the buttons.
        if self._receiver_agrees(label, result.get("receiver_mode")):
            result["state"] = "override"
        else:
            result["state"] = "mismatch"

        return result

    def _carrying(self):
        # Caller holds the lock. A carry that was never picked up lapses.
        if self._carry_override and time.monotonic() > self._carry_until:
            self._carry_override = False

        return self._carry_override

    @staticmethod
    def _receiver_agrees(label, receiver_mode):
        # The receiver's listening-mode name says which family it is
        # decoding. Unknown or empty means we cannot tell, so no complaint.
        mode = str(receiver_mode or "").upper()

        if not mode:
            return True

        if label == "Dolby Atmos":
            return any(
                word in mode
                for word in ("DOLBY", "ATMOS", "TRUEHD", "DSUR")
            )

        if label == "DTS:X":
            return "DTS" in mode

        return True

    def clear_override(self):
        """The user chose Off: back to the normal reading of the film."""

        with self._lock:

            self._override = None
            self._carry_override = False
            self._result = dict(self._raw)
            self._result["override"] = None

        return True

    def override_label(self):
        """The format the user chose for the film now playing, or None."""

        with self._lock:

            return self._override[0] if self._override else None

    def carry_override(self):
        """The same film carries on in a new session: keep the choice."""

        with self._lock:

            if self._override is None:
                return False

            self._carry_override = True
            self._carry_until = time.monotonic() + self.CARRY_SECONDS

        return True

    def set_override(self, label):
        """Records that the user chose this format for the film playing."""

        with self._lock:

            session_id = self._result.get("session_id")

            if not self._result.get("active") or not session_id:
                return False

            self._override = (self._text(label, limit=40), session_id)
            self._result = self._apply_override(self._raw)

        return True

    def clear(self):

        with self._lock:

            # The same film handing over to its next session keeps the
            # user's choice through the history's clear-and-restart.
            if not self._carrying():
                self._override = None

            self._result = self._inactive()
            self._raw = self._result

    def recovery_failed(self):

        result = self._inactive()
        result.update(
            {
                "active": True,
                "state": "recovery_failed",
                "control_status": "failed",
                "automatic": True,
            }
        )

        with self._lock:

            self._override = None
            self._carry_override = False
            self._result = result
            self._raw = result

        return dict(result)

    def get(self):

        with self._lock:

            return dict(self._result)


audio_guidance_status = AudioGuidanceStatus()
