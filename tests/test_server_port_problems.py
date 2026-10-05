from app.emby_controller import EmbyController
from app.jellyfin_controller import JellyfinController
from app.kodi_controller import KodiController
from app.plex_controller import PlexController
from app.vlc_controller import VlcController
from app.windows_port_reservations import reserved_port_problem


print("=" * 60)
print("SERVER AND PLAYER PORT PROBLEM TEST")
print("=" * 60)
print()


class FakeReservations:
    """Stands in for Windows' own port reservations, so this test
    never depends on what the PC running it happens to have reserved."""

    def __init__(self, reserved=(), free=(24680, 24681)):
        self.reserved = set(reserved)
        self.free = list(free)
        self.checked = []

    def is_reserved(self, port):
        self.checked.append(port)
        return port in self.reserved

    def suggest_port(self, avoid=()):
        taken = {int(port) for port in avoid if port}
        return next(
            (port for port in self.free if port not in taken), None
        )


class ExplodingReservations:

    def is_reserved(self, port):
        raise OSError("netsh is missing")


def how(number):
    return f"Change it to {number}."


assert reserved_port_problem(
    FakeReservations(), "http://127.0.0.1:8096", "Jellyfin", how
) is None

problem = reserved_port_problem(
    FakeReservations(reserved={8096}),
    "http://127.0.0.1:8096",
    "Jellyfin",
    how,
)

assert problem == {
    "port": 8096,
    "suggested_port": 24680,
    "message": (
        "Windows has taken over the connection Jellyfin uses to talk "
        "to StreamGaffer (port 8096), so Jellyfin cannot use it. This "
        "can happen after a restart, and it is not a fault in "
        "Jellyfin. Change it to 24680."
    ),
}

print(
    "✓ A reserved port on this PC is explained in plain words, with "
    "a free number to change it to"
)

remote = FakeReservations(reserved={8096})

assert reserved_port_problem(
    remote, "http://192.168.1.50:8096", "Jellyfin", how
) is None
assert remote.checked == []

print(
    "✓ A server on another device is never checked - it opens its "
    "port there, where this PC's reservations do not apply"
)

none_free = reserved_port_problem(
    FakeReservations(reserved={8096}, free=()),
    "http://localhost:8096",
    "Jellyfin",
    how,
)

assert none_free["suggested_port"] is None
assert none_free["message"].endswith("Change it to a different number.")

assert reserved_port_problem(
    ExplodingReservations(), "http://localhost:8096", "Jellyfin", how
) is None
assert reserved_port_problem(
    FakeReservations(reserved={80}), "", "Jellyfin", how
) is None

print(
    "✓ No free number, no address, or the check itself failing never "
    "produces a broken message or a crash"
)


class FakeConfiguration:

    def __init__(self, **playback):
        self.playback = playback

    def read(self, kind):
        return {"playback": dict(self.playback)}


CASES = (
    (JellyfinController, "jellyfin_host", "Jellyfin", 8096),
    (EmbyController, "emby_host", "Emby", 8097),
    (PlexController, "plex_host", "Plex", 32400),
    (KodiController, "kodi_host", "Kodi", 8080),
    (VlcController, "vlc_host", "VLC", 8081),
)

for controller_class, host_key, name, port in CASES:

    def build(host, reservations):
        return controller_class(
            configuration=FakeConfiguration(**{host_key: host}),
            port_reservations=reservations,
        )

    assert build(
        f"127.0.0.1:{port}", FakeReservations()
    ).port_problem() is None

    blocked = build(
        f"127.0.0.1:{port}", FakeReservations(reserved={port})
    ).port_problem()

    assert blocked["port"] == port
    assert blocked["suggested_port"] == 24680
    assert f"the connection {name} uses" in blocked["message"]
    assert f"not a fault in {name}" in blocked["message"]
    assert "24680" in blocked["message"]
    assert "StreamGaffer's Setup" in blocked["message"]

    elsewhere = FakeReservations(reserved={port})

    assert build(
        f"192.168.1.50:{port}", elsewhere
    ).port_problem() is None
    assert elsewhere.checked == []

    assert build("", FakeReservations(reserved={port})).port_problem() is None

    print(
        f"✓ {name}: a blocked port on this PC is reported with a "
        "number to change it to; one on another device, or no "
        "address saved, is not"
    )

print()
print("✓ Server and player port problem test passed")
