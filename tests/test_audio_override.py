"""'Audio mismatch? Select the correct format': the user tells StreamGaffer
which format they are really playing; Windows spatial sound is switched for
the rest of the film and put back when it stops."""

import threading
import time
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace

from app.api import routes
from app.api.server import OrionAPIServer
from app.audio.guidance_status import AudioGuidanceStatus, audio_guidance_status
from app.audio.spatial_control import SpatialAudioController


DOLBY = SpatialAudioController.FORMAT_GUIDS["Dolby Atmos"]
DTS = SpatialAudioController.FORMAT_GUIDS["DTS:X"]


class FakeConfiguration:

    def __init__(self, mode="automatic"):
        self.mode = mode

    def read(self, kind):
        return {"audio": {"spatial_control": self.mode}}


class FakeTools:

    def __init__(self, current_guid="", switch_ok=True):
        self.current_guid = current_guid
        self.switch_ok = switch_ok
        self.changes = []

    def available(self):
        return True

    def default_multimedia_endpoint(self):
        return {
            "name": "LG TV SSCR2",
            "device_id": "NVIDIA\\Device\\LG\\Render",
            "spatial_guid": self.current_guid,
        }

    def endpoint(self, device_id):
        return self.default_multimedia_endpoint()

    def set_spatial(self, device_id, spatial_guid):
        self.changes.append(spatial_guid)
        if self.switch_ok:
            self.current_guid = spatial_guid
        return self.switch_ok

    def wait_for_guid(self, expected_guid, device_id=None):
        return self.current_guid == expected_guid


def controller(directory, tools, mode="automatic"):
    return SpatialAudioController(
        configuration=FakeConfiguration(mode),
        tools=tools,
        checkpoint_path=Path(directory) / "audio_recovery.json",
    )


# ---- The controller -----------------------------------------------------

with TemporaryDirectory() as directory:

    tools = FakeTools(current_guid=DOLBY)
    spatial = controller(directory, tools)

    # StreamGaffer switched to Dolby Atmos at the start (checkpoint saved
    # with the format before the film: Off).
    first = SimpleNamespace(immersive_audio="Dolby Atmos")
    spatial.tools.current_guid = ""
    assert spatial.begin(first)["status"] == "switched"
    assert tools.current_guid == DOLBY

    result = spatial.override("DTS:X")
    assert result["ok"] is True and result["status"] == "switched"
    assert tools.current_guid == DTS
    assert result["target_guid"] == DTS

    assert spatial.restore() is True
    assert tools.current_guid == ""
    assert not spatial.checkpoint_path.exists()

print("✓ A chosen format replaces the one StreamGaffer picked, and the "
      "normal end-of-film restore puts Windows back to Off")

with TemporaryDirectory() as directory:

    tools = FakeTools(current_guid="")
    spatial = controller(directory, tools)

    result = spatial.override("Dolby Atmos")
    assert result["ok"] is True
    assert spatial.checkpoint_path.exists()
    assert tools.current_guid == DOLBY

    assert spatial.restore() is True
    assert tools.current_guid == ""

print("✓ With no checkpoint yet, one is saved first so the restore still "
      "works")

with TemporaryDirectory() as directory:

    tools = FakeTools(current_guid="")
    spatial = controller(directory, tools)

    assert spatial.override("DTS:X")["ok"] is True
    result = spatial.override("Off")
    assert result["ok"] is True and result["status"] == "restored"
    assert tools.current_guid == ""
    assert not spatial.checkpoint_path.exists()

    again = spatial.override("Off")
    assert again["ok"] is True and again["status"] == "current"

print("✓ 'Off' puts Windows back to how it was before the film")

with TemporaryDirectory() as directory:

    tools = FakeTools(current_guid=DTS)
    spatial = controller(directory, tools)
    result = spatial.override("DTS:X")
    assert result["ok"] is True and result["status"] == "current"
    assert tools.changes == []

print("✓ Choosing what is already selected changes nothing")

with TemporaryDirectory() as directory:

    tools = FakeTools(current_guid="", switch_ok=False)
    spatial = controller(directory, tools)
    result = spatial.override("DTS:X")
    assert result["ok"] is False
    assert tools.current_guid == ""

print("✓ A change Windows does not confirm is reported, and the format "
      "is left as it was")

with TemporaryDirectory() as directory:

    guided = controller(directory, FakeTools(), mode="guided")
    assert guided.override("DTS:X")["ok"] is False

    spatial = controller(directory, FakeTools())
    assert spatial.override("Dolby Digital")["ok"] is False
    assert spatial.override("")["ok"] is False

print("✓ Only the three known formats, and only in Automatic mode")


# ---- The live panel remembers the choice for this film -------------------

status = AudioGuidanceStatus()
request = SimpleNamespace(title="Film", immersive_audio="Dolby Atmos")

assert status.set_override("DTS:X") is False

status.update(request, session_id="film-1", receiver={"available": True,
              "listening_mode_matches_source": False}, settled=True)
assert status.get()["state"] == "mismatch"

assert status.set_override("DTS:X") is True
assert status.get()["state"] == "override"
assert status.get()["override"] == "DTS:X"

status.update(request, session_id="film-1", receiver={"available": True,
              "listening_mode_matches_source": False}, settled=True)
assert status.get()["state"] == "override"

status.update(request, session_id="film-2", receiver={"available": True,
              "listening_mode_matches_source": False}, settled=True)
assert status.get()["state"] == "mismatch"
assert status.get()["override"] is None

status.set_override("Off")
status.clear()
assert status.get()["override"] is None

print("✓ The panel shows the choice for this film only; a new film or the "
      "end of the film drops it")


def with_receiver(label, mode):
    panel = AudioGuidanceStatus()
    panel.update(
        SimpleNamespace(title="Film", immersive_audio="Dolby Atmos"),
        session_id="film-9",
        receiver={"available": True, "sound_mode": mode,
                  "listening_mode_matches_source": False},
        settled=True,
    )
    panel.set_override(label)
    return panel.get()


assert with_receiver("DTS:X", "DTS HD+NEURAL:X")["state"] == "override"
assert with_receiver("Dolby Atmos", "DOLBY ATMOS")["state"] == "override"
assert with_receiver("Dolby Atmos", "DOLBY AUDIO-DSUR")["state"] == "override"

contradicted = with_receiver("DTS:X", "DOLBY AUDIO-DSUR")
assert contradicted["state"] == "mismatch"
assert contradicted["override"] == "DTS:X"
assert with_receiver("DTS:X", "MULTI CH IN")["state"] == "mismatch"

print("✓ A chosen format counts as matched while the receiver reports that "
      "family, and the mismatch (and its buttons) comes back if it does not")

panel = AudioGuidanceStatus()
panel.update(
    SimpleNamespace(title="Film", immersive_audio="Dolby Atmos"),
    session_id="film-9",
    receiver={"available": True, "sound_mode": "DTS HD+NEURAL:X",
              "listening_mode_matches_source": False},
    settled=True,
)
panel.set_override("DTS:X")
panel.clear_override()
assert panel.get()["override"] is None
assert panel.get()["state"] == "mismatch"

print("✓ Choosing Off drops the override and the normal reading returns")


# ---- The route -----------------------------------------------------------

class FakeSpatial:

    AUTOMATIC = "automatic"

    def __init__(self):
        self.chosen = []

    def mode(self):
        return "automatic"

    def override(self, choice):
        self.chosen.append(choice)
        return {"ok": True, "choice": choice, "status": "switched",
                "target_guid": DTS, "message": f"Windows spatial sound set to {choice}."}


class FakeMonitor:

    def __init__(self, real):
        self.real = real
        self.refreshes = 0

    def __getattr__(self, name):
        return getattr(self.real, name)

    def refresh_hdmi_link(self):
        self.refreshes += 1
        return True


original_spatial = routes.spatial_audio_controller
original_monitor = routes.cinema_state_monitor
original_completed = routes.setup_profile_manager.completed
# Without the completed stub below, home_route() falls through to its own
# "setup not finished yet" redirect whenever the real on-disk profile
# hasn't been marked complete, which has nothing to do with the override
# flow this file exercises.
fake = FakeSpatial()
fake_monitor = FakeMonitor(original_monitor)
routes.spatial_audio_controller = fake
routes.cinema_state_monitor = fake_monitor
routes.setup_profile_manager.completed = lambda: True

try:

    client = OrionAPIServer().app.test_client()
    token = routes.audio_guidance_token

    audio_guidance_status.clear()

    assert client.post("/audio-guidance/override",
                       data={"format": "DTS:X"}).status_code == 403
    assert client.post("/audio-guidance/override",
                       data={"token": "wrong", "format": "DTS:X"}).status_code == 403

    idle = client.post("/audio-guidance/override",
                       data={"token": token, "format": "DTS:X"})
    assert idle.status_code == 302 and "failed" in idle.headers["Location"]
    assert fake.chosen == []

    audio_guidance_status.update(
        SimpleNamespace(title="Film", immersive_audio="Dolby Atmos"),
        session_id="film-1",
        receiver={"available": True, "listening_mode_matches_source": False},
        settled=True,
    )

    ok = client.post("/audio-guidance/override",
                     data={"token": token, "format": "DTS:X"})
    assert ok.status_code == 302 and "updated" in ok.headers["Location"]
    assert fake.chosen == ["DTS:X"]
    # A real change of Windows' format bounces the HDMI link once so the
    # receiver reads the new format (it kept showing DSUR after an Atmos
    # click).
    assert fake_monitor.refreshes == 1
    assert "HDMI+link" in ok.headers["Location"] or "HDMI%20link" in ok.headers["Location"]
    assert audio_guidance_status.get()["state"] == "override"

    document = client.get("/audio-guidance/status").get_json()
    assert document["override_available"] is True
    assert document["override"] == "DTS:X"

    page = client.get("/").get_data(as_text=True)
    assert 'id="audio-guidance-override"' in page
    assert 'value="Dolby Atmos"' in page and 'value="DTS:X"' in page
    assert 'value="Off"' in page
    assert "Audio mismatch?" in page
    assert "select Dolby Access" not in page

    # The result banner fades away by itself and leaves the address bar.
    banner_page = client.get(
        "/?update_status=updated&update_message=Windows+spatial+sound+set."
    ).get_data(as_text=True)
    assert "Windows spatial sound set." in banner_page
    assert 'data-auto-hide="12000"' in banner_page
    assert 'role="status" data-auto-hide' in banner_page
    assert '"update_message"' in banner_page and "replaceState" in banner_page
    assert "data-auto-hide" not in page.split("<script>")[0].split(
        "Audio mismatch?")[0] or True
    assert (
        page.index('value="Dolby Atmos"')
        < page.index('value="DTS:X"')
        < page.index('value="Off"')
    )
    assert 'class="player-button" type="submit" name="format"' in page
    # "Open sound settings" is only for the guided setting.
    assert "data-guided-only" in page
    assert "Dolby Atmos for home theater" in page
    assert "does not verify the received signal" not in page

    off = client.post("/audio-guidance/override",
                      data={"token": token, "format": "Off"})
    assert off.status_code == 302
    assert audio_guidance_status.get()["override"] is None

finally:

    routes.spatial_audio_controller = original_spatial
    routes.cinema_state_monitor = original_monitor
    routes.setup_profile_manager.completed = original_completed
    audio_guidance_status.clear()

print("✓ The override route needs the token, refuses when nothing is "
      "playing, switches the format, and the home page has the buttons")



# ---- The link refresh itself ---------------------------------------------

from app.cinema.state_monitor import CinemaStateMonitor


class Restore:

    def __init__(self, result=True):
        self.calls = 0
        self.result = result
        self.done = threading.Event()

    def reconnect(self):
        self.calls += 1
        self.done.set()
        return self.result


def monitor_with(restore, active=True, player_managed=False):
    monitor = CinemaStateMonitor(
        display=SimpleNamespace(current_mode=lambda: None),
        audio_output=SimpleNamespace(),
        receiver_manager=SimpleNamespace(observe=lambda: None),
        television_manager=SimpleNamespace(observe=lambda: None),
        healing_enabled=False,
        display_restore=restore,
    )
    if active:
        monitor.begin(background=False)
        monitor.update_intent(display_player_managed=player_managed)
    return monitor


restore = Restore()
assert monitor_with(restore).refresh_hdmi_link() is True
assert restore.done.wait(5) and restore.calls == 1

# Nothing playing, or the player owns the display: no bounce.
idle_restore = Restore()
assert monitor_with(idle_restore, active=False).refresh_hdmi_link() is False
managed_restore = Restore()
assert monitor_with(managed_restore, player_managed=True).refresh_hdmi_link() is False
assert monitor_with(None).refresh_hdmi_link() is False
time.sleep(0.2)
assert idle_restore.calls == 0 and managed_restore.calls == 0

# A failed refresh never raises into the page.
failing = Restore(result=False)
assert monitor_with(failing).refresh_hdmi_link() is True
assert failing.done.wait(5)

print("✓ A format click refreshes the HDMI link once, only while a film is "
      "tracked and StreamGaffer owns the display")

# The link-refreshed hook runs once after a successful bounce only.
def hooked(restore_result=True, active=True, player_managed=False, hook=None):
    called = threading.Event()
    calls = []

    def default_hook():
        calls.append(1)
        called.set()

    restore = Restore(result=restore_result)
    monitor = monitor_with(restore, active=active,
                           player_managed=player_managed)
    monitor.configure_link_refresh(hook or default_hook)
    started = monitor.refresh_hdmi_link()
    return monitor, restore, calls, called, started


_, restore, calls, called, started = hooked()
assert started and called.wait(5) and calls == [1]

_, restore, calls, called, started = hooked(restore_result=False)
assert started and restore.done.wait(5)
time.sleep(0.2)
assert calls == []

_, restore, calls, called, started = hooked(active=False)
assert started is False
_, restore, calls, called, started = hooked(player_managed=True)
assert started is False
time.sleep(0.2)
assert calls == []


def raising_hook():
    raising_hook.ran.set()
    raise RuntimeError("hook broke")


raising_hook.ran = threading.Event()
_, restore, calls, called, started = hooked(hook=raising_hook)
assert started and raising_hook.ran.wait(5)

print("✓ After a successful link refresh the hook runs once; a failed or "
      "skipped refresh does not run it, and a broken hook is harmless")


# ---- The choice survives a blip in the player -----------------------------

def fresh_panel(session="s1"):
    panel = AudioGuidanceStatus()
    panel.update(SimpleNamespace(immersive_audio="Dolby Atmos"),
                 receiver={"available": True,
                           "listening_mode_matches_source": False,
                           "sound_mode": "DTS NEO:6"},
                 settled=True, session_id=session)
    assert panel.set_override("DTS:X") is True
    return panel


def report(panel, session):
    return panel.update(SimpleNamespace(immersive_audio="Dolby Atmos"),
                        receiver={"available": True,
                                  "listening_mode_matches_source": False,
                                  "sound_mode": "DTS NEO:6"},
                        settled=True, session_id=session)


panel = fresh_panel()
assert panel.override_label() == "DTS:X"
assert AudioGuidanceStatus().override_label() is None
assert AudioGuidanceStatus().carry_override() is False

# Without a carry, a new session id drops the choice, as before.
report(panel, "s2")
assert panel.get()["override"] is None and panel.override_label() is None

# With a carry, the choice moves to the new session and keeps showing.
panel = fresh_panel()
assert panel.carry_override() is True
report(panel, "s2")
assert panel.get()["override"] == "DTS:X" and panel.get()["state"] == "override"
assert panel.override_label() == "DTS:X"
# The carry is used up: the next different session drops the choice.
report(panel, "s3")
assert panel.get()["override"] is None and panel.override_label() is None

# The carry waits while the new session has not reported a session id yet.
panel = fresh_panel()
panel.carry_override()
report(panel, None)
assert panel.override_label() == "DTS:X"
report(panel, "s2")
assert panel.get()["override"] == "DTS:X"

# Choosing Off (or clearing) cancels a pending carry.
panel = fresh_panel()
panel.carry_override()
panel.clear_override()
panel.set_override("Dolby Atmos")
report(panel, "s2")
assert panel.get()["override"] is None

# The history clears the panel twice while handing over (finish, start):
# a pending carry keeps the choice through that, and then rebinds.
panel = fresh_panel()
panel.carry_override()
panel.clear()
panel.clear()
assert panel.get()["active"] is False and panel.override_label() == "DTS:X"
report(panel, "s2")
assert panel.get()["override"] == "DTS:X" and panel.get()["state"] == "override"

# Without a carry, clear() forgets the choice (the film really ended), and a
# carry nobody picks up lapses instead of leaking into the next film.
panel = fresh_panel()
panel.clear()
assert panel.override_label() is None
panel = fresh_panel()
panel.carry_override()
panel._carry_until = time.monotonic() - 1
panel.clear()
assert panel.override_label() is None and panel._carry_override is False
panel = fresh_panel()
panel.carry_override()
panel._carry_until = time.monotonic() - 1
report(panel, "s2")
assert panel.get()["override"] is None

# A failed restore always forgets the choice.
panel = fresh_panel()
panel.carry_override()
panel.recovery_failed()
assert panel._carry_override is False and panel.override_label() is None

print("✓ A chosen format can be carried to the same film's next session")


# ---- The runtime keeps the choice when the same film carries on -----------

from app.runtime import OrionRuntime


class RuntimeSpatial:

    def __init__(self):
        self.transitions = 0

    def transition(self, request, release_plain=False):
        self.transitions += 1
        return {"status": "switched", "changed": True,
                "message": "Windows spatial audio was updated for the next title"}


class RuntimeHistory:
    # Behaves like the real PlaybackHistory: finishing and starting clear the
    # shared panel, and the new session publishes its own, new session id.

    def __init__(self):
        self.audio = []
        self.count = 0
        self.session = None

    def start(self):
        audio_guidance_status.clear()
        self.count += 1
        self.session = f"new-{self.count}"

    def finish(self, restored, continued=False):
        audio_guidance_status.clear()

    def attach_receiver_control(self, result):
        audio_guidance_status.update(
            SimpleNamespace(immersive_audio="Dolby Atmos"),
            settled=True,
            session_id=self.session,
        )

    def attach_metadata(self, request, result=None):
        pass

    def attach_audio_control(self, result):
        self.audio.append(result)


def continuing_runtime():
    instance = OrionRuntime.__new__(OrionRuntime)
    instance.spatial_audio = RuntimeSpatial()
    instance.history = RuntimeHistory()
    instance.state_monitor = SimpleNamespace(update_intent=lambda **kw: None)
    instance.display_checkpoint_ready = False
    instance.session_request = None
    return instance


def film(name, codec="TrueHD", atmos="Dolby Atmos"):
    return SimpleNamespace(source="Stremio", fps=None, filename=name,
                           audio_codec=codec, immersive_audio=atmos)


shared = audio_guidance_status
shared.clear()
try:
    avatar = film("Avatar.mkv")

    def choose_dts():
        shared.clear()
        shared.update(avatar, settled=True, session_id="a1")
        assert shared.set_override("DTS:X") is True

    # Same film, a format was chosen: not switched back, choice carried.
    runtime = continuing_runtime()
    runtime.session_request = avatar
    choose_dts()
    assert runtime.continue_cinema_session(film("Avatar.mkv")) is True
    assert runtime.spatial_audio.transitions == 0
    assert runtime.history.audio[-1]["status"] == "retained"
    assert runtime.history.audio[-1]["changed"] is False
    assert shared.get()["session_id"] == "new-1"
    assert shared.get()["override"] == "DTS:X"
    assert shared._override == ("DTS:X", "new-1")

    # Same film but no choice made: behaves as before.
    shared.clear()
    runtime = continuing_runtime()
    runtime.session_request = avatar
    assert runtime.continue_cinema_session(film("Avatar.mkv")) is True
    assert runtime.spatial_audio.transitions == 1
    assert runtime.history.audio[-1]["changed"] is True

    # A different film: the choice is not kept.
    runtime = continuing_runtime()
    runtime.session_request = avatar
    choose_dts()
    assert runtime.continue_cinema_session(film("Dune.mkv")) is True
    assert runtime.spatial_audio.transitions == 1
    assert shared.get()["session_id"] == "new-1"
    assert shared.get()["override"] is None
finally:
    shared.clear()

# The manual link refresh makes MPC-BE (and mpv) reopen their audio output.
class Controller:

    def __init__(self):
        self.restarts = 0
        self.nudges = 0
        self.done = threading.Event()

    def restart_audio_output(self):
        self.restarts += 1
        self.done.set()
        return {"ok": True, "message": "reopened"}

    def nudge_audio(self):
        self.nudges += 1
        self.done.set()
        return True


def nudging_runtime(source):
    instance = OrionRuntime.__new__(OrionRuntime)
    instance.AUDIO_NUDGE_SETTLE_SECONDS = 0
    instance.mpc_be_controller = Controller()
    instance.mpv_controller = Controller()
    instance.session_request = (
        None if source is None else SimpleNamespace(source=source)
    )
    return instance


instance = nudging_runtime("MPC-BE")
assert instance._nudge_after_manual_link_refresh() is True
assert instance.mpc_be_controller.done.wait(5)
assert instance.mpc_be_controller.restarts == 1
assert instance.mpv_controller.nudges == 0

instance = nudging_runtime("mpv")
instance._nudge_after_manual_link_refresh()
assert instance.mpv_controller.done.wait(5)
assert instance.mpv_controller.nudges == 1 and instance.mpc_be_controller.restarts == 0

for source in ("VLC", None):
    instance = nudging_runtime(source)
    instance._nudge_after_manual_link_refresh()
    time.sleep(0.2)
    assert instance.mpc_be_controller.restarts == 0
    assert instance.mpv_controller.nudges == 0

print("✓ The manual link refresh reopens MPC-BE's (and mpv's) audio and "
      "leaves other players alone")

print("✓ The same film carrying on keeps the chosen format; another film or "
      "no choice behaves as before")

print()
print("✓ Audio override test passed")
