import json
from pathlib import Path
from tempfile import TemporaryDirectory

from app.config_manager import ConfigManager
from app.metadata.tmdb_manager import TMDbManager
from app.secure_settings import (
    SecureSettingsError,
    SecureSettingsStore,
)


print("=" * 60)
print("SECURE SETTINGS TEST")
print("=" * 60)
print()


class TestProtector:

    def protect(self, value):

        return b"protected:" + value[::-1]

    def unprotect(self, value):

        if not value.startswith(b"protected:"):
            raise ValueError("invalid protected value")

        return value[len(b"protected:") :][::-1]


KEY = "0123456789abcdef0123456789abcdef"


with TemporaryDirectory() as directory:

    root = Path(directory)
    private_file = root / "secure_settings.json"
    store = SecureSettingsStore(
        path=private_file,
        protector=TestProtector(),
    )

    assert store.get(store.TMDB_API_KEY) is None
    assert not store.configured(store.TMDB_API_KEY)

    store.set(store.TMDB_API_KEY, KEY)

    assert store.get(store.TMDB_API_KEY) == KEY
    assert store.configured(store.TMDB_API_KEY)
    assert private_file.is_file()
    assert KEY not in private_file.read_text(
        encoding="utf-8"
    )

    payload = json.loads(
        private_file.read_text(encoding="utf-8")
    )
    assert payload["version"] == 1
    assert payload["protected_data"]

    print("✓ Private settings are encrypted and recoverable")

    lg_key = "01234567-89ab-cdef-0123-456789abcdef"
    store.set(store.LG_WEBOS_CLIENT_KEY, lg_key)
    assert store.get(store.LG_WEBOS_CLIENT_KEY) == lg_key
    assert lg_key not in private_file.read_text(encoding="utf-8")

    print("✓ LG approval keys use the same Windows-protected storage")

    android_tv_credentials = json.dumps(
        {
            "cert": (
                "-----BEGIN CERTIFICATE-----\n"
                "MIIBIjANBgkqhkiG9w0BAQEFAAOCAQ8AMIIBCgKCAQEAwJ2mvXm3\n"
                "-----END CERTIFICATE-----\n"
            ),
            "key": (
                "-----BEGIN RSA PRIVATE KEY-----\n"
                "MIIEpAIBAAKCAQEAwJ2mvXm3exampleexampleexampleexample\n"
                "-----END RSA PRIVATE KEY-----\n"
            ),
        }
    )
    store.set(
        store.ANDROID_TV_CLIENT_CREDENTIALS,
        android_tv_credentials,
    )
    assert (
        store.get(store.ANDROID_TV_CLIENT_CREDENTIALS)
        == android_tv_credentials
    )
    assert "BEGIN CERTIFICATE" not in private_file.read_text(
        encoding="utf-8"
    )

    try:
        store.set(
            store.ANDROID_TV_CLIENT_CREDENTIALS,
            json.dumps({"cert": "not a cert", "key": "not a key"}),
        )
        raise AssertionError(
            "Malformed Android TV pairing credentials were accepted"
        )
    except SecureSettingsError as error:
        assert "Android TV" in str(error)

    try:
        store.set(store.ANDROID_TV_CLIENT_CREDENTIALS, "not json")
        raise AssertionError("Non-JSON Android TV credentials were accepted")
    except SecureSettingsError as error:
        assert "Android TV" in str(error)

    print(
        "✓ Android TV pairing credentials use the same "
        "Windows-protected storage"
    )

    firebase_credentials = json.dumps(
        {
            "client_email": (
                "sender@streamgaffer-748ad.iam.gserviceaccount.com"
            ),
            "private_key": "-----BEGIN PRIVATE KEY-----\nexample\n-----END PRIVATE KEY-----\n",
            "project_id": "streamgaffer-748ad",
        }
    )
    store.set(
        store.FIREBASE_SERVICE_ACCOUNT_CREDENTIALS,
        firebase_credentials,
    )
    assert (
        store.get(store.FIREBASE_SERVICE_ACCOUNT_CREDENTIALS)
        == firebase_credentials
    )
    assert "BEGIN PRIVATE KEY" not in private_file.read_text(
        encoding="utf-8"
    )

    try:
        store.set(
            store.FIREBASE_SERVICE_ACCOUNT_CREDENTIALS,
            json.dumps({"client_email": "only-one-field@example.com"}),
        )
        raise AssertionError(
            "Incomplete Firebase service account credentials were "
            "accepted"
        )
    except SecureSettingsError as error:
        assert "Firebase" in str(error)

    try:
        store.set(store.FIREBASE_SERVICE_ACCOUNT_CREDENTIALS, "not json")
        raise AssertionError(
            "Non-JSON Firebase service account credentials were "
            "accepted"
        )
    except SecureSettingsError as error:
        assert "Firebase" in str(error)

    print(
        "✓ The Firebase service account credentials use the same "
        "Windows-protected storage as every other credential"
    )

    jellyfin_key = "fedcba9876543210fedcba9876543210"
    store.set(store.JELLYFIN_API_KEY, jellyfin_key)
    assert store.get(store.JELLYFIN_API_KEY) == jellyfin_key
    assert jellyfin_key not in private_file.read_text(encoding="utf-8")

    try:
        store.set(store.JELLYFIN_API_KEY, "not-a-key")
        raise AssertionError("Invalid Jellyfin key was accepted")
    except SecureSettingsError as error:
        assert "32-character" in str(error)

    print("✓ Jellyfin API keys use the same Windows-protected storage")

    emby_key = "0123456789abcdef0123456789abcdef"
    store.set(store.EMBY_API_KEY, emby_key)
    assert store.get(store.EMBY_API_KEY) == emby_key
    assert emby_key not in private_file.read_text(encoding="utf-8")
    # Emby's key is stored under its own name, never mixed up with
    # Jellyfin's.
    assert store.get(store.JELLYFIN_API_KEY) == jellyfin_key

    try:
        store.set(store.EMBY_API_KEY, "not-a-key")
        raise AssertionError("Invalid Emby key was accepted")
    except SecureSettingsError as error:
        assert "32-character Emby" in str(error)

    print("✓ Emby API keys use the same Windows-protected storage")

    plex_token = "y2yngKayswBWUiGazzv-"
    store.set(store.PLEX_TOKEN, plex_token)
    assert store.get(store.PLEX_TOKEN) == plex_token
    assert plex_token not in private_file.read_text(encoding="utf-8")

    try:
        store.set(store.PLEX_TOKEN, "  ")
        raise AssertionError("An empty Plex token was accepted")
    except SecureSettingsError as error:
        assert "valid Plex" in str(error)

    print("✓ Plex tokens use the same Windows-protected storage")

    kodi_password = "hunter2"
    store.set(store.KODI_PASSWORD, kodi_password)
    assert store.get(store.KODI_PASSWORD) == kodi_password
    assert kodi_password not in private_file.read_text(encoding="utf-8")

    try:
        store.set(store.KODI_PASSWORD, "")
        raise AssertionError("An empty Kodi password was accepted")
    except SecureSettingsError as error:
        assert "valid Kodi" in str(error)

    print("✓ Kodi passwords use the same Windows-protected storage")

    mobile_api_token = "a" * 43
    store.set(store.MOBILE_API_TOKEN, mobile_api_token)
    assert store.get(store.MOBILE_API_TOKEN) == mobile_api_token
    assert mobile_api_token not in private_file.read_text(encoding="utf-8")

    try:
        store.set(store.MOBILE_API_TOKEN, "too-short")
        raise AssertionError("An implausibly short mobile API token was accepted")
    except SecureSettingsError as error:
        assert "mobile app token" in str(error)

    print("✓ The mobile app token uses the same Windows-protected storage")

    store.set(store.MOBILE_API_CONNECTED, "connected")
    assert store.get(store.MOBILE_API_CONNECTED) == "connected"

    try:
        store.set(store.MOBILE_API_CONNECTED, "yes")
        raise AssertionError("An arbitrary connected value was accepted")
    except SecureSettingsError as error:
        assert "connection marker" in str(error)

    print("✓ The mobile app connected marker is a fixed value like Roku's")

    mobile_push_token = "fcm-registration-token-" + "b" * 30
    store.set(store.MOBILE_PUSH_TOKEN, mobile_push_token)
    assert store.get(store.MOBILE_PUSH_TOKEN) == mobile_push_token
    assert mobile_push_token not in private_file.read_text(encoding="utf-8")

    try:
        store.set(store.MOBILE_PUSH_TOKEN, "short")
        raise AssertionError("An implausibly short push token was accepted")
    except SecureSettingsError as error:
        assert "push token" in str(error)

    print("✓ The mobile app push token uses the same Windows-protected storage")

    try:
        store.set(store.TMDB_API_KEY, "not-a-key")
        raise AssertionError("Invalid key was accepted")
    except SecureSettingsError as error:
        assert "32-character" in str(error)

    assert store.get(store.TMDB_API_KEY) == KEY

    print("✓ Invalid TMDb keys are rejected without data loss")

    assert store.delete(store.TMDB_API_KEY)
    assert private_file.exists()
    assert store.delete(store.LG_WEBOS_CLIENT_KEY)
    assert private_file.exists()
    assert store.delete(store.ANDROID_TV_CLIENT_CREDENTIALS)
    assert private_file.exists()
    assert store.delete(store.JELLYFIN_API_KEY)
    assert private_file.exists()
    assert store.delete(store.EMBY_API_KEY)
    assert private_file.exists()
    assert store.delete(store.PLEX_TOKEN)
    assert private_file.exists()
    assert store.delete(store.KODI_PASSWORD)
    assert private_file.exists()
    assert store.delete(store.MOBILE_API_TOKEN)
    assert private_file.exists()
    assert store.delete(store.MOBILE_API_CONNECTED)
    assert private_file.exists()
    assert store.delete(store.MOBILE_PUSH_TOKEN)
    assert private_file.exists()
    assert store.delete(store.FIREBASE_SERVICE_ACCOUNT_CREDENTIALS)
    assert not private_file.exists()
    assert not store.delete(store.TMDB_API_KEY)

    print("✓ Private settings can be removed")

    private_file.write_text(
        "not valid json",
        encoding="utf-8",
    )

    try:
        store.get(store.TMDB_API_KEY)
        raise AssertionError("Corrupt data was accepted")
    except SecureSettingsError as error:
        assert "could not unlock" in str(error)

    print("✓ Corrupt private data fails closed")

with TemporaryDirectory() as directory:

    root = Path(directory)
    settings_file = root / "settings.json"
    settings_file.write_text(
        json.dumps(
            {
                "application": "Orion",
                "author": "Test",
                "tmdb": {"api_key": KEY},
            }
        ),
        encoding="utf-8",
    )
    store = SecureSettingsStore(
        path=root / "secure.json",
        protector=TestProtector(),
    )

    config = ConfigManager(
        settings_file=settings_file,
        secure_settings=store,
    )

    assert config.get("tmdb.api_key") == KEY
    assert store.get(store.TMDB_API_KEY) == KEY

    print("✓ Legacy private settings migrate into secure storage")

tmdb = TMDbManager.__new__(TMDbManager)
tmdb.api_key = None
assert tmdb.lookup_imdb("tt0133093") is None

print("✓ Missing TMDb credentials skip remote lookup safely")

with TemporaryDirectory() as directory:

    root = Path(directory)
    store = SecureSettingsStore(
        path=root / "secure_settings.json",
        protector=TestProtector(),
    )

    # Every mobile notification preference must actually be settable
    # through the real store, not just accepted by the route's own
    # fake in tests/test_mobile_settings_routes.py - MOBILE_NOTIFY_
    # WINDOW_FALLBACK was added to secure_settings.py without being
    # added to ALLOWED_KEYS or the pattern-check set, so turning it
    # off would have raised "That private setting is not supported."
    # for real users, caught only because this checks the real
    # SecureSettingsStore.validate() path a fake store cannot exercise.
    for notify_key in (
        SecureSettingsStore.MOBILE_NOTIFY_RECEIVER_DISCONNECT,
        SecureSettingsStore.MOBILE_NOTIFY_SESSION_RECAP,
        SecureSettingsStore.MOBILE_NOTIFY_CINEMA_MISMATCH,
        SecureSettingsStore.MOBILE_NOTIFY_SERVICE_UNHEALTHY,
        SecureSettingsStore.MOBILE_NOTIFY_WINDOW_FALLBACK,
    ):
        store.set(notify_key, "off")
        assert store.get(notify_key) == "off"
        store.set(notify_key, "on")
        assert store.get(notify_key) == "on"

        try:
            store.set(notify_key, "sometimes")
            raise AssertionError(
                f"{notify_key} accepted a non on/off value"
            )
        except SecureSettingsError:
            pass

    print(
        "✓ Every mobile notification preference (including "
        "window_fallback) can actually be turned on and off through "
        "the real store, not just a route-level fake"
    )

    # The registered-device list that replaced the single push token -
    # same real-store round trip as above, so a wiring mistake here
    # (ALLOWED_KEYS/validate()) is caught the same way.
    devices = json.dumps(
        [
            {
                "fcm_token": "an-android-fcm-token",
                "platform": "android",
                "device_id": None,
                "registered_at": "2026-09-30T00:00:00+00:00",
            },
            {
                "fcm_token": "an-iphone-fcm-token",
                "platform": "ios",
                "device_id": "iphone-abc",
                "registered_at": "2026-09-30T00:00:00+00:00",
            },
        ]
    )
    store.set(SecureSettingsStore.MOBILE_PUSH_DEVICES, devices)
    assert store.get(SecureSettingsStore.MOBILE_PUSH_DEVICES) == devices

    try:
        store.set(SecureSettingsStore.MOBILE_PUSH_DEVICES, "not json")
        raise AssertionError("Malformed device-list JSON was accepted")
    except SecureSettingsError as error:
        assert "registered devices" in str(error)

    try:
        store.set(
            SecureSettingsStore.MOBILE_PUSH_DEVICES,
            json.dumps([{"fcm_token": "short", "platform": "android"}]),
        )
        raise AssertionError("An implausibly short fcm_token was accepted")
    except SecureSettingsError as error:
        assert "registered devices" in str(error)

    try:
        store.set(
            SecureSettingsStore.MOBILE_PUSH_DEVICES,
            json.dumps(
                [
                    {
                        "fcm_token": "an-android-fcm-token",
                        "platform": "windows",
                    }
                ]
            ),
        )
        raise AssertionError("An unsupported platform value was accepted")
    except SecureSettingsError as error:
        assert "registered devices" in str(error)

    print(
        "✓ The registered-device list round-trips through the real "
        "store, and rejects malformed JSON, short tokens and "
        "unsupported platform values"
    )

print()
print("✓ Secure settings test passed")
