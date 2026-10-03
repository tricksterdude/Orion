"""Protecting StreamGaffer's and the players' ports from Windows
(app/port_protection.py). All fakes - no permission prompt is ever
shown and netsh is never run."""

import tempfile
from pathlib import Path

from app.port_protection import (
    ELEVATION_DECLINED,
    ELEVATION_DONE,
    ELEVATION_FAILED,
    PortProtection,
    default_targets,
    exclusion_command,
)
from app.windows_port_reservations import WindowsPortReservations


class FakeReservations:

    def __init__(self, ranges):
        self.ranges = list(ranges)
        self.forgotten = 0

    def excluded_ranges(self):
        return tuple(self.ranges)

    def forget(self):
        self.forgotten += 1


TARGETS = [
    ("StreamGaffer", 8765),
    ("the phone apps' connection", 8766),
    ("MPC-HC", 24680),
]

temporary = tempfile.TemporaryDirectory()
pending_path = Path(temporary.name) / "data" / "port_protection.pending"


def build(ranges, grants=None, outcome=ELEVATION_DONE, targets=TARGETS):
    """grants: the ports Windows really protects when asked (None
    means all of them)."""

    reservations = FakeReservations(ranges)
    asked = []

    def elevate(ports):
        asked.append(list(ports))

        if outcome == ELEVATION_DONE:
            for port in ports:
                if grants is None or port in grants:
                    reservations.ranges.append((port, port, True))

        return outcome

    if pending_path.exists():
        pending_path.unlink()

    protection = PortProtection(
        lambda: list(targets),
        reservations=reservations,
        elevate=elevate,
        pending_path=pending_path,
    )

    return protection, reservations, asked


try:

    # ---- What needs protecting ---------------------------------------

    protection, reservations, asked = build(
        [(8765, 8765, True), (13533, 13632, False), (5357, 5357, False)],
        targets=TARGETS + [("MPC-BE", 13580), ("again", 8765), ("bad", "x")],
    )
    status = protection.status()

    assert [e["state"] for e in status["ports"]] == [
        "protected", "unprotected", "unprotected", "taken",
    ]
    assert [e["port"] for e in status["unprotected"]] == [8766, 24680]
    assert status["at_risk"] is True
    assert status["pending"] is False

    quiet, *_ = build([(5357, 5357, False), (3500, 3500, True)])

    assert quiet.at_risk() is False

    print(
        "✓ Each connection is read as protected, unprotected or "
        "already taken by Windows; duplicates and nonsense are dropped"
    )
    print(
        "✓ A PC is only called at risk when Windows really is handing "
        "out blocks of ports, not for the odd single one every PC has"
    )

    # ---- Pressing the button -----------------------------------------

    protection, reservations, asked = build([(13533, 13632, False)])
    result = protection.protect()

    assert result["ok"] is True
    assert asked == [[8765, 8766, 24680]]
    assert reservations.forgotten == 1
    assert protection.status()["unprotected"] == []
    assert protection.is_pending() is False
    assert "port" not in result["message"].casefold()

    again = protection.protect()

    assert again["ok"] is True
    assert "already protected" in again["message"]
    assert asked == [[8765, 8766, 24680]]

    print(
        "✓ One press asks Windows once for everything unprotected, "
        "and a second press asks for nothing"
    )

    protection, reservations, asked = build([], grants={24680})
    result = protection.protect()

    assert result["ok"] is True
    assert "MPC-HC is now protected" in result["message"]
    assert "StreamGaffer and the phone apps' connection" in result["message"]
    assert "Restart StreamGaffer" in result["message"]
    assert protection.is_pending() is True
    assert protection.status()["pending"] is True

    print(
        "✓ Connections Windows will not protect while they are in use "
        "(StreamGaffer's own) are remembered for the next start"
    )

    assert protection.finish_pending() is True
    assert asked[-1] == [8765, 8766]
    assert protection.is_pending() is False
    assert protection.finish_pending() is False
    assert len(asked) == 2

    print(
        "✓ The next start asks once more for what was left, and "
        "never asks again after that whatever the answer"
    )

    protection, reservations, asked = build([], outcome=ELEVATION_DECLINED)
    result = protection.protect()

    assert result["ok"] is False
    assert "choose Yes" in result["message"]
    assert protection.is_pending() is False

    protection, reservations, asked = build([], outcome=ELEVATION_FAILED)

    assert protection.protect()["ok"] is False

    def explode(ports):
        raise OSError("no shell")

    protection = PortProtection(
        lambda: list(TARGETS),
        reservations=FakeReservations([]),
        elevate=explode,
        pending_path=pending_path,
    )

    assert protection.protect()["ok"] is False

    print(
        "✓ Saying No to Windows, or the prompt failing, changes "
        "nothing and says so plainly"
    )

    # ---- The elevated command ----------------------------------------

    program, parameters = exclusion_command(
        [8765, "24680"], system_root=r"C:\Windows"
    )

    assert program == r"C:\Windows\System32\cmd.exe"
    assert parameters == (
        '/d /c ""C:\\Windows\\System32\\netsh.exe" int ipv4 add '
        "excludedportrange protocol=tcp startport=8765 "
        'numberofports=1 store=persistent & '
        '"C:\\Windows\\System32\\netsh.exe" int ipv4 add '
        "excludedportrange protocol=tcp startport=24680 "
        'numberofports=1 store=persistent"'
    )

    try:
        exclusion_command(["8765 & calc"])
    except ValueError:
        pass
    else:
        raise AssertionError("only whole numbers may be elevated")

    print(
        "✓ The elevated command is netsh by its full path with "
        "nothing but whole numbers; anything else is refused"
    )

    # ---- Which connections ------------------------------------------

    class Player:

        def __init__(self, installed, port):
            self.installed = installed
            self.port = port

        def is_installed(self):
            return self.installed

        def _playback_settings(self):
            return {"port": self.port}

    class Broken:

        def is_installed(self):
            raise RuntimeError("private failure")

    targets = default_targets(
        (("StreamGaffer", 8765),),
        (
            ("MPC-HC", Player(True, 24680)),
            ("MPC-BE", Player(False, 24681)),
            ("Other", Broken()),
        ),
    )

    assert targets() == [("StreamGaffer", 8765), ("MPC-HC", 24680)]

    print(
        "✓ Only StreamGaffer itself and players that are really "
        "installed are protected"
    )

    class AddressPlayer:

        def __init__(self, configured, url):
            self.configured = configured
            self.url = url

        def is_configured(self):
            return self.configured

        def _base_url(self):
            return self.url

    targets = default_targets(
        (),
        (),
        (
            ("Kodi", AddressPlayer(True, "http://127.0.0.1:8080")),
            ("VLC", AddressPlayer(False, "http://localhost:8081")),
            ("Jellyfin", AddressPlayer(True, "http://192.168.1.20:8096")),
            ("Emby", AddressPlayer(True, "http://localhost:8097")),
            ("Plex", Broken()),
        ),
    )

    assert targets() == [("Kodi", 8080), ("Emby", 8097)]

    print(
        "✓ Kodi, VLC, Jellyfin, Emby and Plex are protected too, but "
        "only when set up and only when they run on this PC"
    )

    # ---- A player that is open, versus StreamGaffer itself -----------

    reservations = FakeReservations([])

    def grant_only_mpc(ports):
        reservations.ranges.append((24680, 24680, True))
        return ELEVATION_DONE

    if pending_path.exists():
        pending_path.unlink()

    mixed = PortProtection(
        lambda: [("StreamGaffer", 8765), ("MPC-HC", 24680), ("Kodi", 8080)],
        reservations=reservations,
        elevate=grant_only_mpc,
        pending_path=pending_path,
        own_names=("StreamGaffer",),
    )
    result = mixed.protect()

    assert result["restart"] is True
    assert "Kodi could not be protected while open. Close it" in (
        result["message"]
    )
    assert "StreamGaffer could not be protected while in use" in (
        result["message"]
    )
    assert mixed.is_pending() is True

    reservations.ranges.append((8765, 8765, True))
    pending_path.unlink()
    result = mixed.protect()

    assert result["restart"] is False
    assert "Close it and press Protect my connections again" in (
        result["message"]
    )
    assert "Restart" not in result["message"]
    assert mixed.is_pending() is False

    print(
        "✓ An open player is asked to be closed; only StreamGaffer's "
        "own connections ask for a restart"
    )

    reservations = WindowsPortReservations(
        run=lambda: "  8765  8765  *\n", clock=lambda: 0.0
    )

    assert reservations.excluded_ranges() == ((8765, 8765, True),)

    reservations.run = lambda: ""

    assert reservations.excluded_ranges() == ((8765, 8765, True),)

    reservations.forget()

    assert reservations.excluded_ranges() == ()

    print("✓ The cached list of ranges can be dropped after a change")

finally:

    temporary.cleanup()

print()
print("✓ Port protection test passed")
