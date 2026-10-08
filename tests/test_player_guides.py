import copy
import tempfile
from pathlib import Path
from types import SimpleNamespace

from app.api import routes
from app.api.server import OrionAPIServer
from app.player_detection import PLAYERS_BY_ID, PlayerDetector, PlayerLocationStore
from app.player_guide_checks import run_checks
from app.player_guides import GUIDES, guide_for


print("=" * 60)
print("PLAYER SETUP GUIDES TEST")
print("=" * 60)
print()

# Every guide is complete and belongs to a player StreamGaffer can detect.
assert set(GUIDES) == {
    "mpc-be", "mpc-hc", "vlc", "jellyfin", "emby", "plex", "kodi",
    "mpv", "potplayer", "stremio", "nuvio",
}

for identifier, guide in GUIDES.items():
    # A server is not a program found on this PC, so it has no detection
    # entry and no separate "in StreamGaffer" steps (its settings are the
    # form at the top of the page).
    if guide.kind == "player":
        assert identifier in PLAYERS_BY_ID
        assert guide.in_streamgaffer or identifier in (
            "potplayer", "stremio", "nuvio"
        )
    assert guide.in_player and guide.good_to_know
    assert all(step.title and step.detail for step in guide.in_player)
    assert all(step.title and step.detail for step in guide.in_streamgaffer)
    assert guide.document.endswith("-setup-guide.md")
    # The in-app guide and the document next to it say the same thing about
    # the things that cost the most time on the test PC.
    text = " ".join(step.detail for step in guide.in_player)

    if identifier.startswith("mpc-"):
        assert "Remember file position" in text
        assert "eng" in text
        assert "13579" in text
    elif identifier == "stremio":
        assert "External Player" in text and ".m3u" in text
        assert "Choose Stremio's player in Windows" in text
    elif identifier == "nuvio":
        assert "Link existing configuration" in text and "Addons" in text
        assert "Launch Nuvio" in text
    elif identifier == "mpv":
        assert "mpv.conf" in text and "input-ipc-server" in text
        assert "only when it starts" in text  # close it and open it again
    elif identifier == "potplayer":
        assert "26.08.19" in text and "administrator" in text
        assert "extra PotPlayer windows" in text
    elif identifier == "kodi":
        assert "Allow remote control via HTTP" in text and "8080" in text
        assert "Adjust display refresh rate" in text
    elif identifier == "plex":
        assert "X-Plex-Token" in text and "Dashboard" in text
        assert "32400" in text and "desktop app" in text
    elif identifier == "emby":
        assert "API Keys" in text and "Devices" in text and "Docker" in text
        assert "Display Control" in text and "Video Player" in text
    elif identifier == "jellyfin":
        assert "API Keys" in text and "Devices" in text
        assert "desktop app" in text and "browser" in text
    else:
        # VLC: the web interface and its password are what cost the time.
        assert "Web" in text and "Lua HTTP" in text and "8080" in text
        assert "password" in text.casefold()
        # the passthrough tick is under Output modules, not on the simple Audio page
        assert "Windows Multimedia Device output" in text and "Use S/PDIF" not in text

assert GUIDES["mpc-hc"].minimum_version == "2.8.2"
assert "2.8.2" in GUIDES["mpc-hc"].in_player[0].detail
assert guide_for("MPC-BE") is GUIDES["mpc-be"]
assert guide_for("vlc") is GUIDES["vlc"]
assert guide_for("nothing-here") is None and guide_for("") is None and guide_for(None) is None
print("✓ Each guide is complete, matches a detectable player, and names the "
      "version, port and settings that mattered")


class Controller:
    def __init__(self, running=False, reachable=False, outdated=None, problem=None):
        self._running, self._reachable = running, reachable
        self._outdated, self._problem = outdated, problem

    def is_running(self):
        return self._running

    def is_reachable(self):
        return self._reachable

    def outdated_version(self):
        return self._outdated

    def port_problem(self):
        return self._problem


def rows(*installed):
    return [
        {"id": name, "name": name, "installed": True, "path": "C:\\" + {"mpc-hc": "mpc-hc64", "mpc-be": "mpc-be64"}.get(name, name) + ".exe",
         "source": "default", "kind": "player", "problem": None}
        for name in installed
    ]


def states(checks):
    return {check["label"]: check["state"] for check in checks}


profile = {
    "providers": ["MPC-HC"],
    "media": {"playback": {"mpc_hc_port": 24680, "stremio_external_player": "mpc-hc"}},
}

# Everything right.
good = run_checks("mpc-hc", rows("mpc-hc"), profile,
                  Controller(running=True, reachable=True), "2.8.2",
                  association="Applications\\mpc-hc64.exe")
assert all(check["state"] in {"ok"} for check in good), good
print("✓ A correctly set up, running player passes every check")

# What Windows opens .m3u files with decides whether Stremio's hand-off
# works, and the Windows 11 dialog sometimes offers only "Just once".
def handoff(association):
    result = run_checks("mpc-hc", rows("mpc-hc"), profile,
                        Controller(running=True, reachable=True), "2.8.2",
                        association=association)
    return [c for c in result if c["label"] == "Stremio hands its films to it"][0]

assert handoff("Applications\\mpc-hc64.exe")["state"] == "ok"
assert handoff(None)["state"] == "info"
wrong = handoff("Applications\\vlc.exe")
assert wrong["state"] == "todo"
assert wrong["detail"].startswith("Stremio's external player is MPC-HC, but Windows opens .m3u files with another application.")
assert "Change the default player for .m3u files in Windows apps settings" in wrong["detail"]
assert wrong["link"] == {"text": "here", "href": "ms-settings:defaultapps"}
assert "Applications\\vlc.exe" not in wrong["detail"]  # no registry text quoted at the person
print("? The Stremio hand-off check reads what Windows really opens .m3u "
      "files with")

# VLC registers its own file type, so Windows records "VLC.m3u", not
# "Applications\vlc.exe": that still counts as VLC being the .m3u player.
vlc_profile = {
    "providers": ["VLC"],
    "media": {"playback": {"vlc_host": "localhost:8080", "stremio_external_player": "vlc"}},
}

def vlc_handoff(association, external="vlc"):
    prof = {"providers": ["VLC"], "media": {"playback": {
        "vlc_host": "localhost:8080", "stremio_external_player": external}}}
    result = run_checks("vlc", rows("vlc"), prof, Controller(running=True, reachable=True),
                        association=association)
    return [c for c in result if c["label"] == "Stremio hands its films to it"][0]

assert vlc_handoff("VLC.m3u")["state"] == "ok"
assert vlc_handoff("Applications\\vlc.exe")["state"] == "ok"
assert vlc_handoff("Applications\\mpc-hc64.exe")["state"] == "todo"
assert vlc_handoff("VLC.m3u", external="mpv")["state"] == "info"
print("? VLC counts as the Stremio hand-off player when Windows opens .m3u with VLC")

# Reading that from the registry.
class FakeRegistry:
    HKEY_CURRENT_USER = "HKCU"

    def __init__(self, value=None):
        self.value = value

    def OpenKey(self, hive, key):
        if self.value is None:
            raise OSError("no key")
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def QueryValueEx(self, key, name):
        assert name == "ProgId"
        return self.value, 1

from app.windows_file_associations import m3u_default_application
assert m3u_default_application(FakeRegistry("Applications\\mpc-hc64.exe")) == "Applications\\mpc-hc64.exe"
assert m3u_default_application(FakeRegistry(None)) is None
assert m3u_default_application(FakeRegistry("  ")) is None
# Windows 11 keeps the newer "Open with" choice under UserChoiceLatest and can
# leave the old UserChoice record behind (test PC, 8 October 2026: Windows
# showed VLC while UserChoice still said mpv). The newer record must win.
class KeyedRegistry:
    HKEY_CURRENT_USER = "HKCU"

    def __init__(self, values):
        self.values = values
        self.current = None

    def OpenKey(self, hive, path):
        name = path.rsplit("\\", 1)[-1]
        if name not in self.values:
            raise OSError("no key")
        self.current = name
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False

    def QueryValueEx(self, key, name):
        assert name == "ProgId"
        return self.values[self.current], 1

assert m3u_default_application(KeyedRegistry({"UserChoice": "Applications\\mpv.exe", "UserChoiceLatest": "VLC.m3u"})) == "VLC.m3u"
# the shape actually seen on the test PC: UserChoiceLatest\ProgId (a key) holds the value
assert m3u_default_application(KeyedRegistry({"UserChoice": "Applications\\mpv.exe", "ProgId": "VLC.m3u"})) == "VLC.m3u"
assert m3u_default_application(KeyedRegistry({"UserChoice": "Applications\\mpv.exe"})) == "Applications\\mpv.exe"
assert m3u_default_application(KeyedRegistry({"UserChoiceLatest": "VLC.m3u"})) == "VLC.m3u"
assert m3u_default_application(KeyedRegistry({"UserChoice": "Applications\\mpv.exe", "UserChoiceLatest": "  "})) == "Applications\\mpv.exe"
print("✓ The newer Windows .m3u choice (UserChoiceLatest) wins over the old record, for every Stremio player's hand-off check")
print("? The .m3u choice is read from the registry, and a missing one is None")

# Not installed.
missing = run_checks("mpc-hc", [], profile, Controller(), "2.8.2")
assert len(missing) == 1 and missing[0]["state"] == "todo"
assert "Detect players" in missing[0]["detail"]

# MPC-HC 2.8.1 running: says the version is the problem.
old = run_checks("mpc-hc", rows("mpc-hc"), profile,
                 Controller(running=True, outdated="2.8.1.0"), "2.8.2")
verdict = states(old)
assert verdict["The version is new enough"] == "todo"
detail = {c["label"]: c["detail"] for c in old}["The version is new enough"]
assert "2.8.1.0" in detail and "2.8.2" in detail
print("✓ An older MPC-HC is named as the problem, with both versions")

# Installed but closed, and too old: the detection row already says so.
too_old_rows = rows("mpc-hc")
too_old_rows[0].update(
    outdated=True, version="2.8.1.0",
    problem="MPC-HC 2.8.1.0 is installed, but StreamGaffer needs MPC-HC 2.8.2 or newer.",
)
shut = run_checks("mpc-hc", too_old_rows, profile, Controller(), "2.8.2")
assert states(shut)["The version is new enough"] == "todo"
assert "2.8.1.0 is installed" in {c["label"]: c["detail"] for c in shut}["The version is new enough"]
print("? A closed, too-old MPC-HC fails the version check with its version")

# Running but silent on the saved port.
silent = run_checks("mpc-hc", rows("mpc-hc"), profile,
                    Controller(running=True, reachable=False), "2.8.2")
assert states(silent)["StreamGaffer can reach the web interface"] == "todo"
assert "24680" in {c["label"]: c["detail"] for c in silent}["StreamGaffer can reach the web interface"]

# Not open: cannot be checked, which is not a fault.
closed = run_checks("mpc-hc", rows("mpc-hc"), profile, Controller(), "2.8.2")
assert states(closed)["StreamGaffer can reach the web interface"] == "info"
assert states(closed)["The version is new enough"] == "info"

# Not ticked under Playback monitoring: offers the one-click fix.
unticked = run_checks("mpc-be", rows("mpc-be"),
                      {"providers": [], "media": {"playback": {"mpc_be_port": 24685}}},
                      Controller(running=True, reachable=True))
watching = [c for c in unticked if c["label"] == "StreamGaffer is watching it"][0]
assert watching["state"] == "todo" and watching["fix"] == "monitoring"
assert "MPC-BE" in watching["detail"]

# A blocked port is explained in the player's own words.
blocked = run_checks("mpc-be", rows("mpc-be"), profile,
                     Controller(problem={"message": "Windows has taken port 24685."}))
assert states(blocked)["The port is free"] == "todo"
print("✓ Not open is 'cannot check', not a fault; a silent port, an unticked "
      "player and a blocked port each get their own plain message")


# ---- routes and the new-player notice ----
class FakeProfileManager:
    SUPPORTED_PROVIDERS = routes.SetupProfileManager.SUPPORTED_PROVIDERS

    def __init__(self):
        self.profile = {
            "version": 1,
            "media": {"playback": {"player": "Stremio"}, "audio": {}, "display": {}},
            "services": [], "providers": ["Nuvio"],
            "provider_failover": {"enabled": False, "preferred": "", "backup": ""},
        }
        self.done = False
        self.saved = []

    def snapshot(self):
        return copy.deepcopy(self.profile)

    def save(self, profile, mark_complete=True):
        self.saved.append(copy.deepcopy(profile))
        self.profile = copy.deepcopy(profile)

    def completed(self):
        return self.done


original = {
    name: getattr(routes, name)
    for name in ("player_detector", "setup_profile_manager")
}

with tempfile.TemporaryDirectory() as raw:
    root = Path(raw)
    program_files = root / "Program Files"
    (program_files / "MPC-BE").mkdir(parents=True)
    (program_files / "MPC-BE" / "mpc-be64.exe").write_bytes(b"x")
    store = PlayerLocationStore(root / "loc.json")
    routes.player_detector = PlayerDetector(
        store=store, environment={"ProgramFiles": str(program_files)},
        registry=False, which=lambda name: None, drives=[],
    )
    manager = FakeProfileManager()
    routes.setup_profile_manager = manager
    restarts = []

    try:
        client = OrionAPIServer().app.test_client()
        token = routes.settings_management_token

        # Fresh install (never recorded, setup not finished): MPC-BE is new.
        assert [n["id"] for n in routes._new_player_notices()] == ["mpc-be"]
        print("✓ A newly found player with a guide is offered a notice")

        page = client.get("/players/mpc-be/guide")
        html = page.get_data(as_text=True)
        assert page.status_code == 200
        assert "Set up MPC-BE" in html and "Remember file position" in html
        assert "Check it works" in html and "Tick it and restart" in html  # saves, ticks and restarts
        # a guide left open must reload when Setup or Settings changes something (a Delete there
        # used to be undone by saving the stale guide page)
        assert 'id="settings-changed-banner"' in html and "streamgaffer-settings" in html
        print("✓ The guide page shows the steps and the checks")

        # Viewing the guide counts as being shown it.
        assert routes._new_player_notices() == []
        print("✓ Opening the guide clears the notice")

        assert client.get("/players/nothing-here/guide").status_code == 404

        # The tick fix needs the token, ticks once, and offers the restart.
        assert client.post("/players/mpc-be/guide/monitoring",
                           data={"token": "bad"}).status_code == 403
        assert manager.saved == []
        done = client.post("/players/mpc-be/guide/monitoring",
                           data={"token": token}, follow_redirects=True)
        assert manager.saved[-1]["providers"] == ["Nuvio", "MPC-BE"]
        assert "Restart StreamGaffer now" in done.get_data(as_text=True)
        client.post("/players/mpc-be/guide/monitoring", data={"token": token})
        assert len(manager.saved) == 1  # already ticked: nothing saved again
        print("✓ The one-click tick is protected, saves once, and offers a restart")

        # Dismissing.
        store.mark_seen([])  # keep the record, but forget what was seen
        data = store._read()
        data["seen"] = []
        store._write(data)
        assert [n["id"] for n in routes._new_player_notices()] == ["mpc-be"]
        assert client.post("/players/mpc-be/guide/dismiss",
                           data={"token": "bad"}).status_code == 403
        assert client.post("/players/mpc-be/guide/dismiss",
                           data={"token": token}).get_json() == {"ok": True}
        assert routes._new_player_notices() == []
        print("✓ 'Not now' dismisses the notice for good")

        # An install that predates the notice is not nagged about what it has.
        store.path.unlink()
        manager.done = True
        assert routes._new_player_notices() == []
        assert store.seen() == ["mpc-be"]
        print("✓ An existing install is not nagged about players it already has")

        # The dashboard shows the notice when there is one.
        data = store._read()
        data["seen"] = []
        store._write(data)
        home = client.get("/").get_data(as_text=True)
        assert "MPC-BE was found on this PC." in home
        assert "Set up MPC-BE" in home and "Not now" in home
        print("✓ The dashboard shows the notice with the setup link")

        # A too-old MPC-HC: the dashboard and the guide say so in red, with
        # the installed version, even though MPC-HC is closed.
        (program_files / "MPC-HC").mkdir(parents=True)
        (program_files / "MPC-HC" / "mpc-hc64.exe").write_bytes(b"x")
        routes.player_detector = PlayerDetector(
            store=store,
            environment={"ProgramFiles": str(program_files)},
            registry=False, which=lambda name: None, drives=[],
            version_reader=lambda path: (
                "2.8.1.0" if "mpc-hc" in str(path).lower() else None
            ),
        )
        home = client.get("/").get_data(as_text=True)
        assert "MPC-HC needs updating." in home
        assert "MPC-HC 2.8.1.0 is installed, but StreamGaffer needs" in home
        guide_page = client.get("/players/mpc-hc/guide").get_data(as_text=True)
        assert "Wrong version." in guide_page
        assert "2.8.1.0 is installed" in guide_page
        print("✓ A too-old MPC-HC is called out in red on the dashboard and "
              "at the top of its guide")

        # ...and it is not also told "was found, set it up" about that same
        # old version (test PC, 6 October 2026). MPC-BE, which is fine, still is.
        assert 'data-new-player="mpc-hc"' not in home
        assert 'data-new-player="mpc-be"' in home
        assert [n["id"] for n in routes._new_player_notices()] == ["mpc-be"]
        # Once MPC-HC is current the notice appears.
        routes.player_detector = PlayerDetector(
            store=store,
            environment={"ProgramFiles": str(program_files)},
            registry=False, which=lambda name: None, drives=[],
            version_reader=lambda path: (
                "2.8.2.0" if "mpc-hc" in str(path).lower() else None
            ),
        )
        # (opening its guide above counted as seen, so reset that first)
        data = store._read()
        data["seen"] = []
        store._write(data)
        routes._detected_players(fresh=True)
        assert sorted(n["id"] for n in routes._new_player_notices()) == [
            "mpc-be", "mpc-hc",
        ]
        print("✓ A too-old player gets the red notice only; the found notice "
              "waits until it is current")
    finally:
        for name, value in original.items():
            setattr(routes, name, value)

print()
print("✓ Player setup guides test passed")
