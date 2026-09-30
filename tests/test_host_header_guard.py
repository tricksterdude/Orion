from app.api import host_guard, routes
from app.api.host_guard import host_header_allowed, split_host_header
from app.api.server import OrionAPIServer
from app.network_address import local_network_address
from app.secure_settings import SecureSettingsStore


print("=" * 60)
print("HOST HEADER (DNS REBINDING) GUARD TEST")
print("=" * 60)
print()


PORT = OrionAPIServer.PORT
assert PORT == 8765

# --- Parsing ---------------------------------------------------------

assert split_host_header("127.0.0.1:8765") == ("127.0.0.1", 8765)
assert split_host_header("LocalHost:8765") == ("localhost", 8765)
assert split_host_header("localhost") == ("localhost", None)
assert split_host_header("[::1]:8765") == ("::1", 8765)
assert split_host_header("[::1]") == ("::1", None)

for malformed in (
    None,
    "",
    "   ",
    ":8765",
    "localhost:",
    "localhost:abc",
    "localhost:0",
    "localhost:70000",
    "localhost:８７６５",
    "::1",
    "[::1",
    "[::1]8765",
    "[]:8765",
):
    assert split_host_header(malformed) is None, malformed

print("✓ Host headers parse strictly; anything malformed is refused")

# --- Decision logic --------------------------------------------------

for trusted in (
    "127.0.0.1:8765",
    "localhost:8765",
    "LOCALHOST:8765",
    "[::1]:8765",
    # Flask's own test client sends a port-less Host; a real browser
    # never can for another site's page, so this is not a rebinding path.
    "localhost",
    "127.0.0.1",
):
    assert host_header_allowed(trusted, PORT), trusted

for forged in (
    "evil.example",
    "evil.example:8765",
    "rebind.evil.example:8765",
    "127.0.0.1.evil.example:8765",
    "localhost.evil.example:8765",
    "evil-localhost:8765",
    "127.0.0.1:9999",
    "localhost:80",
    "0.0.0.0:8765",
    "",
    None,
):
    assert not host_header_allowed(forged, PORT), forged

print("✓ Only loopback names on StreamGaffer's own port are trusted")

# --- Multiple real ports (the mobile app's separate TLS listener) ----

TLS_PORT = OrionAPIServer.MOBILE_TLS_PORT
assert TLS_PORT != PORT

# A request that really arrived on the TLS port sends a Host header
# naming that port - a live phone does this, unlike Flask's own
# port-less test client, so this must be exercised with a real port
# in the header or the bug it catches goes unnoticed (as it did until
# a live pairing test on 30 September 2026 caught it).
for trusted in (
    f"127.0.0.1:{TLS_PORT}",
    f"localhost:{TLS_PORT}",
    f"[::1]:{TLS_PORT}",
):
    assert host_header_allowed(trusted, {PORT, TLS_PORT}), trusted

assert not host_header_allowed(f"127.0.0.1:{TLS_PORT}", PORT), (
    "a caller that only ever passes the plain port must still reject "
    "the TLS port - this asserts the OLD, buggy single-port behaviour "
    "to make sure the fix is really about accepting a SET of ports, "
    "not silently accepting anything"
)

assert not host_header_allowed("127.0.0.1:9999", {PORT, TLS_PORT}), (
    "a port that is neither of StreamGaffer's own two is still refused"
)

print(
    "✓ A Host header naming the mobile app's separate TLS port is "
    "trusted when the caller passes both real ports, and a header "
    "naming a port StreamGaffer doesn't use never is"
)

lan_names = lambda: {"192.168.1.50", "cinema-pc", "cinema-pc.local"}

# Network access off: this PC's LAN address is still refused, even if
# a request somehow arrives carrying it.
assert not host_header_allowed(
    "192.168.1.50:8765", PORT, network_access=False, network_names=lan_names
)

# Network access on: this PC's own addresses/names work, nothing else.
for lan_host in (
    "192.168.1.50:8765",
    "192.168.1.50",
    "cinema-pc:8765",
    "CINEMA-PC.local:8765",
):
    assert host_header_allowed(
        lan_host, PORT, network_access=True, network_names=lan_names
    ), lan_host

for forged in (
    "192.168.1.51:8765",
    "evil.example:8765",
    "192.168.1.50:9999",
):
    assert not host_header_allowed(
        forged, PORT, network_access=True, network_names=lan_names
    ), forged

# Loopback keeps working in network-access mode too.
assert host_header_allowed(
    "127.0.0.1:8765", PORT, network_access=True, network_names=lan_names
)

print("✓ Network access adds only this PC's own addresses, never others")

# The real lookup must include the address the Setup page tells people
# to use, whenever this machine has one.
real_address = local_network_address()

if real_address:
    assert real_address in host_guard.this_pc_network_names()
    print(
        "✓ This PC's real network address is recognised: "
        f"{real_address}"
    )
else:
    print("- No network address on this machine; real-address check skipped")

# --- Through the real Flask app ---------------------------------------


class FakeConfiguration:

    def __init__(self, network_access_enabled):

        self.network_access_enabled = network_access_enabled

    def read(self, kind):

        assert kind == "media"
        return {
            "playback": {
                "network_access_enabled": self.network_access_enabled,
            }
        }


class TestSecureSettings:

    def __init__(self):

        self.value = None

    def get(self, key, default=None):

        return self.value or default

    def configured(self, key):

        return bool(self.get(key))

    def set(self, key, value):

        self.value = SecureSettingsStore.validate(key, value)

    def delete(self, key):

        existed = self.value is not None
        self.value = None
        return existed


STATIC_PATH = "/static/css/design-tokens.css"

original_store = routes.secure_settings_store
original_names = host_guard.this_pc_network_names
store = TestSecureSettings()
routes.secure_settings_store = store

try:
    server = OrionAPIServer(configuration=FakeConfiguration(False))
    app = server.app

    # A page that embeds a per-process token is readable normally...
    for trusted_base in (
        "http://127.0.0.1:8765",
        "http://localhost:8765",
        "http://localhost",
    ):
        client = app.test_client()
        response = client.get("/settings", base_url=trusted_base)
        assert response.status_code == 200, trusted_base
        assert routes.settings_management_token in response.get_data(
            as_text=True
        )

    print("✓ Legitimate localhost requests still reach the dashboard")

    # ...but a DNS-rebound page (Host = the attacker's own domain) can
    # neither read that token nor use it on a protected route.
    rebound = app.test_client()
    stolen = rebound.get(
        "/settings",
        base_url="http://rebind.evil.example:8765",
    )
    assert stolen.status_code == 400
    assert routes.settings_management_token not in stolen.get_data(
        as_text=True
    )

    forged_save = rebound.post(
        "/settings/tmdb",
        base_url="http://rebind.evil.example:8765",
        data={
            "token": routes.settings_management_token,
            "action": "save",
            "api_key": "a" * 32,
        },
    )
    assert forged_save.status_code == 400
    assert store.value is None

    static = rebound.get(
        STATIC_PATH,
        base_url="http://rebind.evil.example:8765",
    )
    assert static.status_code == 400

    explicit_header = app.test_client().get(
        STATIC_PATH,
        headers={"Host": "evil.example:8765"},
    )
    assert explicit_header.status_code == 400

    print(
        "✓ A forged Host is refused with 400 before any route runs, "
        "even with a valid token"
    )

    # Network access off: a LAN-address Host is refused.
    host_guard.this_pc_network_names = lambda: {"192.168.1.50"}
    lan_client = app.test_client()
    assert server.network_access_active is False
    assert lan_client.get(
        STATIC_PATH, base_url="http://192.168.1.50:8765"
    ).status_code == 400

    # start() turns LAN hosts on only when it really binds every
    # interface. app.run is stubbed so no socket is opened.
    run_calls = []
    app.run = lambda **kwargs: run_calls.append(kwargs)

    server.start()
    assert run_calls[-1]["host"] == OrionAPIServer.LOCALHOST_ONLY
    assert run_calls[-1]["port"] == PORT
    assert server.network_access_active is False

    lan_server = OrionAPIServer(configuration=FakeConfiguration(True))
    lan_server.app.run = lambda **kwargs: run_calls.append(kwargs)
    lan_server.start()
    assert run_calls[-1]["host"] == OrionAPIServer.ALL_INTERFACES
    assert lan_server.network_access_active is True

    lan_client = lan_server.app.test_client()
    assert lan_client.get(
        STATIC_PATH, base_url="http://192.168.1.50:8765"
    ).status_code == 200
    assert lan_client.get(
        STATIC_PATH, base_url="http://127.0.0.1:8765"
    ).status_code == 200
    assert lan_client.get(
        STATIC_PATH, base_url="http://rebind.evil.example:8765"
    ).status_code == 400
    assert lan_client.get(
        STATIC_PATH, base_url="http://192.168.1.51:8765"
    ).status_code == 400

    print(
        "✓ With Network access on, this PC's LAN address works and "
        "rebinding is still refused"
    )

    # --- Issue 1: the unauthenticated POST /playback route is gone -----

    removed = app.test_client().post(
        "/playback",
        base_url="http://127.0.0.1:8765",
        data='{"fps": "not-a-number"}',
        content_type="text/plain",
    )
    assert removed.status_code == 404
    assert "playback.playback_route" not in app.view_functions

    print("✓ The unused, unauthenticated POST /playback route is removed")

finally:
    routes.secure_settings_store = original_store
    host_guard.this_pc_network_names = original_names

print()
print("✓ Host header guard test passed")
