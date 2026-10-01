import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.push_notifications import (
    PushNotificationError,
    PushNotifier,
    PushSendError,
)
from app.secure_settings import SecureSettingsStore


print("=" * 60)
print("PUSH NOTIFICATIONS TEST")
print("=" * 60)
print()


class TestProtector:

    # A real SecureSettingsStore, but never touching real Windows DPAPI
    # or this machine's actual encrypted settings file - same fake
    # protector pattern tests/test_secure_settings.py uses.

    def protect(self, value):

        return b"protected:" + value[::-1]

    def unprotect(self, value):

        if not value.startswith(b"protected:"):
            raise ValueError("invalid protected value")

        return value[len(b"protected:") :][::-1]


def _isolated_secure_settings(directory):

    return SecureSettingsStore(
        path=Path(directory) / "secure_settings.json",
        protector=TestProtector(),
    )


class FakeResponse:

    def __init__(self, status_code=200, payload=None):

        self.status_code = status_code
        self._payload = payload or {}

    def raise_for_status(self):

        if self.status_code >= 400:
            # Real requests.Response.raise_for_status() attaches itself
            # to the HTTPError as .response - matched here so
            # PushNotifier can parse the FCM error body out of a failed
            # send the same way it would for a real failure.
            raise requests.HTTPError(
                f"HTTP {self.status_code}", response=self
            )

    def json(self):

        return self._payload


class FakeRequests:

    def __init__(self):

        self.calls = []
        self.token_response = FakeResponse(
            200, {"access_token": "fake-access-token", "expires_in": 3600}
        )
        self.send_response = FakeResponse(200, {})
        # Keyed by FCM token, so a broadcast() test can make one
        # device's send behave differently from another's in the same
        # call - either a FakeResponse (the token-specific HTTP
        # outcome) or an exception instance to raise instead (a
        # network-level failure, which never reaches raise_for_status).
        self.send_outcomes_by_token = {}

    def post(self, url, **kwargs):

        self.calls.append((url, kwargs))

        if url == PushNotifier.TOKEN_URI:
            return self.token_response

        token = (
            kwargs.get("json", {}).get("message", {}).get("token")
        )
        outcome = self.send_outcomes_by_token.get(token)

        if isinstance(outcome, Exception):
            raise outcome

        if outcome is not None:
            return outcome

        return self.send_response


_test_private_key = rsa.generate_private_key(
    public_exponent=65537, key_size=2048
)
_test_private_key_pem = _test_private_key.private_bytes(
    encoding=serialization.Encoding.PEM,
    format=serialization.PrivateFormat.PKCS8,
    encryption_algorithm=serialization.NoEncryption(),
).decode("ascii")

CREDENTIALS = {
    "client_email": "sender@streamgaffer-748ad.iam.gserviceaccount.com",
    "project_id": "streamgaffer-748ad",
    "private_key": _test_private_key_pem,
}


with TemporaryDirectory() as directory:

    credentials_path = Path(directory) / "firebase-service-account.json"
    credentials_path.write_text(json.dumps(CREDENTIALS), encoding="utf-8")
    secure_settings = _isolated_secure_settings(directory)

    notifier = PushNotifier(
        credentials_path=str(credentials_path),
        secure_settings=secure_settings,
    )

    loaded = notifier._load_credentials()

    assert loaded["project_id"] == "streamgaffer-748ad"

    print(
        "✓ Service account credentials load from the configured path "
        "when nothing is encrypted yet"
    )

    # First load must have migrated the plain file into encrypted
    # storage - the one thing this whole change is actually for.
    stored = secure_settings.get(
        SecureSettingsStore.FIREBASE_SERVICE_ACCOUNT_CREDENTIALS
    )
    assert stored is not None
    assert json.loads(stored)["project_id"] == "streamgaffer-748ad"

    # The source file is left in place, not deleted - migration is
    # non-destructive.
    assert credentials_path.is_file()

    print(
        "✓ The first load migrates the plain file into DPAPI-encrypted "
        "storage, the same protection every other credential gets"
    )

    credentials_path.unlink()

    reread_notifier = PushNotifier(
        credentials_path=str(credentials_path),
        secure_settings=secure_settings,
    )
    reread_credentials = reread_notifier._load_credentials()

    assert reread_credentials["project_id"] == "streamgaffer-748ad"

    print(
        "✓ Once migrated, credentials load from encrypted storage even "
        "if the original plain file is gone - it was a one-time read, "
        "not a live dependency"
    )

with TemporaryDirectory() as directory:

    incomplete_path = Path(directory) / "incomplete.json"
    incomplete_path.write_text(
        json.dumps({"client_email": "only-one-field@example.com"}),
        encoding="utf-8",
    )

    incomplete_notifier = PushNotifier(
        credentials_path=str(incomplete_path),
        secure_settings=_isolated_secure_settings(directory),
    )

    try:
        incomplete_notifier._load_credentials()
        raise AssertionError("Incomplete credentials were accepted")
    except PushNotificationError as error:
        assert "missing required fields" in str(error)

    print("✓ Credentials missing required fields are rejected")

with TemporaryDirectory() as directory:

    missing_notifier = PushNotifier(
        credentials_path=None,
        secure_settings=_isolated_secure_settings(directory),
    )
    missing_notifier._credentials_path = str(
        Path("this-path-does-not-exist.json")
    )

    try:
        missing_notifier._load_credentials()
        raise AssertionError("A missing credentials file was accepted")
    except PushNotificationError as error:
        assert "could not read" in str(error)

    print("✓ A missing credentials file fails with a clear error")

fake_requests = FakeRequests()
notifier = PushNotifier.__new__(PushNotifier)
notifier._credentials_path = None
notifier._credentials = dict(CREDENTIALS)
notifier._access_token = None
notifier._access_token_expiry = 0.0

import app.push_notifications as push_notifications_module

original_post = push_notifications_module.requests.post
push_notifications_module.requests.post = fake_requests.post

try:

    result = notifier.send(
        "a-real-fcm-registration-token",
        "StreamGaffer",
        "The receiver disconnected during playback.",
    )

    assert result is True
    assert len(fake_requests.calls) == 2

    token_url, token_kwargs = fake_requests.calls[0]
    assert token_url == PushNotifier.TOKEN_URI
    assert token_kwargs["data"]["grant_type"] == (
        "urn:ietf:params:oauth:grant-type:jwt-bearer"
    )

    send_url, send_kwargs = fake_requests.calls[1]
    assert send_url == (
        "https://fcm.googleapis.com/v1/projects/"
        "streamgaffer-748ad/messages:send"
    )
    assert send_kwargs["headers"]["Authorization"] == (
        "Bearer fake-access-token"
    )
    assert send_kwargs["json"]["message"]["token"] == (
        "a-real-fcm-registration-token"
    )
    assert send_kwargs["json"]["message"]["notification"]["title"] == (
        "StreamGaffer"
    )

    print(
        "✓ Sending exchanges the service account JWT for an access "
        "token, then posts the FCM message"
    )

    notifier.send(
        "a-second-fcm-registration-token", "StreamGaffer", "Another event."
    )

    assert len(fake_requests.calls) == 3

    print("✓ A cached access token is reused instead of re-authenticating")

    notifier._access_token_expiry = 0.0
    fake_requests.token_response = FakeResponse(
        200, {"access_token": "rotated-access-token", "expires_in": 3600}
    )

    notifier.send(
        "a-third-fcm-registration-token", "StreamGaffer", "Yet another."
    )

    assert len(fake_requests.calls) == 5
    _, rotated_kwargs = fake_requests.calls[4]
    assert rotated_kwargs["headers"]["Authorization"] == (
        "Bearer rotated-access-token"
    )

    print("✓ An expired access token is refreshed before the next send")

    fake_requests.send_response = FakeResponse(500, {})

    try:
        notifier.send(
            "a-fourth-fcm-registration-token", "StreamGaffer", "Failure."
        )
        raise AssertionError("A failed FCM send was reported as success")
    except PushNotificationError as error:
        assert "could not send" in str(error)

    print("✓ A failed FCM send raises PushNotificationError, not a crash")

    fake_requests.send_response = FakeResponse(200, {})
    fake_requests.token_response = FakeResponse(500, {})
    notifier._access_token = None
    notifier._access_token_expiry = 0.0

    try:
        notifier.send(
            "a-fifth-fcm-registration-token", "StreamGaffer", "Auth failure."
        )
        raise AssertionError("A failed token exchange was reported as success")
    except PushNotificationError as error:
        assert "could not authenticate" in str(error)

    print(
        "✓ A failed OAuth token exchange raises PushNotificationError "
        "before any send is attempted"
    )

    fake_requests.send_outcomes_by_token = {}
    fake_requests.send_response = FakeResponse(
        400, {"error": {"status": "UNREGISTERED"}}
    )
    notifier._access_token = "fake-access-token"
    notifier._access_token_expiry = time.time() + 3600

    try:
        notifier.send(
            "a-dead-fcm-registration-token", "StreamGaffer", "Dead token."
        )
        raise AssertionError("A dead-token send was reported as success")
    except PushSendError as error:
        assert error.fcm_status == "UNREGISTERED"

    print(
        "✓ A failed send exposes FCM's own error.status reason "
        "(e.g. UNREGISTERED) to the caller"
    )

    fake_requests.send_response = FakeResponse(500, {})

    try:
        notifier.send(
            "a-sixth-fcm-registration-token", "StreamGaffer", "Opaque."
        )
        raise AssertionError("A send with no error body was reported as success")
    except PushSendError as error:
        assert error.fcm_status is None

    print(
        "✓ A failure with no parseable FCM error body yields a None "
        "reason instead of crashing"
    )

finally:

    push_notifications_module.requests.post = original_post

print()

with TemporaryDirectory() as directory:

    # register_device(): the shape the mobile routes rely on - an
    # old-style call (no platform/device_id) is stored as Android, a
    # device_id or, failing that, the same fcm_token updates its
    # existing entry in place rather than duplicating it.
    secure_settings = _isolated_secure_settings(directory)
    device_notifier = PushNotifier(secure_settings=secure_settings)

    device_notifier.register_device("an-android-fcm-token")
    devices = device_notifier._load_devices()
    assert len(devices) == 1
    assert devices[0]["fcm_token"] == "an-android-fcm-token"
    assert devices[0]["platform"] == "android"
    assert devices[0]["device_id"] is None

    print(
        "✓ An old-style registration (fcm_token only) is stored as an "
        "Android device"
    )

    device_notifier.register_device(
        "an-iphone-fcm-token", platform="ios", device_id="iphone-abc"
    )
    devices = device_notifier._load_devices()
    assert len(devices) == 2

    print("✓ A second device with its own device_id is added, not merged")

    device_notifier.register_device(
        "a-rotated-iphone-fcm-token", platform="ios", device_id="iphone-abc"
    )
    devices = device_notifier._load_devices()
    assert len(devices) == 2
    iphone = next(d for d in devices if d["device_id"] == "iphone-abc")
    assert iphone["fcm_token"] == "a-rotated-iphone-fcm-token"

    print(
        "✓ Registering the same device_id again updates that device in "
        "place rather than duplicating it"
    )

    device_notifier.register_device("an-android-fcm-token")
    devices = device_notifier._load_devices()
    assert len(devices) == 2

    print(
        "✓ Registering the same fcm_token again with no device_id also "
        "updates in place"
    )

print()

with TemporaryDirectory() as directory:

    # The lazy, one-time migration of the old single MOBILE_PUSH_TOKEN
    # slot into the new device list - the same non-destructive shape
    # _load_credentials() uses for the Firebase credentials file.
    secure_settings = _isolated_secure_settings(directory)
    secure_settings.set(
        SecureSettingsStore.MOBILE_PUSH_TOKEN,
        "a-pre-existing-android-token",
    )

    migrating_notifier = PushNotifier(secure_settings=secure_settings)
    devices = migrating_notifier._load_devices()

    assert len(devices) == 1
    assert devices[0]["fcm_token"] == "a-pre-existing-android-token"
    assert devices[0]["platform"] == "android"

    # The legacy value is left in place, not deleted.
    assert secure_settings.get(SecureSettingsStore.MOBILE_PUSH_TOKEN) == (
        "a-pre-existing-android-token"
    )

    print(
        "✓ The old single push token is migrated into the device list "
        "the first time it's loaded, without being deleted"
    )

    devices_again = migrating_notifier._load_devices()
    assert len(devices_again) == 1

    print("✓ The migration only ever adds the legacy token once")

print()

with TemporaryDirectory() as directory:

    # broadcast(): every registered device gets a send, one bad token
    # never stops the others, and only FCM's own documented "this token
    # is permanently dead" reasons prune a device from the list.
    secure_settings = _isolated_secure_settings(directory)
    broadcast_notifier = PushNotifier.__new__(PushNotifier)
    broadcast_notifier._credentials_path = None
    broadcast_notifier._credentials = dict(CREDENTIALS)
    broadcast_notifier._access_token = None
    broadcast_notifier._access_token_expiry = 0.0
    broadcast_notifier._secure_settings = secure_settings

    broadcast_notifier.register_device("an-android-fcm-token")
    broadcast_notifier.register_device(
        "an-iphone-fcm-token", platform="ios", device_id="iphone-abc"
    )

    broadcast_fake_requests = FakeRequests()
    push_notifications_module.requests.post = broadcast_fake_requests.post

    try:

        broadcast_notifier.broadcast(
            "StreamGaffer",
            "Both phones should get this.",
            notification_type="test",
        )

        send_calls = [
            call
            for call in broadcast_fake_requests.calls
            if call[0] != PushNotifier.TOKEN_URI
        ]
        assert len(send_calls) == 2

        sent_tokens = {
            kwargs["json"]["message"]["token"] for _, kwargs in send_calls
        }
        assert sent_tokens == {"an-android-fcm-token", "an-iphone-fcm-token"}

        android_call = next(
            kwargs
            for _, kwargs in send_calls
            if kwargs["json"]["message"]["token"] == "an-android-fcm-token"
        )
        iphone_call = next(
            kwargs
            for _, kwargs in send_calls
            if kwargs["json"]["message"]["token"] == "an-iphone-fcm-token"
        )

        assert "apns" not in android_call["json"]["message"]
        assert iphone_call["json"]["message"]["apns"] == {
            "headers": {"apns-priority": "10"},
            "payload": {"aps": {"sound": "default"}},
        }
        assert android_call["json"]["message"]["data"] == {"type": "test"}
        assert iphone_call["json"]["message"]["data"] == {"type": "test"}

        print(
            "✓ broadcast() sends to every registered device, adds the "
            "apns block only for iOS, and includes the notification "
            "type in the data block for both"
        )

        # An UNREGISTERED token is FCM's documented "this token will
        # never work again" answer - that device must be dropped.
        broadcast_fake_requests.send_outcomes_by_token = {
            "an-android-fcm-token": FakeResponse(
                400, {"error": {"status": "UNREGISTERED"}}
            ),
        }
        broadcast_notifier._access_token_expiry = time.time() + 3600

        broadcast_notifier.broadcast(
            "StreamGaffer", "One of these will fail.", notification_type="test"
        )

        devices = broadcast_notifier._load_devices()
        assert len(devices) == 1
        assert devices[0]["fcm_token"] == "an-iphone-fcm-token"

        print(
            "✓ A device FCM reports as UNREGISTERED is removed from the "
            "registered-device list"
        )

        # Re-register the Android device, then fail it with an ordinary
        # network error (not one of FCM's documented dead-token
        # reasons) - that must NOT remove the device.
        broadcast_notifier.register_device("an-android-fcm-token")
        broadcast_fake_requests.send_outcomes_by_token = {
            "an-android-fcm-token": requests.ConnectionError(
                "network unreachable"
            ),
        }

        broadcast_notifier.broadcast(
            "StreamGaffer",
            "A transient failure shouldn't remove anything.",
            notification_type="test",
        )

        devices = broadcast_notifier._load_devices()
        tokens = {device["fcm_token"] for device in devices}
        assert tokens == {"an-android-fcm-token", "an-iphone-fcm-token"}

        print(
            "✓ A network error (not an FCM-documented dead-token "
            "reason) leaves the device registered"
        )

        # With every device deleted, broadcast() has nothing to send to
        # and raises plainly, the same message the old "no token
        # registered" check used to give the mobile-settings route.
        broadcast_fake_requests.send_outcomes_by_token = {}

        with TemporaryDirectory() as empty_directory:

            empty_notifier = PushNotifier(
                secure_settings=_isolated_secure_settings(empty_directory)
            )

            try:
                empty_notifier.broadcast(
                    "StreamGaffer", "Nobody is registered."
                )
                raise AssertionError(
                    "Broadcasting with no registered devices was "
                    "reported as success"
                )
            except PushNotificationError as error:
                assert "No push token is registered yet." in str(error)

        print(
            "✓ Broadcasting with no registered devices raises plainly "
            "instead of silently doing nothing"
        )

    finally:

        push_notifications_module.requests.post = original_post

print()
print("✓ Push notifications test passed")
