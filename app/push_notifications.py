import json
import os
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

import jwt
import requests

from app.product_identity import firebase_service_account_path
from app.secure_settings import SecureSettingsError, SecureSettingsStore


class PushNotificationError(RuntimeError):
    pass


class PushSendError(PushNotificationError):
    """Raised by send() when FCM's HTTP v1 API answers with an HTTP
    error. Carries the documented error.status string from the
    response body (e.g. "UNREGISTERED", "INVALID_ARGUMENT",
    "UNAVAILABLE") when one was present, so a caller like broadcast()
    can tell a permanently dead token apart from a merely transient
    failure (network error, rate limiting, an auth problem, ...)
    without having to re-parse the FCM response itself.
    """

    def __init__(self, message, fcm_status=None):

        super().__init__(message)
        self.fcm_status = fcm_status


def _running_from_tests():
    """True when the program being run is one of the project's own test
    scripts (anything in a folder called tests).

    Found 6 October 2026: a development checkout holding a real phone
    registration and real push credentials sent real notifications to
    Richard's phone every time the test suite ran ("You watched The Matrix",
    "didn't switch as expected") - the tests use sample films and sample
    mismatches. Real sends are refused while tests run unless explicitly
    allowed with STREAMGAFFER_ALLOW_PUSH_IN_TESTS=1.
    """

    if os.environ.get("STREAMGAFFER_ALLOW_PUSH_IN_TESTS") == "1":
        return False

    try:
        return Path(sys.argv[0]).resolve().parent.name.casefold() == "tests"
    except (OSError, ValueError, IndexError):
        return False


class PushNotifier:

    TOKEN_URI = "https://oauth2.googleapis.com/token"
    SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
    TOKEN_LIFETIME_SECONDS = 3600
    # Refresh a little before real expiry so a send never races it.
    TOKEN_REFRESH_MARGIN_SECONDS = 300
    REQUEST_TIMEOUT_SECONDS = 10
    # FCM HTTP v1's own documented error.status values for "this
    # registration token will never work again" - the only reasons
    # broadcast() treats as safe to prune from the registered-device
    # list. Anything else (a network error, UNAVAILABLE, an auth
    # failure, rate limiting, ...) is transient and must not remove a
    # device just because one send happened to fail.
    DEAD_TOKEN_STATUSES = frozenset({"UNREGISTERED", "INVALID_ARGUMENT"})

    def __init__(self, credentials_path=None, secure_settings=None):

        self._credentials_path = credentials_path
        # A notifier built on the real saved settings (the app's own, or a
        # test's careless default) never reaches the phone from a test.
        # Tests that give it their own settings are unaffected.
        self._block_real_sends = (
            secure_settings is None and _running_from_tests()
        )
        self._secure_settings = secure_settings or SecureSettingsStore()
        self._credentials = None
        self._access_token = None
        self._access_token_expiry = 0.0

    def _load_credentials(self):

        if self._credentials is not None:
            return self._credentials

        stored = self._secure_settings.get(
            SecureSettingsStore.FIREBASE_SERVICE_ACCOUNT_CREDENTIALS
        )

        if stored:

            try:
                credentials = json.loads(stored)
            except ValueError as error:
                raise PushNotificationError(
                    "StreamGaffer's saved Firebase credentials are "
                    "corrupt."
                ) from error

            self._credentials = credentials

            return credentials

        # Nothing encrypted yet - fall back to the plain configured
        # file (STREAMGAFFER_FIREBASE_CREDENTIALS / legacy
        # ORION_FIREBASE_CREDENTIALS) and migrate it into the same
        # DPAPI-encrypted storage every other credential in the app
        # already uses, so the private key stops sitting on disk in
        # plain text after this first successful load. The source
        # file is left in place rather than deleted - the same
        # non-destructive posture
        # migrate_legacy_sound_volume_tools() already uses elsewhere -
        # so a failed or not-yet-run migration never loses the only
        # copy.
        path = self._credentials_path or firebase_service_account_path()

        if not path:
            raise PushNotificationError(
                "No Firebase service account credentials are configured."
            )

        try:
            with open(path, "r", encoding="utf-8") as credentials_file:
                credentials = json.loads(credentials_file.read())
        except (OSError, ValueError) as error:
            raise PushNotificationError(
                "StreamGaffer could not read the Firebase service "
                "account credentials."
            ) from error

        for key in ("client_email", "private_key", "project_id"):
            if not credentials.get(key):
                raise PushNotificationError(
                    "The Firebase service account credentials are "
                    "missing required fields."
                )

        try:
            self._secure_settings.set(
                SecureSettingsStore.FIREBASE_SERVICE_ACCOUNT_CREDENTIALS,
                json.dumps(credentials),
            )
        except SecureSettingsError:
            # Migrating into encrypted storage is a courtesy, not a
            # requirement for this send to work - if it fails (DPAPI
            # unavailable, disk full, whatever), the plain file still
            # works exactly as it always has, so this must not block
            # the notification a caller is actually waiting on.
            pass

        self._credentials = credentials

        return credentials

    def _access_token_value(self):

        now = time.time()

        if (
            self._access_token
            and now
            < self._access_token_expiry - self.TOKEN_REFRESH_MARGIN_SECONDS
        ):
            return self._access_token

        credentials = self._load_credentials()

        assertion = jwt.encode(
            {
                "iss": credentials["client_email"],
                "scope": self.SCOPE,
                "aud": self.TOKEN_URI,
                "iat": int(now),
                "exp": int(now) + self.TOKEN_LIFETIME_SECONDS,
            },
            credentials["private_key"],
            algorithm="RS256",
        )

        try:
            response = requests.post(
                self.TOKEN_URI,
                data={
                    "grant_type": (
                        "urn:ietf:params:oauth:grant-type:jwt-bearer"
                    ),
                    "assertion": assertion,
                },
                timeout=self.REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
            payload = response.json()
            access_token = payload["access_token"]
        except (requests.RequestException, ValueError, KeyError) as error:
            raise PushNotificationError(
                "StreamGaffer could not authenticate with Firebase."
            ) from error

        self._access_token = access_token
        self._access_token_expiry = now + float(
            payload.get("expires_in", self.TOKEN_LIFETIME_SECONDS)
        )

        return access_token

    def send(self, fcm_token, title, body, platform=None, data=None):

        if getattr(self, "_block_real_sends", False):
            raise PushNotificationError(
                "Push notifications are not sent while tests run."
            )

        credentials = self._load_credentials()
        access_token = self._access_token_value()

        url = (
            "https://fcm.googleapis.com/v1/projects/"
            f"{credentials['project_id']}/messages:send"
        )

        message = {
            "token": fcm_token,
            "notification": {
                "title": title,
                "body": body,
            },
        }

        # Android's message shape must stay byte-for-byte what it is
        # today - the apns block is only meaningful to iOS devices, and
        # only added for one.
        if platform == "ios":
            message["apns"] = {
                "headers": {"apns-priority": "10"},
                "payload": {"aps": {"sound": "default"}},
            }

        if data:
            message["data"] = {
                str(key): str(value) for key, value in data.items()
            }

        try:
            response = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json",
                },
                json={"message": message},
                timeout=self.REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
        except requests.RequestException as error:
            raise PushSendError(
                "StreamGaffer could not send the push notification.",
                fcm_status=self._fcm_error_status(error),
            ) from error

        return True

    @staticmethod
    def _fcm_error_status(error):

        # FCM HTTP v1 documents its error body as
        # {"error": {"status": "UNREGISTERED", ...}} - when the
        # response carried one, hand the reason back to the caller
        # instead of discarding it the way a bare raise_for_status()
        # would. Any response shape that doesn't match (a non-JSON
        # body, a network error with no response at all, ...) just
        # yields None rather than raising a second exception out of
        # error handling itself.
        response = getattr(error, "response", None)

        if response is None:
            return None

        try:
            payload = response.json()
        except ValueError:
            return None

        if not isinstance(payload, dict):
            return None

        return (payload.get("error") or {}).get("status")

    def _load_devices(self):

        stored = self._secure_settings.get(
            SecureSettingsStore.MOBILE_PUSH_DEVICES
        )
        devices = []

        if stored:

            try:
                parsed = json.loads(stored)
            except ValueError:
                parsed = None

            if isinstance(parsed, list):
                devices = [
                    entry for entry in parsed if isinstance(entry, dict)
                ]

        # Lazy, one-time migration of the old single-token slot into
        # the new list - the same non-destructive shape
        # _load_credentials() above already uses for the Firebase
        # credentials file: the legacy value is left in place, not
        # deleted, so a failed or not-yet-run migration never loses the
        # only copy, and it is only ever added once (checked on every
        # load, rather than via a separate migration step or startup
        # hook) because this method is the only place anything reads
        # the device list from.
        legacy_token = self._secure_settings.get(
            SecureSettingsStore.MOBILE_PUSH_TOKEN
        )

        if legacy_token and not any(
            device.get("fcm_token") == legacy_token for device in devices
        ):
            devices.append(
                {
                    "fcm_token": legacy_token,
                    "platform": "android",
                    "device_id": None,
                    "registered_at": None,
                }
            )

            try:
                self._save_devices(devices)
            except SecureSettingsError:
                # Migrating into the new list is a courtesy, not a
                # requirement for this call to work - if it fails, the
                # legacy token is still found and migrated again on the
                # next load.
                pass

        return devices

    def _save_devices(self, devices):

        self._secure_settings.set(
            SecureSettingsStore.MOBILE_PUSH_DEVICES,
            json.dumps(devices),
        )

    def register_device(self, fcm_token, platform=None, device_id=None):

        fcm_token = str(fcm_token or "").strip()
        platform = "ios" if platform == "ios" else "android"
        device_id = str(device_id or "").strip() or None

        devices = self._load_devices()

        if device_id is not None:
            existing_index = next(
                (
                    index
                    for index, device in enumerate(devices)
                    if device.get("device_id") == device_id
                ),
                None,
            )
        else:
            existing_index = next(
                (
                    index
                    for index, device in enumerate(devices)
                    if device.get("device_id") is None
                    and device.get("fcm_token") == fcm_token
                ),
                None,
            )

        entry = {
            "fcm_token": fcm_token,
            "platform": platform,
            "device_id": device_id,
            "registered_at": datetime.now(timezone.utc).isoformat(
                timespec="seconds"
            ),
        }

        if existing_index is None:
            devices.append(entry)
        else:
            devices[existing_index] = entry

        self._save_devices(devices)

        return entry

    def _forget_legacy_token(self, fcm_token):
        # The old single-token slot is migrated into the device list but
        # deliberately left in place. Once FCM says that token is dead,
        # leaving it would add it straight back on the next load.
        try:
            if (
                fcm_token
                and self._secure_settings.get(
                    SecureSettingsStore.MOBILE_PUSH_TOKEN
                )
                == fcm_token
            ):
                self._secure_settings.delete(
                    SecureSettingsStore.MOBILE_PUSH_TOKEN
                )
        except Exception:
            pass

    def broadcast(self, title, body, notification_type=None):

        devices = self._load_devices()

        if not devices:
            raise PushNotificationError(
                "No push token is registered yet."
            )

        data = {"type": notification_type} if notification_type else None
        remaining_devices = []
        any_sent = False
        last_error = None

        for device in devices:

            fcm_token = device.get("fcm_token")
            platform = device.get("platform") or "android"

            try:
                self.send(
                    fcm_token,
                    title,
                    body,
                    platform=platform,
                    data=data,
                )
            except PushSendError as error:
                last_error = error

                # Only FCM's own documented "this token is permanently
                # dead" reasons drop a device from the list - a network
                # error, an auth failure, rate limiting or anything
                # else undocumented is treated as transient, and the
                # device stays registered so the next broadcast tries
                # it again.
                if error.fcm_status in self.DEAD_TOKEN_STATUSES:
                    self._forget_legacy_token(fcm_token)
                    continue

                remaining_devices.append(device)
            except PushNotificationError as error:
                last_error = error
                remaining_devices.append(device)
            else:
                any_sent = True
                remaining_devices.append(device)

        if len(remaining_devices) != len(devices):

            try:
                self._save_devices(remaining_devices)
            except SecureSettingsError:
                pass

        if not any_sent:
            raise last_error or PushNotificationError(
                "StreamGaffer could not send the push notification."
            )

        return True


push_notifier = PushNotifier()
