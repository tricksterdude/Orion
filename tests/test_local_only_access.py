from app.api import routes
from app.api.server import OrionAPIServer
from app.secure_settings import SecureSettingsStore
from app.mobile_tls import allow_plain_mobile_for_tests

# The running app only answers the mobile API over its encrypted port.
# This test drives those routes through Flask's plain test client, so
# it uses the tests-only opt-in (see app/mobile_tls.py).
allow_plain_mobile_for_tests()


print("=" * 60)
print("LOCAL-ONLY DASHBOARD ACCESS TEST")
print("=" * 60)
print()


# Turning on Network access exists for exactly one reason - letting the
# mobile app reach /api/mobile/* from a phone on the same network - but
# it binds the whole server to every interface, not just those routes.
# Every ordinary dashboard page (Setup, Settings, Operations,
# Diagnostics, the homepage, the new desktop remote-control page) must
# stay refused for a real request from anywhere but this PC, even with
# Network access on. A page-embedded action token is not a login: it is
# readable in the page's own HTML by anyone who can load the page at
# all, so without this check it only ever stopped a different website
# submitting a form, never a person who can just open the page
# directly. The mobile routes stay reachable, gated by their own
# bearer token instead.


class FakeConfiguration:

    def __init__(self, network_access_enabled=True):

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

        self.values = {}

    def get(self, key, default=None):

        return self.values.get(key, default)

    def configured(self, key):

        return bool(self.get(key))

    def set(self, key, value):

        self.values[key] = SecureSettingsStore.validate(key, value)

    def delete(self, key):

        existed = key in self.values
        self.values.pop(key, None)
        return existed


LAN_REMOTE_ADDR = {"REMOTE_ADDR": "192.168.1.51"}

DASHBOARD_PATHS = (
    "/",
    "/setup",
    "/settings",
    "/operations",
    "/diagnostics",
    "/static/css/design-tokens.css",
)

original_store = routes.secure_settings_store
store = TestSecureSettings()
store.set(
    SecureSettingsStore.MOBILE_API_TOKEN,
    "a-real-mobile-token-value-1234567890ab",
)
routes.secure_settings_store = store
original_snapshot = routes.setup_profile_manager.snapshot


def _snapshot_with_network_access_and_mobile_api_on():

    # Reuse the real current profile shape rather than hand-rolling
    # one - home_route() reaches into several nested keys elsewhere in
    # the profile that have nothing to do with this test, and a
    # hand-rolled dict missing any of them raises a KeyError that has
    # nothing to do with the access check this file actually tests.
    profile = original_snapshot()
    profile["media"]["playback"]["network_access_enabled"] = True
    profile["media"]["playback"]["mobile_api_enabled"] = True
    return profile


routes.setup_profile_manager.snapshot = (
    _snapshot_with_network_access_and_mobile_api_on
)

original_completed = routes.setup_profile_manager.completed
# Without this, home_route() falls through to its own "setup not
# finished yet" redirect whenever the real on-disk profile hasn't been
# marked complete - true by default on a clean checkout (e.g. CI),
# which has nothing to do with the access check this file tests.
routes.setup_profile_manager.completed = lambda: True

try:

    server = OrionAPIServer(
        configuration=FakeConfiguration(network_access_enabled=True)
    )
    app = server.app
    app.run = lambda **kwargs: None
    server.start()

    assert server.network_access_active is True

    lan_client = app.test_client()

    for path in DASHBOARD_PATHS:

        response = lan_client.get(
            path,
            base_url="http://127.0.0.1:8765",
            environ_base=LAN_REMOTE_ADDR,
        )
        assert response.status_code == 403, (
            path,
            response.status_code,
        )

    print(
        "✓ A real request from another device on the network is "
        "refused for every ordinary dashboard page and for static "
        "files, even with Network access on"
    )

    forged_setup_save = lan_client.post(
        "/settings/tmdb",
        base_url="http://127.0.0.1:8765",
        environ_base=LAN_REMOTE_ADDR,
        data={
            "token": routes.settings_management_token,
            "action": "save",
            "api_key": "a" * 32,
        },
    )
    assert forged_setup_save.status_code == 403
    assert (
        store.get(SecureSettingsStore.TMDB_API_KEY) is None
    )

    print(
        "✓ A mutating POST from another device is refused even with "
        "a stolen, otherwise-valid action token"
    )

    pair_page_from_lan = lan_client.get(
        "/pair",
        base_url="http://127.0.0.1:8765",
        environ_base=LAN_REMOTE_ADDR,
    )
    assert pair_page_from_lan.status_code == 200
    assert "This link has expired" in pair_page_from_lan.get_data(
        as_text=True
    )

    pair_code_from_lan = lan_client.post(
        "/pair/code",
        base_url="http://127.0.0.1:8765",
        environ_base=LAN_REMOTE_ADDR,
        data={"token": "guessed-token", "code": "7CB34E"},
    )
    assert pair_code_from_lan.status_code == 200
    assert "This link has expired" in pair_code_from_lan.get_data(
        as_text=True
    )

    print(
        "✓ /pair itself is reachable from another device on the network "
        "- the deliberate, narrow exception for the cross-device TV "
        "pairing link - but without a valid, live token it shows nothing "
        "but the expired state, no television name or pairing action"
    )

    mobile_status = lan_client.get(
        "/api/mobile/status",
        base_url="http://127.0.0.1:8765",
        environ_base=LAN_REMOTE_ADDR,
        headers={
            "Authorization": (
                "Bearer a-real-mobile-token-value-1234567890ab"
            ),
        },
    )
    assert mobile_status.status_code == 200

    print(
        "✓ A real mobile-app request from another device still "
        "reaches /api/mobile/*, gated by its own bearer token instead"
    )

    mobile_unauthenticated = lan_client.get(
        "/api/mobile/status",
        base_url="http://127.0.0.1:8765",
        environ_base=LAN_REMOTE_ADDR,
    )
    assert mobile_unauthenticated.status_code == 403

    print(
        "✓ A mobile route without the bearer token is still refused - "
        "this check widens who can reach /api/mobile/*, it never "
        "narrows the mobile token's own gate"
    )

    local_client = app.test_client()

    for path in DASHBOARD_PATHS:

        response = local_client.get(
            path, base_url="http://127.0.0.1:8765"
        )
        assert response.status_code == 200, (path, response.status_code)

    print(
        "✓ Every ordinary dashboard page still works normally for a "
        "real request from this PC itself"
    )

    off_server = OrionAPIServer(
        configuration=FakeConfiguration(network_access_enabled=False)
    )
    off_server.app.run = lambda **kwargs: None
    off_server.start()
    off_client = off_server.app.test_client()

    # With Network access off, the socket only ever binds to
    # 127.0.0.1, so a real request from another device could never
    # physically arrive here at all - this simulates that hypothetical
    # anyway (a loopback Host header, since that is unconditionally
    # trusted, but a LAN-origin remote_addr) to confirm this check is
    # not conditional on network_access_active and defends independently
    # of the socket binding, not merely redundant with it.
    for path in DASHBOARD_PATHS:

        response = off_client.get(
            path,
            base_url="http://127.0.0.1:8765",
            environ_base=LAN_REMOTE_ADDR,
        )
        assert response.status_code == 403, (path, response.status_code)

    print(
        "✓ This check applies regardless of the Network access "
        "switch, not only when it happens to be on"
    )

finally:

    routes.secure_settings_store = original_store
    routes.setup_profile_manager.snapshot = original_snapshot
    routes.setup_profile_manager.completed = original_completed

print()
print("✓ Local-only dashboard access test passed")
