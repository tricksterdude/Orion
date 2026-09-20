import re


class OutputSignalReadModel:

    VERSION = 1
    STATUSES = {
        "verified": "Verified",
        "unavailable": "Unavailable",
        "ambiguous": "Unclear",
    }
    DYNAMIC_RANGES = {
        "sdr": "SDR",
        "hdr": "HDR",
        "hdr10": "HDR10",
        "hdr10+": "HDR10+",
        "hlg": "HLG",
        "dolby vision": "Dolby Vision",
    }
    AUDIO_FORMATS = {
        "pcm": "PCM",
        "multi channel pcm": "Multi Channel PCM",
        "multichannel pcm": "Multi Channel PCM",
        "aac": "AAC",
        "dolby digital": "Dolby Digital",
        "dolby digital plus": "Dolby Digital Plus",
        "dolby truehd": "Dolby TrueHD",
        "dolby atmos": "Dolby Atmos",
        "dts": "DTS",
        "dts-hd": "DTS-HD",
        "dts-hd master audio": "DTS-HD Master Audio",
        "dts:x": "DTS:X",
    }
    RESOLUTION_PATTERN = re.compile(r"^(\d{3,5})x(\d{3,5})$")
    PICTURE_CAPABILITIES = (
        "signal_resolution",
        "signal_refresh_rate",
        "signal_dynamic_range",
    )
    AUDIO_CAPABILITIES = ("signal_format",)

    @classmethod
    def _component(cls, status, summary, capable=False, **values):

        # ``capable`` is True only when the configured device declares that
        # it can report this kind of signal. When it is False nothing about
        # verification should be shown to the user at all.
        return {
            "status": status,
            "status_label": cls.STATUSES[status],
            "summary": summary,
            "capable": bool(capable),
            **values,
        }

    @staticmethod
    def _capabilities(observation):

        if not isinstance(observation, dict):
            return {}

        capabilities = observation.get("capabilities")
        return capabilities if isinstance(capabilities, dict) else {}

    @staticmethod
    def _signal(observation):

        if not isinstance(observation, dict):
            return None

        signal = observation.get("signal")
        return signal if isinstance(signal, dict) else signal

    @classmethod
    def _declares(cls, observation, names):

        capabilities = cls._capabilities(observation)

        return any(capabilities.get(name) is True for name in names)

    @classmethod
    def _picture(cls, television):

        capable = cls._declares(television, cls.PICTURE_CAPABILITIES)
        unavailable = cls._component(
            "unavailable",
            (
                "The television could not report the picture signal "
                "this time."
                if capable
                else "The television does not report the picture signal."
            ),
            capable,
            resolution=None,
            refresh_hz=None,
            dynamic_range=None,
        )
        ambiguous = cls._component(
            "ambiguous",
            "The television's picture readings were unclear and were not "
            "used.",
            capable,
            resolution=None,
            refresh_hz=None,
            dynamic_range=None,
        )

        if not capable:
            return unavailable

        if not isinstance(television, dict):
            return unavailable

        signal = cls._signal(television)

        if signal is None:
            return unavailable

        if not isinstance(signal, dict):
            return ambiguous

        claims = any(
            signal.get(name) is not None
            for name in (
                "resolution",
                "refresh_hz",
                "dynamic_range",
            )
        )

        if signal.get("status") == "unavailable" and not claims:
            return unavailable

        if (
            television.get("available") is not True
            or signal.get("status") != "verified"
            or signal.get("independently_observed") is not True
        ):
            return ambiguous

        capabilities = cls._capabilities(television)
        values = {
            "resolution": None,
            "refresh_hz": None,
            "dynamic_range": None,
        }
        verified = []

        resolution = str(signal.get("resolution") or "").strip()
        if resolution:
            match = cls.RESOLUTION_PATTERN.fullmatch(resolution)
            if (
                capabilities.get("signal_resolution") is not True
                or match is None
                or any(
                    not 320 <= int(value) <= 16384
                    for value in match.groups()
                )
            ):
                return ambiguous
            values["resolution"] = resolution
            verified.append(resolution)

        refresh = signal.get("refresh_hz")
        if refresh is not None:
            if (
                capabilities.get("signal_refresh_rate") is not True
                or isinstance(refresh, bool)
            ):
                return ambiguous
            try:
                refresh = float(refresh)
            except (TypeError, ValueError):
                return ambiguous
            if not 1 <= refresh <= 1000:
                return ambiguous
            values["refresh_hz"] = (
                int(refresh) if refresh.is_integer() else refresh
            )
            verified.append(f"{values['refresh_hz']} Hz")

        dynamic_range = str(
            signal.get("dynamic_range") or ""
        ).strip()
        if dynamic_range:
            normalised = cls.DYNAMIC_RANGES.get(
                dynamic_range.casefold()
            )
            if (
                capabilities.get("signal_dynamic_range") is not True
                or normalised is None
            ):
                return ambiguous
            values["dynamic_range"] = normalised
            verified.append(normalised)

        if not verified:
            return ambiguous

        return cls._component(
            "verified",
            "Signal reported by the television: "
            + " · ".join(verified)
            + ".",
            capable,
            **values,
        )

    @classmethod
    def _audio(cls, receiver):

        capable = cls._declares(receiver, cls.AUDIO_CAPABILITIES)
        unclear = cls._component(
            "ambiguous",
            "The receiver's audio reading was unclear and was not used.",
            capable,
            format=None,
        )
        unavailable = cls._component(
            "unavailable",
            (
                "The receiver could not report the audio format this time."
                if capable
                else "The receiver does not report the audio format."
            ),
            capable,
            format=None,
        )

        if not capable:
            return unavailable

        if not isinstance(receiver, dict):
            return unavailable

        signal = cls._signal(receiver)

        if signal is None:
            return unavailable

        if not isinstance(signal, dict):
            return unclear

        claimed = signal.get("audio_format") is not None

        if signal.get("status") == "unavailable" and not claimed:
            return unavailable

        if (
            receiver.get("available") is not True
            or signal.get("status") != "verified"
            or signal.get("independently_observed") is not True
        ):
            return unclear

        audio_format = cls.AUDIO_FORMATS.get(
            str(signal.get("audio_format") or "").strip().casefold()
        )

        if audio_format is None:
            return unclear

        return cls._component(
            "verified",
            f"Signal reported by the receiver: {audio_format}.",
            capable,
            format=audio_format,
        )

    @classmethod
    def from_observations(cls, television=None, receiver=None):

        picture = cls._picture(television)
        audio = cls._audio(receiver)
        # Only a device that declares the capability can produce a result
        # worth showing. A device that cannot report the signal is not a
        # fault, so it never lowers the overall status.
        statuses = {
            component["status"]
            for component in (picture, audio)
            if component["capable"]
        }
        capable = picture["capable"] or audio["capable"]

        if not capable:
            status = "unavailable"
            summary = "No configured device reports the incoming signal."
        elif "ambiguous" in statuses:
            status = "ambiguous"
            summary = (
                "Some device readings were unclear and were not used."
            )
        elif "verified" in statuses:
            status = "verified"
            summary = "The signal reported by your devices was read."
        else:
            status = "unavailable"
            summary = "Your devices could not report the signal this time."

        return {
            "version": cls.VERSION,
            "status": status,
            "status_label": cls.STATUSES[status],
            "summary": summary,
            "capable": capable,
            "picture": picture,
            "audio": audio,
        }

    @classmethod
    def from_session(cls, session):

        session = session if isinstance(session, dict) else {}
        return cls.from_observations(
            television=session.get("television"),
            receiver=session.get("receiver"),
        )

    @staticmethod
    def _adapter_capabilities(adapter):

        capabilities = getattr(adapter, "CAPABILITIES", None)

        if capabilities is None:
            return {}

        if hasattr(capabilities, "as_dict"):
            capabilities = capabilities.as_dict()

        return capabilities if isinstance(capabilities, dict) else {}

    @classmethod
    def configured_capabilities(
        cls,
        television_adapter=None,
        receiver_adapter=None,
    ):

        television = cls._adapter_capabilities(television_adapter)
        receiver = cls._adapter_capabilities(receiver_adapter)
        picture = {
            "resolution": television.get("signal_resolution") is True,
            "refresh_rate": (
                television.get("signal_refresh_rate") is True
            ),
            "dynamic_range": (
                television.get("signal_dynamic_range") is True
            ),
        }
        audio = {
            "format": receiver.get("signal_format") is True,
        }

        return {
            "picture": picture,
            "audio": audio,
            "picture_available": any(picture.values()),
            "audio_available": any(audio.values()),
            "any_available": any(picture.values()) or any(audio.values()),
            "all_available": all(picture.values()) and all(audio.values()),
        }
