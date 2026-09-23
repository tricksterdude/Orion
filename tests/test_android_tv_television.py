import json
import time

from androidtvremote2 import InvalidAuth

import app.televisions.android_tv as android_tv_module
from app.televisions.android_tv import AndroidTVTelevision
from app.televisions.base import (
    TelevisionConfigurationError,
    TelevisionPairingError,
    TelevisionUnavailableError,
)


print("=" * 60)
print("ANDROID TV READ-ONLY TELEVISION TEST")
print("=" * 60)
print()


class FakeAndroidTVRemote:

    VALID_CODE = "7CB34E"
    connect_calls = 0

    def __init__(self, client_name, certfile, keyfile, host, **_kwargs):
        self.client_name = client_name
        self.certfile = certfile
        self.keyfile = keyfile
        self.host = host
        self.is_on = True
        self.device_info = {
            "manufacturer": "TCL",
            "model": "Smart TV Pro",
            "sw_version": "6.0.648630202",
        }
        self.current_app = "com.google.android.tvlauncher"
        self.disconnected = False

    async def async_get_name_and_mac(self):
        return "Living Room TV", "aa:bb:cc:dd:ee:ff"

    async def async_start_pairing(self):
        return None

    async def async_finish_pairing(self, code):
        if code != self.VALID_CODE:
            raise InvalidAuth("Unexpected hash for pairing code")
        return None

    async def async_connect(self):
        FakeAndroidTVRemote.connect_calls += 1
        return None

    def disconnect(self):
        self.disconnected = True


original_remote = android_tv_module.AndroidTVRemote
android_tv_module.AndroidTVRemote = FakeAndroidTVRemote

try:
    adapter = AndroidTVTelevision(
        "192.168.1.185", timeout=2.0, pairing_timeout=5.0
    )

    name, mac = adapter.start_pairing()
    assert name == "Living Room TV"
    assert mac == "aa:bb:cc:dd:ee:ff"

    try:
        adapter.start_pairing()
        raise AssertionError("A second pairing attempt was allowed")
    except TelevisionPairingError:
        pass

    credentials = adapter.finish_pairing("7CB34E")
    payload = json.loads(credentials)
    assert "-----BEGIN CERTIFICATE-----" in payload["cert"]
    assert "PRIVATE KEY-----" in payload["key"]

    print("✓ Pairing collects a code and stores cert/key credentials")

    rejected_adapter = AndroidTVTelevision(
        "192.168.1.185", timeout=2.0, pairing_timeout=5.0
    )
    rejected_adapter.start_pairing()
    try:
        rejected_adapter.finish_pairing("000000")
        raise AssertionError("An incorrect pairing code was accepted")
    except TelevisionPairingError:
        pass

    print("✓ An incorrect pairing code is rejected, not stored")

    try:
        AndroidTVTelevision("192.168.1.185").finish_pairing("7CB34E")
        raise AssertionError(
            "Finishing pairing without starting it first was allowed"
        )
    except TelevisionPairingError:
        pass

    print("✓ Finishing pairing requires starting it first")

    status_adapter = AndroidTVTelevision("192.168.1.185", timeout=2.0)
    status = status_adapter.status(credentials).as_dict()
    assert status["available"] is True
    assert status["model"] == "Smart TV Pro"
    assert status["power"] == "on"
    assert status["foreground_app"] == "com.google.android.tvlauncher"
    assert status["capabilities"]["control"] is False
    assert status["output_verified"] is False
    assert "host" not in status

    print("✓ Status is useful, privacy-safe and never claims control")

    connects_before_cache_check = FakeAndroidTVRemote.connect_calls
    cached_status = AndroidTVTelevision(
        "192.168.1.185", timeout=2.0
    ).status(credentials).as_dict()
    assert cached_status["model"] == "Smart TV Pro"
    assert (
        FakeAndroidTVRemote.connect_calls == connects_before_cache_check
    )

    print(
        "✓ A repeat status check within the cache window reuses the last "
        "result instead of reconnecting to the television"
    )

    with AndroidTVTelevision._status_cache_lock:
        stale_status, _fetched = AndroidTVTelevision._status_cache[
            ("192.168.1.185", credentials)
        ]
        AndroidTVTelevision._status_cache[
            ("192.168.1.185", credentials)
        ] = (
            stale_status,
            time.monotonic()
            - AndroidTVTelevision.STATUS_CACHE_SECONDS
            - 1.0,
        )

    AndroidTVTelevision(
        "192.168.1.185", timeout=2.0
    ).status(credentials)
    assert (
        FakeAndroidTVRemote.connect_calls == connects_before_cache_check + 1
    )

    print(
        "✓ Once the cache window has passed, the next check reconnects "
        "for real rather than serving stale data forever"
    )

    try:
        AndroidTVTelevision("192.168.1.185").status("")
        raise AssertionError("Status was returned without pairing first")
    except TelevisionUnavailableError:
        pass

    try:
        AndroidTVTelevision("192.168.1.185").status("not json")
        raise AssertionError("An unreadable pairing key was accepted")
    except TelevisionUnavailableError:
        pass

    print("✓ Status refuses to run without a valid pairing key")

    for unsafe in (
        "https://192.168.1.185",
        "8.8.8.8",
        "television.example.com",
    ):
        try:
            AndroidTVTelevision.validate_host(unsafe)
            raise AssertionError("Unsafe television address was accepted")
        except TelevisionConfigurationError:
            pass

    print("✓ Monitoring is restricted to local television addresses")
finally:
    android_tv_module.AndroidTVRemote = original_remote

print()
print("✓ Android TV read-only television test passed")
