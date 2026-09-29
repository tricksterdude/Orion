from app.local_configuration import local_configuration
from app.receivers.anthem import AnthemReceiver
from app.receivers.base import (
    ReceiverConfigurationError,
    ReceiverUnavailableError,
)
from app.receivers.denon_marantz import DenonMarantzReceiver
from app.receivers.nad import NADReceiver
from app.receivers.onkyo import OnkyoReceiver
from app.receivers.rotel import RotelReceiver
from app.receivers.sony import SonyReceiver
from app.receivers.yamaha import YamahaReceiver


class ReceiverManager:

    ADAPTERS = {
        DenonMarantzReceiver.adapter_id: DenonMarantzReceiver,
        YamahaReceiver.adapter_id: YamahaReceiver,
        OnkyoReceiver.adapter_id: OnkyoReceiver,
        NADReceiver.adapter_id: NADReceiver,
        RotelReceiver.adapter_id: RotelReceiver,
        AnthemReceiver.adapter_id: AnthemReceiver,
        SonyReceiver.adapter_id: SonyReceiver,
    }

    def __init__(
        self,
        configuration=None,
        adapter_factories=None,
    ):

        self.configuration = (
            configuration or local_configuration
        )
        self.adapter_factories = (
            adapter_factories or self.ADAPTERS
        )
        self._configured_cache = None

    @classmethod
    def options(cls):

        return [
            {
                "id": adapter_id,
                "name": adapter.adapter_name,
                "capabilities": (
                    adapter.CAPABILITIES.as_dict()
                ),
            }
            for adapter_id, adapter in cls.ADAPTERS.items()
        ]

    @classmethod
    def capabilities(cls, adapter_id):

        adapter = cls.ADAPTERS.get(
            str(adapter_id or "").strip()
        )

        return (
            adapter.CAPABILITIES
            if adapter is not None
            else None
        )

    @classmethod
    def validate_configuration(cls, adapter_id, host):

        selected = str(adapter_id or "none").strip()
        address = str(host or "").strip()

        if selected == "none":

            return "none", ""

        factory = cls.ADAPTERS.get(selected)

        if factory is None:

            raise ReceiverConfigurationError(
                "The selected receiver family is not supported."
            )

        return selected, factory.validate_host(address)

    @classmethod
    def validate_input(cls, adapter_id, source):

        selected = str(adapter_id or "none").strip()
        value = str(source or "").strip()

        if not value:

            return ""

        factory = cls.ADAPTERS.get(selected)

        if factory is None:

            raise ReceiverConfigurationError(
                "Select a supported receiver before configuring its input."
            )

        validator = getattr(factory, "validate_input", None)

        if validator is None:

            raise ReceiverConfigurationError(
                "The selected receiver does not support input control."
            )

        return validator(value)

    def adapter(self, adapter_id, host):

        selected, address = self.validate_configuration(
            adapter_id,
            host,
        )

        if selected == "none":

            return None

        factory = self.adapter_factories.get(selected)

        if factory is None:

            raise ReceiverConfigurationError(
                "The configured receiver family is not supported."
            )

        return factory(address)

    def configured(self):

        try:

            media = self.configuration.read("media")
            audio = media.get("audio") or {}

        except Exception:

            return None

        adapter_id, host = self.validate_configuration(
            audio.get("receiver_adapter"),
            audio.get("receiver_host"),
        )

        if adapter_id == "none":

            return None

        # Reuse the same adapter instance across calls as long as
        # Setup's saved configuration hasn't changed, rather than
        # building a fresh one on every request - lets an adapter's own
        # short-lived caches (e.g. Denon/Marantz's configured max
        # volume) actually persist across a burst of rapid mobile
        # requests, like dragging a volume slider, instead of being
        # thrown away and re-fetched over the network each time.
        key = (adapter_id, host)

        if self._configured_cache is None or self._configured_cache[0] != key:

            self._configured_cache = (key, self.adapter(adapter_id, host))

        return self._configured_cache[1]

    def observe(self, request=None):

        try:

            adapter = self.configured()

            if adapter is None:

                return None

            result = adapter.status().as_dict()

        except (ReceiverConfigurationError, ReceiverUnavailableError) as error:

            return {
                "available": False,
                "error": str(error),
            }

        expected = str(
            getattr(request, "immersive_audio", None) or ""
        ).strip()
        observed = str(
            result.get("sound_mode") or ""
        ).strip().upper()
        matches = None
        match_quality = None

        if expected and observed:

            if expected == "Dolby Atmos":

                if "ATMOS" in observed:

                    matches = True
                    match_quality = "exact"

                elif any(
                    marker in observed
                    for marker in ("DOLBY", "DSUR")
                ):

                    matches = True
                    match_quality = "compatible"

                elif "DTS" in observed:

                    matches = False
                    match_quality = "mismatch"

            elif expected == "DTS:X":

                if "DTS:X" in observed:

                    matches = True
                    match_quality = "exact"

                elif "DTS" in observed:

                    matches = True
                    match_quality = "compatible"

                elif any(
                    marker in observed
                    for marker in ("DOLBY", "DSUR")
                ):

                    matches = False
                    match_quality = "mismatch"

        result["expected_immersive_audio"] = expected or None
        result["listening_mode_matches_source"] = matches
        result["listening_mode_match_quality"] = match_quality

        return result
