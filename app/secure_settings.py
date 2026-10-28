import base64
import json
import os
import re
import threading
import uuid
from pathlib import Path

from app.product_identity import user_data_root
from app.security.windows_dpapi import (
    WindowsDataProtector,
)


class SecureSettingsError(RuntimeError):
    pass


# Many parts of the app each hold their own SecureSettingsStore, and the
# web server runs requests on several threads, so the one lock has to be
# shared by every instance. Without it two saves at once could each read
# the old file and the second would silently undo the first, or collide
# on the temporary file and fail with "could not save".
_STORE_LOCK = threading.RLock()


class SecureSettingsStore:

    TMDB_API_KEY = "tmdb.api_key"
    LG_WEBOS_CLIENT_KEY = "lg_webos.client_key"
    ANDROID_TV_CLIENT_CREDENTIALS = "android_tv.client_credentials"
    SAMSUNG_TIZEN_TOKEN = "samsung_tizen.token"
    ROKU_CONFIRMED = "roku.confirmed"
    VIZIO_AUTH_TOKEN = "vizio_smartcast.auth_token"
    PJLINK_CONFIRMED = "pjlink.confirmed"
    JELLYFIN_API_KEY = "jellyfin.api_key"
    EMBY_API_KEY = "emby.api_key"
    PLEX_TOKEN = "plex.token"
    KODI_PASSWORD = "kodi.password"
    VLC_PASSWORD = "vlc.password"
    MOBILE_API_TOKEN = "mobile_api.token"
    # Random signing secret for the Playback history delete forms, so
    # a form opened before a restart still works after it (see
    # app/api/routes.py, _history_signing_key). Not user-entered.
    HISTORY_FORM_SECRET = "history.form_secret"
    MOBILE_PUSH_TOKEN = "mobile_api.push_token"
    # The registered-devices list that replaced the single push token
    # above (kept, unused for new writes, so an existing Android install
    # migrated from it still has its original value on disk). Same
    # one-JSON-blob-per-slot shape as FIREBASE_SERVICE_ACCOUNT_CREDENTIALS/
    # MOBILE_TLS_CREDENTIALS below: a list of
    # {fcm_token, platform, device_id, registered_at} objects rather than
    # a single token, so it is kept as its own serialised JSON blob
    # rather than split across several keys.
    MOBILE_PUSH_DEVICES = "mobile_api.push_devices"
    MOBILE_NOTIFY_RECEIVER_DISCONNECT = (
        "mobile_api.notify_receiver_disconnect"
    )
    MOBILE_NOTIFY_SESSION_RECAP = "mobile_api.notify_session_recap"
    MOBILE_NOTIFY_CINEMA_MISMATCH = (
        "mobile_api.notify_cinema_mismatch"
    )
    MOBILE_NOTIFY_SERVICE_UNHEALTHY = (
        "mobile_api.notify_service_unhealthy"
    )
    MOBILE_NOTIFY_WINDOW_FALLBACK = (
        "mobile_api.notify_window_fallback"
    )
    # The whole Firebase service-account JSON document, stored as one
    # string like every other secret here - unlike the others, this
    # one is a multi-field credential (client_email/private_key/
    # project_id, plus whatever else Firebase includes), not a single
    # token, so it is kept as its own serialised JSON blob rather than
    # split across several keys.
    FIREBASE_SERVICE_ACCOUNT_CREDENTIALS = (
        "firebase.service_account_credentials"
    )
    # This PC's own self-signed identity for the mobile app's encrypted
    # connection (see app/mobile_tls.py) - generated once per install,
    # never shared with anyone but the mobile app itself during pairing.
    # Same JSON-with-both-PEM-blocks shape as Android TV's credentials
    # above, for the same reason: a cert/key pair, not one token.
    MOBILE_TLS_CREDENTIALS = "mobile_api.tls_credentials"
    TMDB_KEY_PATTERN = re.compile(
        r"^[0-9a-f]{32}$",
        re.IGNORECASE,
    )
    LG_CLIENT_KEY_PATTERN = re.compile(r"^[A-Za-z0-9._:-]{8,256}$")
    # The Android TV Remote protocol's client identity is a self-signed
    # cert/key pair rather than a single opaque token, so this is stored
    # as JSON with both PEM blocks rather than matched against one pattern.
    ANDROID_TV_CERT_PATTERN = re.compile(
        r"^-----BEGIN CERTIFICATE-----\r?\n"
        r"(?:[A-Za-z0-9+/=]+\r?\n)+"
        r"-----END CERTIFICATE-----\r?\n?$"
    )
    ANDROID_TV_KEY_PATTERN = re.compile(
        r"^-----BEGIN (?:RSA )?PRIVATE KEY-----\r?\n"
        r"(?:[A-Za-z0-9+/=]+\r?\n)+"
        r"-----END (?:RSA )?PRIVATE KEY-----\r?\n?$"
    )
    # Same shape as the Android TV patterns above - a self-signed
    # cert/key pair, just this PC's own identity rather than a
    # remembered television's.
    MOBILE_TLS_CERT_PATTERN = ANDROID_TV_CERT_PATTERN
    MOBILE_TLS_KEY_PATTERN = ANDROID_TV_KEY_PATTERN
    # The Samsung Tizen WebSocket API generates this token itself (an
    # 8-digit number) rather than accepting a client-chosen key.
    SAMSUNG_TIZEN_TOKEN_PATTERN = re.compile(r"^[0-9]{1,10}$")
    # Roku's ECP has no real pairing credential to store - this is a
    # fixed, non-secret marker written once a connectivity check has
    # confirmed a real Roku TV answers at the configured address.
    ROKU_CONFIRMED_PATTERN = re.compile(r"^confirmed$")
    # Vizio's SmartCast AUTH_TOKEN has no published fixed format -
    # loosely bound (like Plex's token) to reject obvious garbage
    # rather than matched against an exact shape.
    VIZIO_AUTH_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{4,64}$")
    # PJLink has no persistent pairing credential either (see
    # app/televisions/pjlink.py's class docstring for why) - same fixed,
    # non-secret marker as Roku.
    PJLINK_CONFIRMED_PATTERN = re.compile(r"^confirmed$")
    JELLYFIN_KEY_PATTERN = re.compile(
        r"^[0-9a-f]{32}$",
        re.IGNORECASE,
    )
    # Emby API keys created in its dashboard are 32 hex characters, the
    # same shape as Jellyfin's.
    EMBY_KEY_PATTERN = re.compile(
        r"^[0-9a-f]{32}$",
        re.IGNORECASE,
    )
    # Plex's X-Plex-Token doesn't follow a fixed length or a
    # published spec, unlike Jellyfin's 32-character hex API key -
    # bound it loosely enough to accept real tokens while still
    # rejecting obvious garbage (whitespace, URLs, etc.).
    PLEX_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{10,64}$")
    # Kodi's webserver password is an arbitrary user-chosen string with
    # no published format - only reject empty values and stray control
    # characters, not specific character sets.
    KODI_PASSWORD_PATTERN = re.compile(r"^[\x20-\x7E]{1,256}$")
    # VLC's web interface password is likewise an arbitrary user-chosen
    # string with no published format.
    VLC_PASSWORD_PATTERN = re.compile(r"^[\x20-\x7E]{1,256}$")
    # StreamGaffer's own credential for the mobile app, generated by
    # routes.py's _generate_mobile_api_token() (a fixed-length random
    # string from an alphabet that excludes easily-confused characters
    # - 0/O, 1/l/I - since someone occasionally has to read or type this
    # one by hand) - unlike every other key above, this authenticates a
    # caller of StreamGaffer's own API rather than storing a credential
    # for some other device/service. It must survive a restart (the
    # routes.py per-purpose tokens do not), which is why it lives here
    # instead. The range below is wide enough to also accept an older
    # secrets.token_urlsafe(32) token already stored before this change.
    MOBILE_API_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
    HISTORY_FORM_SECRET_PATTERN = re.compile(r"^[A-Za-z0-9_-]{32,64}$")
    MOBILE_API_CONNECTED = "mobile_api.connected"
    # Same fixed, non-secret marker idiom as Roku/PJLink above, but for
    # "has a real app ever successfully used the current token" rather
    # than device reachability. Cleared whenever the token is
    # regenerated, since a fresh token has never been used yet.
    MOBILE_API_CONNECTED_PATTERN = re.compile(r"^connected$")
    # FCM device tokens have no published fixed format or length -
    # loosely bound like Plex/Vizio's own tokens above, just wide
    # enough to reject obvious garbage.
    MOBILE_PUSH_TOKEN_PATTERN = re.compile(r"^[A-Za-z0-9_:.\-]{16,4096}$")
    # Per-notification-type opt-outs - "on"/"off" rather than presence
    # meaning true, since a preference genuinely needs both explicit
    # states, not just "has this ever been set".
    MOBILE_NOTIFY_PATTERN = re.compile(r"^(on|off)$")
    ALLOWED_KEYS = {
        TMDB_API_KEY,
        LG_WEBOS_CLIENT_KEY,
        ANDROID_TV_CLIENT_CREDENTIALS,
        SAMSUNG_TIZEN_TOKEN,
        ROKU_CONFIRMED,
        VIZIO_AUTH_TOKEN,
        PJLINK_CONFIRMED,
        JELLYFIN_API_KEY,
        EMBY_API_KEY,
        PLEX_TOKEN,
        KODI_PASSWORD,
        VLC_PASSWORD,
        MOBILE_API_TOKEN,
        HISTORY_FORM_SECRET,
        MOBILE_API_CONNECTED,
        MOBILE_PUSH_TOKEN,
        MOBILE_PUSH_DEVICES,
        MOBILE_NOTIFY_RECEIVER_DISCONNECT,
        MOBILE_NOTIFY_SESSION_RECAP,
        MOBILE_NOTIFY_CINEMA_MISMATCH,
        MOBILE_NOTIFY_SERVICE_UNHEALTHY,
        MOBILE_NOTIFY_WINDOW_FALLBACK,
        FIREBASE_SERVICE_ACCOUNT_CREDENTIALS,
        MOBILE_TLS_CREDENTIALS,
    }

    def __init__(self, path=None, protector=None):

        self.path = Path(
            path
            or user_data_root() / "data" / "secure_settings.json"
        )
        self.protector = (
            protector
            or WindowsDataProtector()
        )

    @classmethod
    def validate(cls, key, value):

        value = str(value or "").strip()

        if key not in cls.ALLOWED_KEYS:
            raise SecureSettingsError(
                "That private setting is not supported."
            )

        if (
            key == cls.TMDB_API_KEY
            and not cls.TMDB_KEY_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "Enter a valid 32-character TMDb API key."
            )

        if (
            key == cls.LG_WEBOS_CLIENT_KEY
            and not cls.LG_CLIENT_KEY_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "The LG television pairing key is invalid."
            )

        if key == cls.ANDROID_TV_CLIENT_CREDENTIALS:

            try:
                payload = json.loads(value)
            except ValueError as error:
                raise SecureSettingsError(
                    "The Android TV pairing credentials are invalid."
                ) from error

            cert = (
                str(payload.get("cert") or "")
                if isinstance(payload, dict)
                else ""
            )
            key_pem = (
                str(payload.get("key") or "")
                if isinstance(payload, dict)
                else ""
            )

            if not cls.ANDROID_TV_CERT_PATTERN.fullmatch(
                cert
            ) or not cls.ANDROID_TV_KEY_PATTERN.fullmatch(key_pem):
                raise SecureSettingsError(
                    "The Android TV pairing credentials are invalid."
                )

        if key == cls.MOBILE_TLS_CREDENTIALS:

            try:
                payload = json.loads(value)
            except ValueError as error:
                raise SecureSettingsError(
                    "The mobile app's TLS credentials are invalid."
                ) from error

            cert = (
                str(payload.get("cert") or "")
                if isinstance(payload, dict)
                else ""
            )
            key_pem = (
                str(payload.get("key") or "")
                if isinstance(payload, dict)
                else ""
            )

            if not cls.MOBILE_TLS_CERT_PATTERN.fullmatch(
                cert
            ) or not cls.MOBILE_TLS_KEY_PATTERN.fullmatch(key_pem):
                raise SecureSettingsError(
                    "The mobile app's TLS credentials are invalid."
                )

        if (
            key == cls.SAMSUNG_TIZEN_TOKEN
            and not cls.SAMSUNG_TIZEN_TOKEN_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "The Samsung television pairing token is invalid."
            )

        if (
            key == cls.ROKU_CONFIRMED
            and not cls.ROKU_CONFIRMED_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "The Roku television pairing marker is invalid."
            )

        if (
            key == cls.VIZIO_AUTH_TOKEN
            and not cls.VIZIO_AUTH_TOKEN_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "The Vizio television pairing token is invalid."
            )

        if (
            key == cls.PJLINK_CONFIRMED
            and not cls.PJLINK_CONFIRMED_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "The projector pairing marker is invalid."
            )

        if (
            key == cls.JELLYFIN_API_KEY
            and not cls.JELLYFIN_KEY_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "Enter a valid 32-character Jellyfin API key."
            )

        if (
            key == cls.EMBY_API_KEY
            and not cls.EMBY_KEY_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "Enter a valid 32-character Emby API key."
            )

        if (
            key == cls.PLEX_TOKEN
            and not cls.PLEX_TOKEN_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "Enter a valid Plex authentication token."
            )

        if (
            key == cls.KODI_PASSWORD
            and not cls.KODI_PASSWORD_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "Enter a valid Kodi webserver password."
            )

        if (
            key == cls.VLC_PASSWORD
            and not cls.VLC_PASSWORD_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "Enter a valid VLC web interface password."
            )

        if (
            key == cls.MOBILE_API_TOKEN
            and not cls.MOBILE_API_TOKEN_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "The mobile app token is invalid."
            )

        if (
            key == cls.HISTORY_FORM_SECRET
            and not cls.HISTORY_FORM_SECRET_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "The history form secret is invalid."
            )

        if (
            key == cls.MOBILE_API_CONNECTED
            and not cls.MOBILE_API_CONNECTED_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "The mobile app connection marker is invalid."
            )

        if (
            key == cls.MOBILE_PUSH_TOKEN
            and not cls.MOBILE_PUSH_TOKEN_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "The mobile app push token is invalid."
            )

        if key == cls.MOBILE_PUSH_DEVICES:

            try:
                payload = json.loads(value)
            except ValueError as error:
                raise SecureSettingsError(
                    "The mobile app's registered devices are invalid."
                ) from error

            if not isinstance(payload, list):
                raise SecureSettingsError(
                    "The mobile app's registered devices are invalid."
                )

            for entry in payload:

                if not isinstance(entry, dict):
                    raise SecureSettingsError(
                        "The mobile app's registered devices are invalid."
                    )

                token = str(entry.get("fcm_token") or "")

                if not cls.MOBILE_PUSH_TOKEN_PATTERN.fullmatch(token):
                    raise SecureSettingsError(
                        "The mobile app's registered devices are invalid."
                    )

                platform = entry.get("platform")

                if platform is not None and platform not in (
                    "ios",
                    "android",
                ):
                    raise SecureSettingsError(
                        "The mobile app's registered devices are invalid."
                    )

        if (
            key
            in {
                cls.MOBILE_NOTIFY_RECEIVER_DISCONNECT,
                cls.MOBILE_NOTIFY_SESSION_RECAP,
                cls.MOBILE_NOTIFY_CINEMA_MISMATCH,
                cls.MOBILE_NOTIFY_SERVICE_UNHEALTHY,
                cls.MOBILE_NOTIFY_WINDOW_FALLBACK,
            }
            and not cls.MOBILE_NOTIFY_PATTERN.fullmatch(value)
        ):
            raise SecureSettingsError(
                "A notification preference must be 'on' or 'off'."
            )

        if key == cls.FIREBASE_SERVICE_ACCOUNT_CREDENTIALS:

            try:
                payload = json.loads(value)
            except ValueError as error:
                raise SecureSettingsError(
                    "The Firebase service account credentials are "
                    "invalid."
                ) from error

            if not isinstance(payload, dict) or not all(
                payload.get(field)
                for field in (
                    "client_email",
                    "private_key",
                    "project_id",
                )
            ):
                raise SecureSettingsError(
                    "The Firebase service account credentials are "
                    "missing required fields."
                )

        return value

    def _read(self):

        if not self.path.is_file():
            return {}

        try:
            payload = json.loads(
                self.path.read_text(encoding="utf-8")
            )
            protected = base64.b64decode(
                payload["protected_data"],
                validate=True,
            )
            settings = json.loads(
                self.protector.unprotect(
                    protected
                ).decode("utf-8")
            )

            if not isinstance(settings, dict):
                raise ValueError("invalid settings")

            return {
                key: str(value)
                for key, value in settings.items()
                if key in self.ALLOWED_KEYS
            }
        except Exception as error:
            raise SecureSettingsError(
                "StreamGaffer could not unlock its private settings."
            ) from error

    def _write(self, settings):

        try:
            protected = self.protector.protect(
                json.dumps(
                    settings,
                    sort_keys=True,
                ).encode("utf-8")
            )
            payload = {
                "version": 1,
                "protected_data": base64.b64encode(
                    protected
                ).decode("ascii"),
            }

            self.path.parent.mkdir(
                parents=True,
                exist_ok=True,
            )
            temporary = self.path.with_suffix(
                self.path.suffix + f".{uuid.uuid4().hex}.tmp"
            )
            try:
                temporary.write_text(
                    json.dumps(payload, indent=2) + "\n",
                    encoding="utf-8",
                )
                os.replace(temporary, self.path)
            finally:
                try:
                    temporary.unlink()
                except OSError:
                    pass
        except SecureSettingsError:
            raise
        except Exception as error:
            raise SecureSettingsError(
                "StreamGaffer could not save its private settings."
            ) from error

    def get(self, key, default=None):

        if key not in self.ALLOWED_KEYS:
            return default

        with _STORE_LOCK:
            return self._read().get(key, default)

    def set(self, key, value):

        value = self.validate(key, value)

        with _STORE_LOCK:
            settings = self._read()
            settings[key] = value
            self._write(settings)

    def delete(self, key):

        with _STORE_LOCK:
            settings = self._read()

            if key not in settings:
                return False

            del settings[key]

            if settings:
                self._write(settings)
            elif self.path.exists():
                self.path.unlink()

            return True

    def configured(self, key):

        return bool(self.get(key))
