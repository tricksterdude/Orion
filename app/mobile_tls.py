import datetime
import hashlib
import json

from cryptography import x509
from cryptography.hazmat.primitives import hashes, serialization
from cryptography.hazmat.primitives.asymmetric import rsa
from cryptography.x509.oid import NameOID

from app.product_identity import user_data_root
from app.secure_settings import SecureSettingsStore


class MobileTlsError(RuntimeError):
    pass


# A single port can only speak plain HTTP or TLS, never both - so the
# mobile app's encrypted connection gets its own port rather than
# replacing the one the tray, Setup and every browser link already
# rely on. Defined here (not in app.api.server) so both the listener
# and the pairing payload builder in app.api.routes can import the
# same constant without an app.api.server <-> app.api.routes import
# cycle.
MOBILE_TLS_PORT = 8766


# Whether the TLS listener genuinely finished starting in this process
# - not just whether settings say it should have. A certificate problem
# must never take mobile access down entirely (see
# OrionAPIServer._start_mobile_tls_listener's own fail-open comment),
# so _require_mobile_api_token() only demands TLS once this is actually
# true; while it's false, the plain port keeps answering mobile
# requests exactly as it always has. Module-level rather than threaded
# through routes.py, the same shape secure_settings_store already uses
# for shared process state.
_tls_listener_active = False


def set_mobile_tls_listener_active(active):

    global _tls_listener_active
    _tls_listener_active = bool(active)


def mobile_tls_listener_active():

    return _tls_listener_active


# Why the TLS listener could not start, in plain words, or None. Found
# 2026-10-03: the listener's own port can be reserved by Windows the
# same way a player's can (see app/windows_port_reservations.py), and
# until then that failed without a trace.
_tls_listener_problem = None


def set_mobile_tls_listener_problem(problem):

    global _tls_listener_problem
    _tls_listener_problem = str(problem) if problem else None


def mobile_tls_listener_problem():

    return _tls_listener_problem


class MobileTlsCertificate:

    # A pairing-only identity, not a publicly trusted one - the mobile
    # app pins this exact certificate the first time it pairs (see the
    # fingerprint below), so there is no certificate authority to renew
    # against and no reason for a short lifetime. Ten years is simply
    # "long enough that nobody has to think about renewal."
    VALIDITY_DAYS = 3650

    def __init__(self, secure_settings=None, data_root=None):

        self.secure_settings = (
            secure_settings or SecureSettingsStore()
        )
        self.directory = (
            (data_root or user_data_root())
            / "data"
            / "mobile_tls"
        )

    def _generate(self):

        key = rsa.generate_private_key(
            public_exponent=65537,
            key_size=2048,
        )

        subject = issuer = x509.Name(
            [
                x509.NameAttribute(
                    NameOID.COMMON_NAME,
                    "StreamGaffer local pairing",
                ),
            ]
        )

        now = datetime.datetime.now(datetime.timezone.utc)

        certificate = (
            x509.CertificateBuilder()
            .subject_name(subject)
            .issuer_name(issuer)
            .public_key(key.public_key())
            .serial_number(x509.random_serial_number())
            .not_valid_before(
                now - datetime.timedelta(days=1)
            )
            .not_valid_after(
                now + datetime.timedelta(days=self.VALIDITY_DAYS)
            )
            .sign(key, hashes.SHA256())
        )

        cert_pem = certificate.public_bytes(
            serialization.Encoding.PEM
        ).decode("ascii")
        key_pem = key.private_bytes(
            encoding=serialization.Encoding.PEM,
            format=serialization.PrivateFormat.TraditionalOpenSSL,
            encryption_algorithm=serialization.NoEncryption(),
        ).decode("ascii")

        return cert_pem, key_pem

    def _stored_credentials(self):

        raw = self.secure_settings.get(
            SecureSettingsStore.MOBILE_TLS_CREDENTIALS
        )

        if not raw:
            return None

        try:
            payload = json.loads(raw)
        except ValueError:
            return None

        cert_pem = payload.get("cert") if isinstance(
            payload, dict
        ) else None
        key_pem = payload.get("key") if isinstance(
            payload, dict
        ) else None

        if not cert_pem or not key_pem:
            return None

        return cert_pem, key_pem

    def ensure(self):
        # Generates once per install and reuses it from then on - the
        # mobile app pins whatever it first sees, so a certificate that
        # changes on every restart would lock every already-paired app
        # out until it re-pairs.
        existing = self._stored_credentials()

        if existing is not None:
            return existing

        cert_pem, key_pem = self._generate()

        self.secure_settings.set(
            SecureSettingsStore.MOBILE_TLS_CREDENTIALS,
            json.dumps({"cert": cert_pem, "key": key_pem}),
        )

        return cert_pem, key_pem

    def materialize(self):
        # Werkzeug's ssl_context wants file paths, not PEM strings in
        # memory - written once per process start into this install's
        # own data folder (already private to this Windows user account,
        # the same trust boundary secure_settings.json itself relies on).
        cert_pem, key_pem = self.ensure()

        self.directory.mkdir(parents=True, exist_ok=True)

        cert_path = self.directory / "cert.pem"
        key_path = self.directory / "key.pem"

        cert_path.write_text(cert_pem, encoding="ascii")
        key_path.write_text(key_pem, encoding="ascii")

        return cert_path, key_path

    def fingerprint(self):
        # A SHA-256 hash of the certificate's real DER bytes (not the
        # PEM text) - handed to the mobile app during pairing so it can
        # pin this exact certificate from the very first connection,
        # rather than trusting whatever the first connection happens to
        # present.
        cert_pem, _key_pem = self.ensure()
        certificate = x509.load_pem_x509_certificate(
            cert_pem.encode("ascii")
        )
        der = certificate.public_bytes(serialization.Encoding.DER)
        return hashlib.sha256(der).hexdigest()
