import json
from pathlib import Path
from tempfile import TemporaryDirectory

import requests
from cryptography.hazmat.primitives import serialization
from cryptography.hazmat.primitives.asymmetric import rsa

from app.push_notifications import PushNotificationError, PushNotifier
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
            raise requests.HTTPError(f"HTTP {self.status_code}")

    def json(self):

        return self._payload


class FakeRequests:

    def __init__(self):

        self.calls = []
        self.token_response = FakeResponse(
            200, {"access_token": "fake-access-token", "expires_in": 3600}
        )
        self.send_response = FakeResponse(200, {})

    def post(self, url, **kwargs):

        self.calls.append((url, kwargs))

        if url == PushNotifier.TOKEN_URI:
            return self.token_response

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

finally:

    push_notifications_module.requests.post = original_post

print()
print("✓ Push notifications test passed")
