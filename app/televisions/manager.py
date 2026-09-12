from app.local_configuration import local_configuration
from app.secure_settings import SecureSettingsStore
from app.televisions.base import (
    TelevisionConfigurationError,
    TelevisionPairingError,
    TelevisionUnavailableError,
)
from app.televisions.lg_webos import LGWebOSTelevision


class TelevisionManager:

    ADAPTERS = {LGWebOSTelevision.adapter_id: LGWebOSTelevision}

    def __init__(
        self,
        configuration=None,
        secure_settings=None,
        adapter_factories=None,
    ):
        self.configuration = configuration or local_configuration
        self.secure_settings = secure_settings or SecureSettingsStore(
            path="data/television_secure_settings.json"
        )
        self.adapter_factories = adapter_factories or self.ADAPTERS

    @classmethod
    def options(cls):
        return [
            {"id": identifier, "name": adapter.adapter_name}
            for identifier, adapter in cls.ADAPTERS.items()
        ]

    @classmethod
    def validate_configuration(cls, adapter_id, host):
        selected = str(adapter_id or "none").strip()
        address = str(host or "").strip()
        if selected == "none":
            return "none", ""
        factory = cls.ADAPTERS.get(selected)
        if factory is None:
            raise TelevisionConfigurationError(
                "The selected television family is not supported."
            )
        return selected, factory.validate_host(address)

    def configured(self):
        media = self.configuration.read("media")
        display = media.get("display") or {}
        selected, host = self.validate_configuration(
            display.get("television_adapter"),
            display.get("television_host"),
        )
        if selected == "none":
            return None
        factory = self.adapter_factories.get(selected)
        if factory is None:
            raise TelevisionConfigurationError(
                "The configured television family is not supported."
            )
        return factory(host)

    def paired(self):
        return self.secure_settings.configured(
            SecureSettingsStore.LG_WEBOS_CLIENT_KEY
        )

    def pair(self):
        adapter = self.configured()
        if adapter is None:
            raise TelevisionPairingError(
                "Save an LG television address before pairing."
            )
        key = adapter.pair()
        self.secure_settings.set(
            SecureSettingsStore.LG_WEBOS_CLIENT_KEY,
            key,
        )
        return True

    def observe(self):
        try:
            adapter = self.configured()
            if adapter is None:
                return None
            key = self.secure_settings.get(
                SecureSettingsStore.LG_WEBOS_CLIENT_KEY
            )
            return adapter.status(key).as_dict()
        except (
            TelevisionConfigurationError,
            TelevisionUnavailableError,
        ) as error:
            return {"available": False, "error": str(error)}
