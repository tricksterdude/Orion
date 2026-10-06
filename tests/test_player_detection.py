import tempfile
from pathlib import Path

from app.player_detection import (
    PLAYERS,
    PlayerDetector,
    PlayerLocationError,
    PlayerLocationStore,
    apply_to_controllers,
)


print("=" * 60)
print("PLAYER DETECTION TEST")
print("=" * 60)
print()


class FakeRegistry:
    """Just enough of winreg: a dict of {(hive, key): {value: data}}."""

    HKEY_LOCAL_MACHINE = "HKLM"
    HKEY_CURRENT_USER = "HKCU"

    def __init__(self, keys):
        self.keys = keys

    def OpenKey(self, hive, key):
        if (hive, key) not in self.keys and not any(
            h == hive and k.startswith(key + "\\") for h, k in self.keys
        ):
            raise OSError("no such key")
        return _Opened(hive, key)

    def EnumKey(self, opened, index):
        prefix = opened.key + "\\"
        children = sorted(
            {
                k[len(prefix):].split("\\")[0]
                for h, k in self.keys
                if h == opened.hive and k.startswith(prefix)
            }
        )
        if index >= len(children):
            raise OSError("done")
        return children[index]

    def QueryValueEx(self, opened, name):
        values = self.keys.get((opened.hive, opened.key), {})
        if name not in values:
            raise OSError("no such value")
        return values[name], 1


class _Opened:
    def __init__(self, hive, key):
        self.hive, self.key = hive, key

    def __enter__(self):
        return self

    def __exit__(self, *args):
        return False


def make_file(path):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_bytes(b"x")
    return path


with tempfile.TemporaryDirectory() as raw:
    root = Path(raw)
    program_files = root / "Program Files"
    local = root / "Local"
    environment = {
        "ProgramFiles": str(program_files),
        "LOCALAPPDATA": str(local),
    }
    store_path = root / "data" / "player_locations.json"

    def detector(registry=None, **extra):
        return PlayerDetector(
            store=PlayerLocationStore(store_path),
            environment=environment,
            registry=registry or FakeRegistry({}),
            which=lambda name: None,
            drives=extra.pop("drives", []),
            **extra,
        )

    # Nothing installed: every player is reported as not found.
    rows = detector().detect()
    assert len(rows) == len(PLAYERS)
    assert not any(row["installed"] for row in rows)
    print("✓ A PC with no players reports none as installed")

    # Usual folders.
    make_file(program_files / "MPC-HC" / "mpc-hc64.exe")
    make_file(local / "Programs" / "Stremio" / "stremio-shell-ng.exe")
    by_id = {row["id"]: row for row in detector().detect()}
    assert by_id["mpc-hc"]["installed"]
    assert by_id["mpc-hc"]["source"] == "default"
    assert by_id["stremio"]["installed"]
    assert not by_id["mpc-be"]["installed"]
    assert not by_id["vlc"]["installed"]
    print("✓ Players in their usual folders are found")

    # Windows' own record points at a player kept somewhere unusual.
    elsewhere = make_file(root / "Games" / "Players" / "MPC-BE" / "mpc-be64.exe")
    uninstall = r"SOFTWARE\Microsoft\Windows\CurrentVersion\Uninstall"
    registry = FakeRegistry(
        {
            ("HKLM", uninstall + r"\MPC-BE"): {
                "DisplayName": "MPC-BE 1.9.1",
                "InstallLocation": str(elsewhere.parent),
            },
            # A different program whose name merely starts the same way.
            ("HKLM", uninstall + r"\Other"): {
                "DisplayName": "MPC-BEAST Toolkit",
                "InstallLocation": str(root / "nowhere"),
            },
        }
    )
    by_id = {row["id"]: row for row in detector(registry).detect()}
    assert by_id["mpc-be"]["installed"]
    assert by_id["mpc-be"]["source"] == "windows"
    assert by_id["mpc-be"]["path"] == str(elsewhere)
    print("✓ A player Windows has recorded in another folder is found")

    app_paths = r"SOFTWARE\Microsoft\Windows\CurrentVersion\App Paths"
    vlc = make_file(root / "Portable" / "vlc.exe")
    registry = FakeRegistry(
        {("HKCU", app_paths + r"\vlc.exe"): {"": str(vlc)}}
    )
    by_id = {row["id"]: row for row in detector(registry).detect()}
    assert by_id["vlc"]["installed"] and by_id["vlc"]["source"] == "windows"
    print("✓ App Paths entries are used too")

    # Typed-in folder.
    custom = make_file(root / "D" / "Cinema" / "VLC" / "vlc.exe")
    found = detector().set_manual_location("vlc", str(custom.parent))
    assert found == custom
    by_id = {row["id"]: row for row in detector().detect()}
    assert by_id["vlc"]["installed"] and by_id["vlc"]["source"] == "manual"
    assert by_id["vlc"]["path"] == str(custom)
    print("✓ A typed-in folder is saved and used")

    # The folder one level up is fine too; quotes are stripped.
    assert (
        detector().resolve_typed_location("vlc", f'"{custom.parent.parent}"')
        == custom
    )
    print("✓ The folder above, with quotes pasted in, still works")

    # A typed-in folder that goes away falls back and explains.
    custom.unlink()
    by_id = {row["id"]: row for row in detector().detect()}
    assert not by_id["vlc"]["installed"]
    assert "no longer has the program" in by_id["vlc"]["problem"]
    print("✓ A typed-in folder that has gone is reported, not trusted")

    # Bad input gets a plain reason and nothing is saved.
    for bad, expected in (
        ("", "Type the folder"),
        ("relative\\path", "full path"),
        ("\\\\server\\share\\vlc", "full path"),
        (str(root / "missing"), "does not exist"),
        (str(root), "was not found in that folder"),
    ):
        try:
            detector().set_manual_location("mpv", bad)
        except PlayerLocationError as error:
            assert expected in str(error), (bad, str(error))
        else:
            raise AssertionError(f"accepted {bad!r}")

    # A real file that is not the player is refused: only the known program
    # names are ever accepted, so a typed path cannot make StreamGaffer run
    # something else.
    other = make_file(root / "D" / "evil.exe")
    try:
        detector().set_manual_location("mpv", str(other))
    except PlayerLocationError as error:
        assert "not mpv" in str(error)
    else:
        raise AssertionError("accepted an unrelated program")
    assert "mpv" not in PlayerLocationStore(store_path).manual()
    print("✓ Bad folders and unrelated programs are refused with a reason")

    try:
        detector().resolve_typed_location("nonsense", str(root))
    except PlayerLocationError:
        pass
    else:
        raise AssertionError("accepted an unknown player")

    # Forgetting a typed-in folder.
    make_file(custom)
    detector().set_manual_location("vlc", str(custom))
    detector().forget_manual_location("vlc")
    assert "vlc" not in PlayerLocationStore(store_path).manual()
    print("✓ A typed-in folder can be forgotten")

    # The wider search finds players on another drive and remembers them.
    drive = root / "E-drive"
    potplayer = make_file(drive / "Apps" / "PotPlayer" / "PotPlayerMini64.exe")
    make_file(drive / "Windows" / "System32" / "kodi.exe")
    search = detector(drives=[str(drive)])
    results = search.search_drives()
    assert results == {"potplayer": potplayer}, results
    by_id = {row["id"]: row for row in detector().detect()}
    assert by_id["potplayer"]["installed"]
    assert by_id["potplayer"]["source"] == "search"
    assert not by_id["kodi"]["installed"]
    print("✓ The wider search finds players on other drives, skips Windows' "
          "own folders, and remembers what it found")

    # Search stops when it runs out of time.
    ticks = iter(range(0, 1000, 100))
    limited = detector(drives=[str(drive)], clock=lambda: next(ticks))
    assert limited.search_drives() == {}
    print("✓ The wider search gives up after its time limit")

    # A player with a minimum version is found but flagged when it is older
    # (test PC, 6 October 2026: MPC-HC 2.8.1 with StreamGaffer needing 2.8.2).
    versions = {"mpc-hc64.exe": "2.8.1.0"}

    def reader(path):
        return versions.get(Path(path).name)

    old = PlayerDetector(
        store=PlayerLocationStore(store_path),
        environment=environment,
        registry=FakeRegistry({}),
        which=lambda name: None,
        drives=[],
        version_reader=reader,
    )
    row = {r["id"]: r for r in old.detect()}["mpc-hc"]
    assert row["installed"] is True and row["outdated"] is True
    assert row["version"] == "2.8.1.0"
    assert "2.8.1.0 is installed" in row["problem"]
    assert "2.8.2" in row["problem"] and "Detect players" in row["problem"]

    versions["mpc-hc64.exe"] = "2.8.2.0"
    row = {r["id"]: r for r in old.detect()}["mpc-hc"]
    assert row["outdated"] is False and row["problem"] is None

    versions.clear()  # unreadable: nothing is claimed
    row = {r["id"]: r for r in old.detect()}["mpc-hc"]
    assert row["outdated"] is False and row["version"] is None
    # Players without a minimum are never flagged.
    assert not {r["id"]: r for r in old.detect()}["stremio"]["outdated"]
    print("? A player older than StreamGaffer can use is found and flagged "
          "with its version and what to do")

    from app.file_version import read_file_version
    assert read_file_version(Path(raw) / "missing.exe") is None
    assert read_file_version(str(Path(__file__))) is None  # no version resource
    import sys
    reading = read_file_version(sys.executable)
    assert reading is None or reading.count(".") == 3
    print("? Reading a program's version never raises, and reports nothing "
          "when there is none")

    # Detection results are reused for a few seconds (the dashboard asks
    # often), but never past a typed folder, a search, or a fresh request.
    ticks = [0.0]
    cached = PlayerDetector(
        store=PlayerLocationStore(store_path),
        environment=environment,
        registry=FakeRegistry({}),
        which=lambda name: None,
        drives=[],
        cache_seconds=4,
        clock=lambda: ticks[0],
    )
    assert not {r["id"]: r for r in cached.detect()}["nuvio"]["installed"]
    make_file(program_files / "Nuvio" / "Nuvio.exe")
    assert not {r["id"]: r for r in cached.detect()}["nuvio"]["installed"]
    ticks[0] = 5.0  # past the cache
    assert {r["id"]: r for r in cached.detect()}["nuvio"]["installed"]
    (program_files / "Nuvio" / "Nuvio.exe").unlink()
    assert {r["id"]: r for r in cached.detect()}["nuvio"]["installed"]
    assert not {r["id"]: r for r in cached.detect(fresh=True)}["nuvio"]["installed"]
    make_file(program_files / "Nuvio" / "Nuvio.exe")
    assert {r["id"]: r for r in cached.detect(fresh=True)}["nuvio"]["installed"]
    print("? Detection answers are reused briefly, and a fresh request or a "
          "change of folders always looks again")

    # Handing locations to the controllers.
    class Controller:
        executable = Path()

    controllers = {"vlc": Controller(), "mpc-hc": Controller()}
    apply_to_controllers(detector().detect(), controllers)
    assert controllers["mpc-hc"].executable == (
        program_files / "MPC-HC" / "mpc-hc64.exe"
    )
    # VLC was forgotten above, so its controller is left alone.
    assert controllers["vlc"].executable == Path()
    print("✓ Found locations are handed to the player controllers")

# The Detect panel folds players that are not found into one list, so a PC
# with one player does not show ten "Not found" rows (Richard, 6 October).
panel_source = (
    Path(__file__).resolve().parents[1]
    / "app" / "api" / "templates" / "_player_detection.html"
).read_text(encoding="utf-8")
assert "Not found on this PC (" in panel_source
assert "(player.installed ? list : missingList).append(row)" in panel_source
print("✓ The Detect panel folds not-found players into one list")

print()
print("✓ Player detection test passed")
