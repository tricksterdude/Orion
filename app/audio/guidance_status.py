import threading


class AudioGuidanceStatus:

    def __init__(self):

        self._lock = threading.Lock()
        self._result = self._inactive()
        # The format the user chose on the panel for the film now playing,
        # as (label, session_id). It lasts until the film (session) changes.
        self._override = None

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

            self._result = self._apply_override(result)

        return dict(result)

    def _apply_override(self, result):
        # Caller holds the lock. A choice made for an earlier film is
        # dropped as soon as a different session reports in.
        if self._override is None:
            return result

        label, session_id = self._override

        if result.get("session_id") != session_id:
            self._override = None
            return result

        result = dict(result)
        result["state"] = "override"
        result["override"] = label
        result["guided_recommendation"] = None

        return result

    def set_override(self, label):
        """Records that the user chose this format for the film playing."""

        with self._lock:

            session_id = self._result.get("session_id")

            if not self._result.get("active") or not session_id:
                return False

            self._override = (self._text(label, limit=40), session_id)
            self._result = self._apply_override(self._result)

        return True

    def clear(self):

        with self._lock:

            self._override = None
            self._result = self._inactive()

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

            self._result = result

        return dict(result)

    def get(self):

        with self._lock:

            return dict(self._result)


audio_guidance_status = AudioGuidanceStatus()
