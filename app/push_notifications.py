import json
import time

import jwt
import requests

from app.product_identity import firebase_service_account_path
from app.secure_settings import SecureSettingsError, SecureSettingsStore


class PushNotificationError(RuntimeError):
    pass


class PushNotifier:

    TOKEN_URI = "https://oauth2.googleapis.com/token"
    SCOPE = "https://www.googleapis.com/auth/firebase.messaging"
    TOKEN_LIFETIME_SECONDS = 3600
    # Refresh a little before real expiry so a send never races it.
    TOKEN_REFRESH_MARGIN_SECONDS = 300
    REQUEST_TIMEOUT_SECONDS = 10

    def __init__(self, credentials_path=None, secure_settings=None):

        self._credentials_path = credentials_path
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

    def send(self, fcm_token, title, body):

        credentials = self._load_credentials()
        access_token = self._access_token_value()

        url = (
            "https://fcm.googleapis.com/v1/projects/"
            f"{credentials['project_id']}/messages:send"
        )

        try:
            response = requests.post(
                url,
                headers={
                    "Authorization": f"Bearer {access_token}",
                    "Content-Type": "application/json",
                },
                json={
                    "message": {
                        "token": fcm_token,
                        "notification": {
                            "title": title,
                            "body": body,
                        },
                    }
                },
                timeout=self.REQUEST_TIMEOUT_SECONDS,
            )
            response.raise_for_status()
        except requests.RequestException as error:
            raise PushNotificationError(
                "StreamGaffer could not send the push notification."
            ) from error

        return True


push_notifier = PushNotifier()
