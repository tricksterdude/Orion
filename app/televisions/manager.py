import secrets
import time

from app.local_configuration import local_configuration
from app.secure_settings import SecureSettingsStore
from app.security_compare import tokens_match
from app.televisions.android_tv import AndroidTVTelevision
from app.televisions.base import (
    TelevisionConfigurationError,
    TelevisionPairingError,
    TelevisionUnavailableError,
)
from app.televisions.lg_webos import LGWebOSTelevision
from app.televisions.pjlink import PJLinkProjector
from app.televisions.roku import RokuTelevision
from app.televisions.samsung_tizen import SamsungTizenTelevision
from app.televisions.vizio import VizioSmartCastTelevision


class TelevisionManager:

    # How long a "Pair" press keeps a code-entry link usable from another
    # device. Deliberately short - this is a scoped exception to the
    # LAN-lockdown fix (see app/api/server.py's
    # _reject_non_mobile_remote_access), not a standing opening.
    PAIRING_ACCESS_WINDOW_SECONDS = 300

    ADAPTERS = {
        LGWebOSTelevision.adapter_id: LGWebOSTelevision,
        AndroidTVTelevision.adapter_id: AndroidTVTelevision,
        SamsungTizenTelevision.adapter_id: SamsungTizenTelevision,
        RokuTelevision.adapter_id: RokuTelevision,
        VizioSmartCastTelevision.adapter_id: VizioSmartCastTelevision,
        PJLinkProjector.adapter_id: PJLinkProjector,
    }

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
        self._pairing_adapter = None
        self._pairing_tv_name = None
        self._pairing_access_token = None
        self._pairing_access_expires_at = None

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
        adapter = self.configured()
        if adapter is None:
            return False
        return self.secure_settings.configured(adapter.SECURE_SETTINGS_KEY)

    def pairing_requires_code(self):
        adapter = self.configured()
        return bool(
            adapter is not None
            and getattr(adapter, "PAIRING_REQUIRES_CODE", False)
        )

    def pairing_pending(self):
        # Live state, not a one-off flag from a single request/response -
        # so a page reached later, or from a different device (e.g. a
        # phone opening the same page while the TV itself is showing the
        # code), still correctly shows the pending code entry.
        return self._pairing_adapter is not None

    def pair(self):
        adapter = self.configured()
        if adapter is None:
            raise TelevisionPairingError(
                "Save a television address before pairing."
            )
        key = adapter.pair()
        self.secure_settings.set(adapter.SECURE_SETTINGS_KEY, key)
        return True

    def start_pairing(self):
        if self._pairing_adapter is not None:
            self._pairing_adapter.cancel_pairing()
            self._pairing_adapter = None

        adapter = self.configured()
        if adapter is None:
            raise TelevisionPairingError(
                "Save a television address before pairing."
            )
        name, mac = adapter.start_pairing()
        self._pairing_adapter = adapter
        self._pairing_tv_name = name
        self._pairing_access_token = secrets.token_urlsafe(24)
        self._pairing_access_expires_at = (
            time.monotonic() + self.PAIRING_ACCESS_WINDOW_SECONDS
        )
        return name, mac

    def finish_pairing(self, code):
        if self._pairing_adapter is None:
            raise TelevisionPairingError(
                "Start pairing again before entering the code."
            )
        adapter = self._pairing_adapter
        self._pairing_adapter = None
        self._pairing_access_token = None
        self._pairing_access_expires_at = None
        credentials = adapter.finish_pairing(code)
        self.secure_settings.set(adapter.SECURE_SETTINGS_KEY, credentials)
        return True

    def cancel_pairing(self):
        if self._pairing_adapter is not None:
            self._pairing_adapter.cancel_pairing()
            self._pairing_adapter = None
        self._pairing_access_token = None
        self._pairing_access_expires_at = None

    def pairing_tv_name(self):
        return self._pairing_tv_name if self.pairing_pending() else None

    def access_token(self):
        # Live state derived the same way pairing_pending() is - so a
        # request reaching this from a second device always sees exactly
        # the window the "Pair" press on the first device opened, never
        # a stale one.
        if self._pairing_adapter is None:
            return None
        if self._pairing_access_expires_at is None:
            return None
        if time.monotonic() >= self._pairing_access_expires_at:
            return None
        return self._pairing_access_token

    def access_token_seconds_remaining(self):
        if self.access_token() is None:
            return 0
        return max(
            0,
            int(self._pairing_access_expires_at - time.monotonic()),
        )

    def verify_access_token(self, token):
        current = self.access_token()
        return bool(current) and tokens_match(
            current,
            str(token or ""),
        )

    def observe(self):
        try:
            adapter = self.configured()
            if adapter is None:
                return None
            key = self.secure_settings.get(adapter.SECURE_SETTINGS_KEY)
            return adapter.status(key).as_dict()
        except (
            TelevisionConfigurationError,
            TelevisionUnavailableError,
        ) as error:
            return {"available": False, "error": str(error)}
