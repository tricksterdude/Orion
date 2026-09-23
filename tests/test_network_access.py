from app.api.server import OrionAPIServer


print("=" * 60)
print("NETWORK ACCESS BINDING TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def __init__(self, network_access_enabled=None, raise_error=False):

        self.network_access_enabled = network_access_enabled
        self.raise_error = raise_error

    def read(self, kind):

        assert kind == "media"

        if self.raise_error:
            raise RuntimeError("configuration unavailable")

        playback = {}

        if self.network_access_enabled is not None:
            playback["network_access_enabled"] = (
                self.network_access_enabled
            )

        return {"playback": playback}


default_server = OrionAPIServer(
    configuration=FakeConfiguration()
)
assert default_server._bind_host() == OrionAPIServer.LOCALHOST_ONLY

print("✓ Localhost-only is the default with no saved choice")

off_server = OrionAPIServer(
    configuration=FakeConfiguration(network_access_enabled=False)
)
assert off_server._bind_host() == OrionAPIServer.LOCALHOST_ONLY

print("✓ Localhost-only when the switch is explicitly off")

on_server = OrionAPIServer(
    configuration=FakeConfiguration(network_access_enabled=True)
)
assert on_server._bind_host() == OrionAPIServer.ALL_INTERFACES

print("✓ Every interface only when the switch is explicitly on")

for truthy_but_not_bool in (1, "true", "on"):
    server = OrionAPIServer(
        configuration=FakeConfiguration(
            network_access_enabled=truthy_but_not_bool
        )
    )
    assert server._bind_host() == OrionAPIServer.LOCALHOST_ONLY

print(
    "✓ A non-boolean saved value never accidentally opens the network"
)

broken_server = OrionAPIServer(
    configuration=FakeConfiguration(raise_error=True)
)
assert broken_server._bind_host() == OrionAPIServer.LOCALHOST_ONLY

print(
    "✓ Any failure reading the profile fails safe to localhost-only, "
    "never to the network"
)

print()
print("✓ Network access binding test passed")
