from app import media_server_identity
from app.api import routes
from app.api.server import OrionAPIServer
from app.media_server_identity import (
    identify_media_server,
    saved_address_notes,
    wrong_server_note,
)


print("=" * 60)
print("MEDIA SERVER IDENTITY TEST")
print("=" * 60)
print()


# Both replies are real, captured on 21 September 2026 from Emby Server
# 4.10.0.40 (native install) and Jellyfin 12.0.0 (Docker), each read
# from /System/Info/Public with no key. The one verified difference:
# Jellyfin says ProductName "Jellyfin Server"; Emby has no ProductName.
EMBY_REPLY = {
    "LocalAddresses": [],
    "RemoteAddresses": [],
    "ServerName": "MINI",
    "Version": "4.10.0.40",
    "Id": "7d1c9393fd094d6b9364cf09a7570f3a",
}
JELLYFIN_REPLY = {
    "LocalAddress": "http://172.17.0.3:8096",
    "ServerName": "TrickyHome",
    "Version": "12.0.0",
    "ProductName": "Jellyfin Server",
    "OperatingSystem": "",
    "Id": "2c44da19e94c4281ac4e2f4e77849b2d",
    "StartupWizardCompleted": True,
}


class FakeResponse:

    def __init__(self, status_code=200, payload=None):

        self.status_code = status_code
        self._payload = payload

    def json(self):

        if self._payload is None:
            raise ValueError("no payload")

        return self._payload


class FakeSession:

    def __init__(self, response=None, error=None):

        self.response = response
        self.error = error
        self.calls = []

    def get(self, url, headers=None, timeout=None):

        self.calls.append(
            {"url": url, "headers": headers, "timeout": timeout}
        )

        if self.error is not None:
            raise self.error

        return self.response


def identify(payload=None, status=200, error=None):

    return identify_media_server(
        "http://192.168.1.50:8096",
        session=FakeSession(FakeResponse(status, payload), error),
    )


# ---- Telling the two apart -----------------------------------------

assert identify(EMBY_REPLY) == {"kind": "Emby", "name": "MINI"}
assert identify(JELLYFIN_REPLY) == {
    "kind": "Jellyfin",
    "name": "TrickyHome",
}

print("✓ Emby and Jellyfin are told apart by their own public reply")

# The check asks the open info page only: no key, at the exact address.
probe = FakeSession(FakeResponse(200, EMBY_REPLY))
identify_media_server("http://192.168.1.50:8097", session=probe)

assert probe.calls[0]["url"] == (
    "http://192.168.1.50:8097/System/Info/Public"
)
assert probe.calls[0]["headers"] is None
assert probe.calls[0]["timeout"] == media_server_identity.IDENTITY_TIMEOUT
assert media_server_identity.IDENTITY_TIMEOUT <= 2

print("✓ The check sends no key and waits only a moment")

# Nothing recognisable means no claim at all.
assert identify_media_server("", session=FakeSession()) is None
assert identify(error=OSError("refused")) is None
assert identify(status=404) is None
assert identify(status=401) is None
assert identify(None) is None
assert identify(["not", "a", "dict"]) is None
assert identify({"Version": "1.0"}) is None
assert identify({"ServerName": "x", "ProductName": "Plex Media Server"}) is None
# Plex-like or unknown servers that happen to send Id and Version but
# name their product are not called Emby.
assert (
    identify({"Id": "1", "Version": "1", "ProductName": "Other Server"})
    is None
)

print("✓ An offline server, wrong port or other program makes no claim")

# ---- The warning wording -------------------------------------------

assert wrong_server_note("Emby", "127.0.0.1:8096", None) is None
assert (
    wrong_server_note(
        "Emby",
        "127.0.0.1:8096",
        {"kind": "Emby", "name": "MINI"},
    )
    is None
)

emby_wrong = wrong_server_note(
    "Emby",
    "localhost:8096",
    {"kind": "Jellyfin", "name": "TrickyHome"},
)
assert "Emby address localhost:8096 is answered by Jellyfin" in emby_wrong
assert '"TrickyHome"' in emby_wrong
assert "port 8096" in emby_wrong
assert "localhost" in emby_wrong
assert "different port" in emby_wrong

jellyfin_wrong = wrong_server_note(
    "Jellyfin",
    "127.0.0.1:8096",
    {"kind": "Emby", "name": ""},
)
assert (
    "Jellyfin address 127.0.0.1:8096 is answered by Emby" in jellyfin_wrong
)
# No server name known: no empty brackets.
assert "()" not in jellyfin_wrong
assert "server name" not in jellyfin_wrong

print("✓ A swapped address is explained in plain words, both directions")


# ---- Checking both saved addresses at once -------------------------


class FakeController:

    def __init__(self, host, answering=None, error=None):

        self.host = host
        self.answering = answering
        self.error = error

    def configured_host(self):

        return self.host

    def identify_server(self):

        if self.error is not None:
            raise self.error

        return self.answering


notes = saved_address_notes(
    {
        "jellyfin": (
            "Jellyfin",
            FakeController(
                "localhost:8096", {"kind": "Emby", "name": "MINI"}
            ),
        ),
        "emby": (
            "Emby",
            FakeController(
                "localhost:8096",
                {"kind": "Jellyfin", "name": "TrickyHome"},
            ),
        ),
    }
)
assert "answered by Emby" in notes["jellyfin"]
assert "answered by Jellyfin" in notes["emby"]

correct = saved_address_notes(
    {
        "jellyfin": (
            "Jellyfin",
            FakeController(
                "localhost:8096",
                {"kind": "Jellyfin", "name": "TrickyHome"},
            ),
        ),
        "emby": (
            "Emby",
            FakeController(
                "localhost:8097", {"kind": "Emby", "name": "MINI"}
            ),
        ),
    }
)
assert correct == {"jellyfin": None, "emby": None}

# Only the addresses that are saved are checked; offline, unrecognised
# and crashing checks say nothing (Rule 0: never a fault for something
# that simply is not there).
quiet = saved_address_notes(
    {
        "jellyfin": ("Jellyfin", FakeController("")),
        "emby": ("Emby", FakeController("10.0.0.5:8096", None)),
    }
)
assert quiet == {"jellyfin": None, "emby": None}

broken = saved_address_notes(
    {
        "jellyfin": (
            "Jellyfin",
            FakeController("x:8096", error=RuntimeError("boom")),
        ),
        "emby": ("Emby", FakeController("")),
    }
)
assert broken == {"jellyfin": None, "emby": None}

print("✓ Only a real mix-up produces a warning; silence otherwise")


# ---- The page check: read-only, local only, after page load --------

original_jellyfin = routes.JellyfinController
original_emby = routes.EmbyController
routes.JellyfinController = lambda: FakeController(
    "localhost:8096", {"kind": "Emby", "name": "MINI"}
)
routes.EmbyController = lambda: FakeController(
    "localhost:8096", {"kind": "Jellyfin", "name": "TrickyHome"}
)

try:
    client = OrionAPIServer().app.test_client()

    response = client.get("/setup/server-address-check")
    body = response.get_json()

    assert response.status_code == 200
    assert response.headers["Cache-Control"].startswith("no-store")
    assert "answered by Emby" in body["jellyfin"]
    assert "answered by Jellyfin" in body["emby"]
    assert set(body) == {"jellyfin", "emby"}

    remote = client.get(
        "/setup/server-address-check",
        environ_overrides={"REMOTE_ADDR": "192.168.1.9"},
    )
    assert remote.status_code == 403

    routes.JellyfinController = lambda: FakeController("")
    routes.EmbyController = lambda: FakeController("")

    nothing = client.get("/setup/server-address-check").get_json()
    assert nothing == {"jellyfin": None, "emby": None}
finally:
    routes.JellyfinController = original_jellyfin
    routes.EmbyController = original_emby

print("✓ Setup and Settings can ask for the check after they load, "
      "from this PC only")

print()
print("✓ Media server identity test passed")
