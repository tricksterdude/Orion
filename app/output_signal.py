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

    @classmethod
    def _component(cls, status, summary, **values):

        return {
            "status": status,
            "status_label": cls.STATUSES[status],
            "summary": summary,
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
    def _picture(cls, television):

        unavailable = cls._component(
            "unavailable",
            (
                "The connected equipment did not provide a trustworthy "
                "read-only picture signal."
            ),
            resolution=None,
            refresh_hz=None,
            dynamic_range=None,
        )
        ambiguous = cls._component(
            "ambiguous",
            "Picture details were returned without usable proof.",
            resolution=None,
            refresh_hz=None,
            dynamic_range=None,
        )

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
            "Independent picture signal: " + " · ".join(verified) + ".",
            **values,
        )

    @classmethod
    def _audio(cls, receiver):

        unavailable = cls._component(
            "unavailable",
            (
                "The connected equipment did not provide a trustworthy "
                "read-only audio signal."
            ),
            format=None,
        )

        if not isinstance(receiver, dict):
            return unavailable

        signal = cls._signal(receiver)

        if signal is None:
            return unavailable

        if not isinstance(signal, dict):
            return cls._component(
                "ambiguous",
                "Audio details were returned without usable proof.",
                format=None,
            )

        claimed = signal.get("audio_format") is not None

        if signal.get("status") == "unavailable" and not claimed:
            return unavailable

        if (
            receiver.get("available") is not True
            or signal.get("status") != "verified"
            or signal.get("independently_observed") is not True
            or cls._capabilities(receiver).get("signal_format") is not True
        ):
            return cls._component(
                "ambiguous",
                "Audio details were returned without usable proof.",
                format=None,
            )

        audio_format = cls.AUDIO_FORMATS.get(
            str(signal.get("audio_format") or "").strip().casefold()
        )

        if audio_format is None:
            return cls._component(
                "ambiguous",
                "Audio details were returned without usable proof.",
                format=None,
            )

        return cls._component(
            "verified",
            f"Independent receiver input signal: {audio_format}.",
            format=audio_format,
        )

    @classmethod
    def from_observations(cls, television=None, receiver=None):

        picture = cls._picture(television)
        audio = cls._audio(receiver)
        statuses = {
            picture["status"],
            audio["status"],
        }

        if "ambiguous" in statuses:
            status = "ambiguous"
            summary = (
                "Independent output details were unclear and were not used."
            )
        elif "verified" in statuses:
            status = "verified"
            summary = "At least one independent output fact was verified."
        else:
            status = "unavailable"
            summary = (
                "Independent picture and audio verification is unavailable."
            )

        return {
            "version": cls.VERSION,
            "status": status,
            "status_label": cls.STATUSES[status],
            "summary": summary,
            "scope": (
                "Stream details, Windows mode requests, picture presets and "
                "receiver listening-mode labels are not output proof."
            ),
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
            "any_available": any(picture.values()) or any(audio.values()),
            "all_available": all(picture.values()) and all(audio.values()),
        }
