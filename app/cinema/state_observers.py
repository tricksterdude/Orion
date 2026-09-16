from app.audio.spatial_control import SpatialAudioController


def safe_text(value):

    if value is None:
        return None

    text = " ".join(str(value).split())
    return text[:160] or None


def display_mode(mode):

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


def format_display_mode(mode):

    if not mode:
        return None

    return (
        f"{mode['width']}×{mode['height']} @ "
        f"{mode['refresh']} Hz"
    )


def normalise(value):

    return str(value or "").strip().casefold()


def normalise_guid(value):

    return str(value or "").strip().upper()


def spatial_name(guid):

    expected = normalise_guid(guid)

    for name, known_guid in SpatialAudioController.FORMAT_GUIDS.items():
        if normalise_guid(known_guid) == expected:
            return name

    return "Configured spatial audio" if expected else None


def component_state(status, expected, observed, message):

    return {
        "status": status,
        "expected": safe_text(expected),
        "observed": safe_text(observed),
        "message": message,
    }


def format_receiver(state):

    if not isinstance(state, dict):
        return None

    parts = []
    name = safe_text(state.get("name"))
    if name:
        parts.append(name)
    if state.get("power"):
        parts.append(str(state["power"]).title())
    if state.get("selected_input"):
        parts.append("Input " + safe_text(state["selected_input"]))
    if isinstance(state.get("muted"), bool):
        parts.append("Muted" if state["muted"] else "Unmuted")
    if state.get("sound_mode"):
        parts.append(safe_text(state["sound_mode"]))
    return " · ".join(parts) or None


class ComponentObserver:

    def observe(self, expected=None):
        raise NotImplementedError


class DisplayStateObserver(ComponentObserver):

    def __init__(self, display):
        self.display = display

    def observe(self, expected=None):

        expected_text = format_display_mode(expected)

        try:
            observed = display_mode(self.display.current_mode())
        except Exception:
            observed = None

        if observed is None:
            return component_state(
                "unavailable",
                expected_text,
                None,
                "StreamGaffer could not safely read the current Windows display mode.",
            )

        observed_text = format_display_mode(observed)

        if expected is None:
            return component_state(
                "unavailable",
                None,
                observed_text,
                "No safe active-session display target was available.",
            )

        if observed != expected:
            return component_state(
                "mismatch",
                expected_text,
                observed_text,
                "The Windows display mode differs from StreamGaffer's active-session target.",
            )

        return component_state(
            "healthy",
            expected_text,
            observed_text,
            "The Windows display mode matches the active-session target.",
        )


class AudioStateObserver(ComponentObserver):

    def __init__(self, audio_output, spatial_audio):
        self.audio_output = audio_output
        self.spatial_audio = spatial_audio

    def observe(self, expected=None):

        intent = expected or {}
        expected_name = intent.get("audio_name")
        expected_spatial = intent.get("spatial_name")
        expected_parts = [
            part for part in (expected_name, expected_spatial) if part
        ]
        expected_text = " · ".join(expected_parts) or None

        try:
            endpoint = self.audio_output.default_endpoint()
            observed_name = safe_text(endpoint.name)
            active = bool(endpoint.active)
        except Exception:
            return component_state(
                "unavailable",
                expected_text,
                None,
                "StreamGaffer could not safely read the default Windows audio output.",
            )

        observed_parts = [observed_name]
        spatial_matches = True
        spatial_unavailable = False

        if intent.get("spatial_guid"):
            try:
                spatial = self.spatial_audio.tools.default_multimedia_endpoint()
                observed_guid = normalise_guid(spatial.get("spatial_guid"))
                observed_parts.append(
                    spatial_name(observed_guid) or "Spatial audio off"
                )
                spatial_matches = observed_guid == intent["spatial_guid"]
            except Exception:
                spatial_unavailable = True

        observed_text = " · ".join(
            part for part in observed_parts if part
        )

        if expected_name is None:
            return component_state(
                "unavailable",
                expected_text,
                observed_text,
                "No safe active-session Windows audio target was available.",
            )

        if spatial_unavailable:
            return component_state(
                "unavailable",
                expected_text,
                observed_text,
                "The audio output is available, but its intended spatial format could not be observed.",
            )

        if (
            not active
            or normalise(observed_name) != normalise(expected_name)
            or not spatial_matches
        ):
            return component_state(
                "mismatch",
                expected_text,
                observed_text,
                "The default Windows audio path differs from StreamGaffer's active-session target.",
            )

        return component_state(
            "healthy",
            expected_text,
            observed_text,
            "The default Windows audio path matches the active-session target.",
        )


class ReceiverStateObserver(ComponentObserver):

    def __init__(self, receiver_manager):
        self.receiver_manager = receiver_manager

    def observe(self, expected=None):

        if expected is None:
            return component_state(
                "not_monitored",
                None,
                None,
                "No receiver is configured.",
            )

        try:
            observed = self.receiver_manager.observe()
        except Exception:
            observed = None

        expected_text = format_receiver(expected)

        if not isinstance(observed, dict) or not observed.get("available"):
            return component_state(
                "unavailable",
                expected_text,
                None,
                "StreamGaffer could not safely read the configured receiver.",
            )

        safe_observed = {
            "name": observed.get("name"),
            "power": observed.get("power"),
            "selected_input": observed.get("selected_input"),
            "muted": observed.get("muted"),
            "sound_mode": observed.get("sound_mode"),
        }
        observed_text = format_receiver(safe_observed)
        mismatched = False

        for key in ("power", "selected_input"):
            if expected.get(key) is not None:
                mismatched = mismatched or (
                    normalise(observed.get(key))
                    != normalise(expected.get(key))
                )

        if isinstance(expected.get("muted"), bool):
            mismatched = mismatched or (
                observed.get("muted") is not expected["muted"]
            )

        if mismatched:
            return component_state(
                "mismatch",
                expected_text,
                observed_text,
                "The receiver differs from StreamGaffer's active-session target; StreamGaffer left it unchanged.",
            )

        if expected_text:
            message = "The receiver matches the active-session target."
        else:
            message = "The configured receiver is available in observe-only mode."

        return component_state(
            "healthy",
            expected_text,
            observed_text,
            message,
        )


class TelevisionStateObserver(ComponentObserver):

    def __init__(self, television_manager):
        self.television_manager = television_manager

    def observe(self, expected=None):

        try:
            observed = self.television_manager.observe()
        except Exception:
            observed = {"available": False}

        if observed is None:
            return component_state(
                "not_monitored",
                None,
                None,
                "No television monitor is configured.",
            )

        if not isinstance(observed, dict) or not observed.get("available"):
            return component_state(
                "unavailable",
                None,
                None,
                "StreamGaffer could not safely read the configured television.",
            )

        parts = [
            observed.get("model") or observed.get("name"),
            observed.get("power"),
        ]
        if observed.get("picture_mode"):
            parts.append("Picture " + str(observed["picture_mode"]))
        if observed.get("foreground_app"):
            parts.append("TV app/input " + str(observed["foreground_app"]))

        return component_state(
            "healthy",
            None,
            " · ".join(str(part) for part in parts if part),
            (
                "LG status was read without control; the HDMI signal itself "
                "is not independently verified."
            ),
        )
