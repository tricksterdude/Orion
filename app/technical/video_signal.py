from app.media_manager import MediaManager


class VideoSignalVerifier:

    def __init__(self, media_manager=None):

        self.media_manager = media_manager or MediaManager()

    @staticmethod
    def _value(playback, name, default=None):

        if isinstance(playback, dict):
            return playback.get(name, default)

        return getattr(playback, name, default)

    @staticmethod
    def _text(value):

        return str(value or "").strip() or None

    def assess(self, playback, display_hdr_capable=None):

        dynamic_range = self._text(
            self._value(playback, "dynamic_range")
        )

        if not dynamic_range:
            if self._value(playback, "dolby_vision", False):
                dynamic_range = "Dolby Vision"
            elif self._value(playback, "hdr10_plus", False):
                dynamic_range = "HDR10+"
            elif self._value(playback, "hdr", False):
                dynamic_range = "HDR"
            else:
                dynamic_range = "Unknown"

        signal_source = self._text(
            self._value(playback, "video_signal_source")
        ) or "unknown"
        hdr_source = dynamic_range not in {
            "SDR",
            "Unknown",
        }

        hdr_capable = display_hdr_capable

        if hdr_capable is None:
            try:
                hdr_capable = bool(
                    self.media_manager.hdr_enabled()
                )
            except Exception:
                hdr_capable = None

        if dynamic_range == "Unknown":
            status = "warning"
            compatibility = "unknown"
            summary = (
                "The source dynamic range could not be identified."
            )
            guidance = (
                "This does not block playback. Review the source details "
                "after another title if HDR identification is expected."
            )
        elif signal_source == "filename_hint":
            status = (
                "action_required"
                if hdr_source and hdr_capable is False
                else "warning"
            )
            compatibility = (
                "not_supported"
                if hdr_source and hdr_capable is False
                else "hint_only"
            )
            summary = (
                f"{dynamic_range} is indicated by the filename, but not "
                "confirmed by stream metadata."
            )
            guidance = (
                "Treat this as a source hint. StreamGaffer does not claim that "
                "Windows or the display rendered this format."
            )
        elif hdr_source and hdr_capable is False:
            status = "action_required"
            compatibility = "not_supported"
            summary = (
                f"The source is {dynamic_range}, but the local profile "
                "does not mark this display as HDR-capable."
            )
            guidance = (
                "Review the display capability in Setup before relying "
                "on HDR playback."
            )
        elif hdr_source and hdr_capable is True:
            status = "healthy"
            compatibility = "configured"
            summary = (
                f"The {dynamic_range} source is compatible with the "
                "HDR support you set for your display."
            )
            guidance = "No profile change is required."
        elif dynamic_range == "SDR":
            status = "healthy"
            compatibility = "not_required"
            summary = "The source is SDR and requires no HDR capability."
            guidance = "No action is required."
        else:
            status = "warning"
            compatibility = "unknown"
            summary = (
                f"The source is {dynamic_range}, but StreamGaffer could not read "
                "the configured display capability."
            )
            guidance = "Open Setup and confirm the display profile."

        details = []
        bit_depth = self._value(
            playback,
            "video_bit_depth",
        )
        chroma = self._text(
            self._value(playback, "chroma_subsampling")
        )
        primaries = self._text(
            self._value(playback, "color_primaries")
        )

        if bit_depth:
            details.append(f"{bit_depth}-bit")

        if chroma:
            details.append(chroma)

        if primaries:
            details.append(primaries)

        return {
            "status": status,
            "dynamic_range": dynamic_range,
            "signal_source": signal_source,
            "video_bit_depth": bit_depth,
            "chroma_subsampling": chroma,
            "color_primaries": primaries,
            "display_hdr_capable": hdr_capable,
            "compatibility": compatibility,
            "output_verified": False,
            "summary": summary,
            "guidance": guidance,
            "detail": " · ".join(details) or None,
            "scope": (
                "Source metadata and configured capability only; actual "
                "Windows and television output are not measured."
            ),
        }
