import copy
import hashlib
import http.client
import secrets
import socket
import ssl
import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from app.api import routes
from app.api.server import OrionAPIServer
from app.mobile_tls import (
    MobileTlsCertificate,
    allow_plain_mobile_for_tests,
    mobile_tls_listener_active,
    mobile_tls_listener_problem,
    plain_mobile_allowed_for_tests,
    set_mobile_tls_listener_active,
    set_mobile_tls_listener_problem,
)
from app.secure_settings import SecureSettingsError, SecureSettingsStore


print("=" * 60)
print("MOBILE TLS CERTIFICATE TEST")
print("=" * 60)
print()


class FakeSecureSettingsStore:

    def __init__(self):
        self.values = {}

    def get(self, key, default=None):
        return self.values.get(key, default)

    def set(self, key, value):
        self.values[key] = SecureSettingsStore.validate(key, value)

    def configured(self, key):
        return bool(self.get(key))


with TemporaryDirectory() as directory:
    root = Path(directory)
    store = FakeSecureSettingsStore()
    certificate = MobileTlsCertificate(
        secure_settings=store,
        data_root=root,
    )

    cert_pem, key_pem = certificate.ensure()
    assert cert_pem.startswith("-----BEGIN CERTIFICATE-----")
    assert key_pem.startswith("-----BEGIN RSA PRIVATE KEY-----")

    # The real validation path a save-through-SecureSettingsStore would
    # apply must accept exactly what generation produces - store.set()
    # above already ran it, this just makes that explicit.
    SecureSettingsStore.validate(
        SecureSettingsStore.MOBILE_TLS_CREDENTIALS,
        store.get(SecureSettingsStore.MOBILE_TLS_CREDENTIALS),
    )

    print(
        "✓ A generated certificate/key pair passes the real "
        "SecureSettingsStore validation it will actually be saved "
        "through"
    )

    cert_pem_again, key_pem_again = certificate.ensure()
    assert cert_pem_again == cert_pem
    assert key_pem_again == key_pem

    print(
        "✓ Calling ensure() again reuses the stored certificate "
        "instead of generating a new one - a fresh certificate on "
        "every restart would lock every already-paired phone out"
    )

    fingerprint = certificate.fingerprint()
    assert len(fingerprint) == 64
    assert all(char in "0123456789abcdef" for char in fingerprint)

    print(
        "✓ fingerprint() returns a real SHA-256 hex digest of the "
        "certificate's DER bytes, for the mobile app to pin"
    )

    cert_path, key_path = certificate.materialize()
    assert cert_path.read_text(encoding="ascii") == cert_pem
    assert key_path.read_text(encoding="ascii") == key_pem

    print(
        "✓ materialize() writes the real certificate/key to disk "
        "exactly as generated, for Werkzeug's ssl_context to read"
    )

# A corrupted/tampered stored value must not be trusted as-is - it
# should regenerate rather than hand a broken certificate to Werkzeug.
with TemporaryDirectory() as directory:
    root = Path(directory)
    store = FakeSecureSettingsStore()
    store.values[SecureSettingsStore.MOBILE_TLS_CREDENTIALS] = (
        "not even json"
    )
    certificate = MobileTlsCertificate(
        secure_settings=store,
        data_root=root,
    )
    cert_pem, key_pem = certificate.ensure()
    assert cert_pem.startswith("-----BEGIN CERTIFICATE-----")

    print(
        "✓ A corrupted stored value is treated as absent and "
        "regenerated, rather than raising or handing Werkzeug garbage"
    )

print()
print("=" * 60)
print("MOBILE TLS LISTENER TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def __init__(self, mobile_api_enabled=True, network_access_enabled=True):
        self.mobile_api_enabled = mobile_api_enabled
        self.network_access_enabled = network_access_enabled

    def read(self, kind):
        assert kind == "media"
        return {
            "playback": {
                "mobile_api_enabled": self.mobile_api_enabled,
                "network_access_enabled": self.network_access_enabled,
            }
        }


def _wait_for_port(port, timeout=10.0):
    deadline = time.monotonic() + timeout
    while time.monotonic() < deadline:
        try:
            with socket.create_connection(
                ("127.0.0.1", port), timeout=0.5
            ):
                return True
        except OSError:
            time.sleep(0.1)
    return False


def _tls_request(port, path, token=None):
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_CLIENT)
    context.check_hostname = False
    context.verify_mode = ssl.CERT_NONE

    # A real phone's HTTP client always sends the port it actually
    # connected to, unlike Flask's own test client (which sends a
    # port-less Host and would miss a Host-header bug entirely - this
    # is deliberately NOT port-less, since a port-less Host header here
    # previously hid a real bug where the TLS port was rejected).
    headers = f"Host: 127.0.0.1:{port}\r\nConnection: close\r\n"
    if token:
        headers += f"Authorization: Bearer {token}\r\n"

    with socket.create_connection(("127.0.0.1", port), timeout=5) as sock:
        with context.wrap_socket(
            sock, server_hostname="127.0.0.1"
        ) as tls_sock:
            der_certificate = tls_sock.getpeercert(binary_form=True)
            request = f"GET {path} HTTP/1.1\r\n{headers}\r\n".encode(
                "ascii"
            )
            tls_sock.sendall(request)
            response = b""
            while True:
                chunk = tls_sock.recv(4096)
                if not chunk:
                    break
                response += chunk

    return response, hashlib.sha256(der_certificate).hexdigest()


def _plain_request(port, path, token=None):
    connection = http.client.HTTPConnection("127.0.0.1", port, timeout=5)
    headers = {}
    if token:
        headers["Authorization"] = f"Bearer {token}"
    connection.request("GET", path, headers=headers)
    response = connection.getresponse()
    status = response.status
    connection.close()
    return status


with TemporaryDirectory() as directory:
    root = Path(directory)
    store = FakeSecureSettingsStore()
    token = secrets.token_urlsafe(32)
    store.set(SecureSettingsStore.MOBILE_API_TOKEN, token)

    original_secure_store = routes.secure_settings_store
    original_snapshot = routes.setup_profile_manager.snapshot

    import app.api.server as server_module

    original_server_secure_store = server_module.secure_settings_store

    def _snapshot_with_mobile_api_on():
        profile = copy.deepcopy(original_snapshot())
        profile["media"]["playback"]["network_access_enabled"] = True
        profile["media"]["playback"]["mobile_api_enabled"] = True
        return profile

    routes.secure_settings_store = store
    routes.setup_profile_manager.snapshot = _snapshot_with_mobile_api_on
    server_module.secure_settings_store = store

    try:
        server = OrionAPIServer(
            configuration=FakeConfiguration(
                mobile_api_enabled=True,
                network_access_enabled=True,
            )
        )
        server.PORT = 18765
        server.MOBILE_TLS_PORT = 18766

        thread = threading.Thread(target=server.start, daemon=True)
        thread.start()

        assert _wait_for_port(
            18766
        ), "The mobile TLS listener never opened"

        expected_fingerprint = MobileTlsCertificate(
            secure_settings=store
        ).fingerprint()

        unauthenticated, live_fingerprint = _tls_request(
            18766, "/api/mobile/status"
        )
        assert unauthenticated.startswith(b"HTTP/1.1 403")
        assert live_fingerprint == expected_fingerprint

        print(
            "✓ The TLS listener presents exactly the certificate "
            "fingerprint() reports, and still refuses a request with "
            "no bearer token - the same real check the plain port uses"
        )

        authenticated, _fingerprint = _tls_request(
            18766, "/api/mobile/status", token=token
        )
        assert authenticated.startswith(b"HTTP/1.1 200")
        assert b'"app":"StreamGaffer"' in authenticated

        print(
            "✓ A real, valid mobile API token works over the TLS "
            "listener exactly as it does over the plain one - same "
            "Flask app, same routes, just a second, encrypted door in"
        )

        assert mobile_tls_listener_active() is True

        plain_status = _plain_request(
            18765, "/api/mobile/status", token=token
        )
        assert plain_status == 403

        print(
            "✓ Once the TLS listener has genuinely started, the same "
            "valid bearer token is refused over the plain port - the "
            "encrypted door is no longer optional once it exists"
        )
    finally:
        routes.secure_settings_store = original_secure_store
        routes.setup_profile_manager.snapshot = original_snapshot
        server_module.secure_settings_store = (
            original_server_secure_store
        )

disabled_server = OrionAPIServer(
    configuration=FakeConfiguration(
        mobile_api_enabled=False,
        network_access_enabled=True,
    )
)
disabled_server.PORT = 18771
disabled_server.MOBILE_TLS_PORT = 18772

disabled_thread = threading.Thread(
    target=disabled_server.start, daemon=True
)
disabled_thread.start()

assert _wait_for_port(18771), "The plain dashboard port never opened"
assert not _wait_for_port(18772, timeout=2.0), (
    "The TLS listener opened even though the mobile API is off - it "
    "has no reason to exist, and generating/serving a certificate "
    "nobody asked for is its own small exposure"
)

print(
    "✓ With the mobile API switched off, the TLS listener never "
    "opens at all - only the existing plain dashboard port does"
)

# Fail closed (2026-10-05). This used to be the opposite: while the
# encrypted listener had not started, a valid token was still accepted
# over the plain port, so a certificate or port problem quietly sent the
# phone's key back to travelling unencrypted. Two independent reviews
# flagged it and Richard chose to close it.
fake_store = FakeSecureSettingsStore()
fake_token = secrets.token_urlsafe(32)
fake_store.set(SecureSettingsStore.MOBILE_API_TOKEN, fake_token)

original_secure_store = routes.secure_settings_store
original_snapshot = routes.setup_profile_manager.snapshot
routes.secure_settings_store = fake_store
routes.setup_profile_manager.snapshot = lambda: {
    "media": {
        "playback": {
            "network_access_enabled": True,
            "mobile_api_enabled": True,
        }
    }
}

try:
    client = OrionAPIServer().app.test_client()
    auth = {"Authorization": f"Bearer {fake_token}"}

    assert plain_mobile_allowed_for_tests() is False

    # Whatever state the encrypted listener is in - not started, failed,
    # or running - a valid token over a plain connection is refused...
    for listener_running in (False, True):
        set_mobile_tls_listener_active(listener_running)

        response = client.get("/api/mobile/status", headers=auth)
        assert response.status_code == 403, listener_running

        # ...and the same request over a secure connection is accepted.
        response = client.get(
            "/api/mobile/status",
            headers=auth,
            # The default OrionAPIServer() this client was built from
            # uses the real MOBILE_TLS_PORT (8766), not the 18766 test
            # port the live-socket server above used - the Host-header
            # guard checks against the instance's own real port.
            base_url="https://127.0.0.1:8766",
        )
        assert response.status_code == 200, listener_running

    print(
        "✓ A valid token is refused over a plain connection whether or "
        "not the encrypted listener has started, and accepted over a "
        "secure one - a listener that fails no longer sends the "
        "phone's key back to travelling unencrypted"
    )

    # A wrong token is still refused over the secure connection.
    response = client.get(
        "/api/mobile/status",
        headers={"Authorization": "Bearer not-the-token"},
        base_url="https://127.0.0.1:8766",
    )
    assert response.status_code == 403

    # The opt-in exists only so the other route tests can use Flask's
    # plain test client. Nothing a request carries can switch it on.
    for attempt in (
        {"X-Forwarded-Proto": "https"},
        {"X-Forwarded-Ssl": "on"},
        {"Forwarded": "proto=https"},
    ):
        response = client.get(
            "/api/mobile/status", headers={**auth, **attempt}
        )
        assert response.status_code == 403, attempt

    assert plain_mobile_allowed_for_tests() is False

    allow_plain_mobile_for_tests()
    try:
        assert client.get(
            "/api/mobile/status", headers=auth
        ).status_code == 200
    finally:
        allow_plain_mobile_for_tests(False)

    assert client.get("/api/mobile/status", headers=auth).status_code == 403

    print(
        "✓ A request cannot claim to be secure with a header, and the "
        "tests-only opt-in is off unless a test switches it on"
    )
finally:
    routes.secure_settings_store = original_secure_store
    routes.setup_profile_manager.snapshot = original_snapshot
    set_mobile_tls_listener_active(False)
    allow_plain_mobile_for_tests(False)

# ---- The listener's own port being unavailable -----------------------
# Found 2026-10-03: Windows can reserve a port for itself after a
# reboot. The listener thread used to die quietly while the listener
# was still marked active, which locked the phones out of BOTH doors.

from app.windows_port_reservations import (  # noqa: E402
    PORT_DENIED,
    PORT_FREE,
    PORT_IN_USE,
    PORT_RESERVED,
    PORT_UNKNOWN,
)


class FixedReservations:

    def __init__(self, state):
        self.state = state
        self.probed = []

    def probe(self, port, host="127.0.0.1"):
        self.probed.append((port, host))

        if isinstance(self.state, Exception):
            raise self.state

        return self.state


def port_problem(state):
    return OrionAPIServer._port_problem(
        "0.0.0.0",
        8766,
        "the phone connection",
        reservations=FixedReservations(state),
    )


assert port_problem(PORT_FREE) is None
assert port_problem(PORT_UNKNOWN) is None
assert port_problem(OSError("probe failed")) is None

reserved_text = port_problem(PORT_RESERVED)

assert reserved_text.startswith(
    "Windows has taken over the phone connection (port 8766)."
)
assert "Restarting Windows usually frees it" in reserved_text

for busy in (PORT_DENIED, PORT_IN_USE):
    assert port_problem(busy).startswith(
        "Another program is using the phone connection (port 8766)."
    )

checked = FixedReservations(PORT_FREE)
OrionAPIServer._port_problem(
    "0.0.0.0", 8766, "the phone connection", reservations=checked
)
assert checked.probed == [(8766, "0.0.0.0")]

print(
    "✓ A port StreamGaffer cannot open is explained in one plain "
    "sentence - reserved by Windows, or held by another program - "
    "and a free one (or a check that fails) reports nothing"
)

holder = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
holder.bind(("127.0.0.1", 0))
holder.listen(1)
held_port = holder.getsockname()[1]

try:
    blocked_server = OrionAPIServer(
        configuration=FakeConfiguration(
            mobile_api_enabled=True,
            network_access_enabled=False,
        )
    )
    blocked_server.MOBILE_TLS_PORT = held_port
    blocked_server.TLS_RETRY_SECONDS = 0  # this check is about the first look

    set_mobile_tls_listener_active(False)
    set_mobile_tls_listener_problem(None)

    blocked_server._start_mobile_tls_listener("127.0.0.1")

    assert mobile_tls_listener_active() is False
    assert f"(port {held_port})" in mobile_tls_listener_problem()
    assert "The phone apps cannot connect until it is free." in (
        mobile_tls_listener_problem()
    )

    print(
        "✓ When the listener's port cannot be opened it is never "
        "marked active, and the reason - including that the phone "
        "apps cannot connect - is kept for diagnostics"
    )

    # Found on the test PC (6 October 2026): after an in-app restart the old
    # StreamGaffer can still be letting go of the phone port when the new one
    # starts. A port held by another program is looked at again, so the phone
    # is let in once it frees; a port Windows has reserved is not retried.
    import time as time_module  # noqa: E402

    class Scripted(OrionAPIServer):

        def __init__(self, *args, **kwargs):
            super().__init__(*args, **kwargs)
            self.probes = []
            self.launched = []
            self.outcomes = []

        def _port_problem(self, bind_host, port, purpose, reservations=None):
            self.probes.append(port)
            return self.outcomes.pop(0) if self.outcomes else None

        def _launch_mobile_tls_listener(self, bind_host):
            self.launched.append(bind_host)
            return True

    busy = "Another program is using the phone connection (port 8766)."
    retrying = Scripted(
        configuration=FakeConfiguration(
            mobile_api_enabled=True, network_access_enabled=False
        )
    )
    retrying.TLS_RETRY_SECONDS = 5
    retrying.TLS_RETRY_INTERVAL_SECONDS = 0.01
    retrying.outcomes = [busy, busy, busy, None]
    set_mobile_tls_listener_problem(None)
    retrying._start_mobile_tls_listener("0.0.0.0")
    assert "cannot connect until it is free" in mobile_tls_listener_problem()

    for _ in range(300):
        if retrying.launched:
            break
        time_module.sleep(0.01)

    assert retrying.launched == ["0.0.0.0"], retrying.launched
    assert mobile_tls_listener_problem() is None
    assert len(retrying.probes) == 4
    print(
        "? A phone port held for a moment is tried again, and the phones "
        "are let in as soon as it frees"
    )

    reserved = Scripted(
        configuration=FakeConfiguration(
            mobile_api_enabled=True, network_access_enabled=False
        )
    )
    reserved.TLS_RETRY_SECONDS = 5
    reserved.TLS_RETRY_INTERVAL_SECONDS = 0.01
    reserved.outcomes = [
        "Windows has taken over the phone connection (port 8766)."
    ]
    set_mobile_tls_listener_problem(None)
    reserved._start_mobile_tls_listener("0.0.0.0")
    time_module.sleep(0.2)
    assert reserved.launched == [] and len(reserved.probes) == 1
    assert "Windows has taken over" in mobile_tls_listener_problem()
    print("? A port Windows has reserved is not retried")

    # The other way to fail: the certificate itself cannot be prepared.
    # That used to return without a word, leaving the plain port as the
    # phone's only way in.
    import app.api.server as server_module  # noqa: E402

    class BrokenCertificate:

        def __init__(self, secure_settings=None):
            pass

        def materialize(self):
            raise OSError("private local failure")

    free_probe = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    free_probe.bind(("127.0.0.1", 0))
    free_port = free_probe.getsockname()[1]
    free_probe.close()

    certificate_server = OrionAPIServer(
        configuration=FakeConfiguration(
            mobile_api_enabled=True,
            network_access_enabled=False,
        )
    )
    certificate_server.MOBILE_TLS_PORT = free_port
    original_certificate = server_module.MobileTlsCertificate
    server_module.MobileTlsCertificate = BrokenCertificate
    set_mobile_tls_listener_problem(None)

    try:
        certificate_server._start_mobile_tls_listener("127.0.0.1")
    finally:
        server_module.MobileTlsCertificate = original_certificate

    assert mobile_tls_listener_active() is False
    assert "security certificate" in mobile_tls_listener_problem()
    assert "the phone apps cannot connect" in mobile_tls_listener_problem()
    assert "private local failure" not in mobile_tls_listener_problem()

    print(
        "✓ A certificate that cannot be prepared is no longer silent: "
        "the listener stays off and the reason is kept for diagnostics"
    )
finally:
    holder.close()
    set_mobile_tls_listener_active(False)
    set_mobile_tls_listener_problem(None)

print()
print("✓ Mobile TLS listener test passed")
