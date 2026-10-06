import datetime
import hashlib
import json
import ssl
import tempfile
from pathlib import Path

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
# - not just whether settings say it should have. Kept for status and
# diagnostics only. It used to decide whether the plain port still
# accepted the phone ("fail open": a certificate or port problem
# quietly sent the phone's key back to travelling unencrypted). Two
# independent reviews on 2026-10-05 (Codex, Cursor) both flagged that,
# and Richard chose to close it: the mobile API is refused over the
# plain port whatever state the listener is in - see
# _require_mobile_api_token() in app/api/routes.py. A listener that
# cannot start now means the phone apps cannot connect, and
# Diagnostics says why (mobile_tls_listener_problem below).
_tls_listener_active = False

# Only automated tests may turn this on. They drive the mobile routes
# through Flask's test client, which makes plain requests; nothing in
# the running app ever sets it, and no setting or request can.
_plain_mobile_allowed_for_tests = False


def allow_plain_mobile_for_tests(allowed=True):

    global _plain_mobile_allowed_for_tests
    _plain_mobile_allowed_for_tests = bool(allowed)


def plain_mobile_allowed_for_tests():

    return _plain_mobile_allowed_for_tests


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

    def remove_stored_files(self):
        # Earlier versions wrote the private key to data/mobile_tls/key.pem
        # on every start and never removed it. On a source install under a
        # shared folder Windows lets every local account read it (found
        # 6 October 2026 in a review). Nothing reads those files any more.
        for name in ("key.pem", "cert.pem"):
            try:
                (self.directory / name).unlink()
            except OSError:
                pass

        try:
            self.directory.rmdir()
        except OSError:
            pass

    def ssl_context(self):
        # Python can only load a private key from a file, so it is written
        # to a private temporary folder for the instant it takes to load,
        # then removed. The key is never kept on disk: the encrypted copy
        # in the secure settings is the only one.
        cert_pem, key_pem = self.ensure()
        self.remove_stored_files()

        context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)

        with tempfile.TemporaryDirectory(prefix="streamgaffer-tls-") as folder:
            cert_path = Path(folder) / "cert.pem"
            key_path = Path(folder) / "key.pem"
            cert_path.write_text(cert_pem, encoding="ascii")
            key_path.write_text(key_pem, encoding="ascii")
            context.load_cert_chain(str(cert_path), str(key_path))

        return context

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
