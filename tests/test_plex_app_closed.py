"""Closing the Plex desktop app mid-film must end the session in
StreamGaffer's eyes at once. The Plex server keeps listing a film for about
three minutes after its player disappears, which left the screen at 23 Hz."""

import socket
from unittest.mock import patch

from app.plex_controller import PlexController
from app.secure_settings import SecureSettingsStore


def fake_getaddrinfo(host, *_args, **_kwargs):

    return [(socket.AF_INET, socket.SOCK_STREAM, 6, "", ("192.168.1.50", 0))]


class FakeConfiguration:

    def read(self, kind):
        return {"playback": {"plex_host": "192.168.1.50:32400",
                             "plex_device_name": ""}}


class FakeSecureSettings:

    PLEX_TOKEN = SecureSettingsStore.PLEX_TOKEN

    def get(self, name):
        return "a-plex-token-value-1234" if name == self.PLEX_TOKEN else None


class FakeResponse:

    status_code = 200

    def __init__(self, payload):
        self._payload = payload

    def json(self):
        return self._payload


class FakeSession:

    def __init__(self, sessions):
        self.sessions = sessions

    def get(self, url, headers=None, timeout=None):
        return FakeResponse({"MediaContainer": {"Metadata": self.sessions}})


def film(platform, address="127.0.0.1", key="1"):

    return {
        "sessionKey": key,
        "Player": {"address": address, "platform": platform,
                   "product": "Plex", "title": "MINI"},
        "Media": [],
    }


def controller(sessions, app_running):

    return PlexController(
        configuration=FakeConfiguration(),
        secure_settings=FakeSecureSettings(),
        session=FakeSession(sessions),
        hostname=lambda: "MINI",
        app_running=lambda: app_running,
    )


with patch("socket.getaddrinfo", fake_getaddrinfo):

    playing = [film("Windows")]
    assert controller(playing, True).now_playing() is not None

    print("✓ A Windows Plex session is reported while the app is running")

    assert controller(playing, False).now_playing() is None

    print("✓ ...and is treated as stopped once the Plex app is closed, "
          "even though the server still lists it")

    browser = [film("Chrome")]
    assert controller(browser, False).now_playing() is not None

    print("✓ A browser session on this PC is never judged by the desktop app")

    other_device = [film("Windows", address="192.168.1.77")]
    other_device[0]["Player"]["title"] = "SOMEONE-ELSE"
    assert controller(other_device, False).now_playing() is None

    print("✓ Another device's session is still ignored, as before")


# The real check: Plex player programs count, a Plex server does not.
class FakeProcess:

    def __init__(self, name):
        self.info = {"name": name}


def running(names):

    with patch("psutil.process_iter",
               lambda attrs: [FakeProcess(n) for n in names]):
        return PlexController._plex_app_running()


assert running(["explorer.exe", "Plex.exe"]) is True
assert running(["Plex HTPC.exe"]) is True
assert running(["PlexMediaPlayer.exe"]) is True
assert running(["explorer.exe", "chrome.exe"]) is False
assert running(["Plex Media Server.exe", "PlexScriptHost.exe"]) is False

print("✓ Plex player programs count as the app running; a Plex server and "
      "its helpers do not")


def broken(_attrs):
    raise RuntimeError("cannot list processes")


with patch("psutil.process_iter", broken):
    assert PlexController._plex_app_running() is True

print("✓ If the process list cannot be read, the app is assumed to be "
      "running (a film is never wrongly ended)")

print()
print("✓ Plex app closed test passed")
