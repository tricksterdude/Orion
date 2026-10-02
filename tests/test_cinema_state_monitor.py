import json
from types import SimpleNamespace

from app.audio.spatial_control import SpatialAudioController
from app.cinema.state_monitor import CinemaStateMonitor
from app.push_notifications import PushNotificationError
from app.secure_settings import SecureSettingsStore


print("=" * 60)
print("ORION READ-ONLY CINEMA STATE MONITOR TEST")
print("=" * 60)
print()


class FakeDisplay:

    def __init__(self):
        self.mode = SimpleNamespace(
            width=3840,
            height=2160,
            refresh=60,
            bits=32,
        )

    def current_mode(self):
        return self.mode


class FakeAudioOutput:

    def __init__(self):
        self.endpoint = SimpleNamespace(
            name="DENON-AVR HDMI",
            active=True,
            form_factor="HDMI/display audio",
        )

    def default_endpoint(self):
        return self.endpoint


class FakeSpatialTools:

    def __init__(self):
        self.guid = SpatialAudioController.FORMAT_GUIDS[
            "Dolby Atmos"
        ]

    def default_multimedia_endpoint(self):
        return {
            "name": "DENON-AVR HDMI",
            "device_id": "private-device-identifier",
            "spatial_guid": self.guid,
        }


class FakeReceiverManager:

    def __init__(self):
        self.result = {
            "available": True,
            "name": "Living room AVR",
            "host": "192.168.1.50",
            "power": "on",
            "selected_input": "GAME",
            "muted": False,
            "sound_mode": "DOLBY ATMOS",
            "error": "private raw receiver error",
        }

    def observe(self):
        return dict(self.result)


class NoTelevisionManager:

    def observe(self):
        return None


display = FakeDisplay()
audio = FakeAudioOutput()
spatial = SimpleNamespace(tools=FakeSpatialTools())
receiver = FakeReceiverManager()
monitor = CinemaStateMonitor(
    display=display,
    audio_output=audio,
    spatial_audio=spatial,
    receiver_manager=receiver,
    television_manager=NoTelevisionManager(),
)

assert monitor.get()["status"] == "inactive"

monitor.begin(
    receiver={
        "power": "on",
        "selected_input": "GAME",
        "muted": False,
    },
    background=False,
)
monitor.update_intent(
    cinema={
        "switched": True,
        "target": SimpleNamespace(
            width=3840,
            height=2160,
            refresh=24,
            bits=32,
        )
    },
    audio={
        "target_guid": SpatialAudioController.FORMAT_GUIDS[
            "Dolby Atmos"
        ]
    },
)
display.mode.refresh = 24

healthy = monitor.observe_once()

assert healthy["status"] == "healthy"
assert healthy["mismatch_count"] == 0
assert healthy["components"]["display"]["expected"] == (
    "3840×2160 @ 24 Hz"
)
assert healthy["components"]["audio"]["observed"] == (
    "DENON-AVR HDMI · Dolby Atmos"
)
assert healthy["components"]["receiver"]["status"] == "healthy"

print("✓ Matching display, Windows audio and AVR state is reported")

monitor.update_intent(
    cinema={
        "switched": False,
        "target": SimpleNamespace(
            width=3840,
            height=2160,
            refresh=30,
            bits=32,
        ),
    }
)
assert monitor.observe_once()["components"]["display"]["expected"] == (
    "3840×2160 @ 24 Hz"
)

print("✓ Unconfirmed display changes do not replace the safe session target")

display.mode.refresh = 60
audio.endpoint = SimpleNamespace(
    name="Headphones",
    active=True,
    form_factor="Headphones",
)
spatial.tools.guid = SpatialAudioController.FORMAT_GUIDS[
    "DTS:X"
]
receiver.result.update(
    power="standby",
    selected_input="TV",
    muted=True,
)

mismatch = monitor.observe_once()
serialized = json.dumps(mismatch)

assert mismatch["status"] == "mismatch"
assert mismatch["mismatch_count"] == 3
assert all(
    mismatch["components"][name]["status"] == "mismatch"
    for name in ("display", "audio", "receiver")
)
assert mismatch["components"]["television"]["status"] == "not_monitored"
assert "No changes were made" in mismatch["summary"]
assert "192.168.1.50" not in serialized
assert "private-device-identifier" not in serialized
assert "private raw receiver error" not in serialized

print("✓ Mismatches are clear, read-only and privacy-safe")

kodi_managed = CinemaStateMonitor(
    display=display,
    audio_output=audio,
    spatial_audio=spatial,
    receiver_manager=receiver,
    television_manager=NoTelevisionManager(),
)
kodi_managed.begin(receiver={}, background=False)
kodi_managed.update_intent(display_player_managed=True)
display.mode.refresh = 24
kodi_state = kodi_managed.observe_once()

assert kodi_state["components"]["display"]["status"] == "healthy"
assert kodi_state["components"]["display"]["expected"] == "Kodi-managed"
assert kodi_state["components"]["display"]["observed"] == (
    "3840×2160 @ 24 Hz"
)
assert "without correcting it" in (
    kodi_state["components"]["display"]["message"]
)

print("✓ Kodi-owned refresh changes are observed without correction")

clock = [100.0]
emby_display = FakeDisplay()
emby_display.mode.refresh = 120
emby_managed = CinemaStateMonitor(
    display=emby_display,
    audio_output=FakeAudioOutput(),
    spatial_audio=spatial,
    receiver_manager=receiver,
    television_manager=NoTelevisionManager(),
    clock=lambda: clock[0],
    healing_enabled=True,
)
emby_managed.begin(receiver={}, background=False)
emby_managed.update_intent(
    display_player_managed=True,
    display_player="Emby",
    display_fps=23.976,
)
settling = emby_managed.observe_once()
assert settling["components"]["display"]["status"] == "checking"
assert settling["components"]["display"]["expected"] == (
    "Windows refresh 23 Hz"
)
clock[0] = 113.0
missed = emby_managed.observe_once()
assert missed["status"] == "warning"
assert missed["components"]["display"]["status"] == "warning"
assert "Check Display Control for this screen" in missed["summary"]
assert missed["components"]["display"]["healing"]["attempts"] == 0
assert missed["components"]["display"]["healing"]["status"] == (
    "not_configured"
)
emby_display.mode.refresh = 23
matched = emby_managed.observe_once()
assert matched["components"]["display"]["status"] == "healthy"
assert "final HDMI signal is not independently measured" in (
    matched["components"]["display"]["message"]
)
clock[0] = 114.0
emby_display.mode.refresh = 120
brief_restore = emby_managed.observe_once()
assert brief_restore["components"]["display"]["status"] == "checking"
clock[0] = 116.0
emby_managed.end()
assert emby_managed.get()["status"] == "inactive"

emby_managed.begin(receiver={}, background=False)
emby_managed.update_intent(
    display_player_managed=True,
    display_player="Emby",
    display_fps=23.976,
)
first_mismatch = emby_managed.observe_once()
assert first_mismatch["components"]["display"]["status"] == "checking"
clock[0] = 129.0
sustained_mismatch = emby_managed.observe_once()
assert sustained_mismatch["components"]["display"]["status"] == "warning"
emby_managed.end()

emby_managed.begin(receiver={}, background=False)
emby_managed.update_intent(
    display_player_managed=True,
    display_player="Emby",
    display_fps=None,
)
unknown_fps = emby_managed.observe_once()
assert unknown_fps["components"]["display"]["status"] == (
    "not_monitored"
)
assert unknown_fps["status"] != "warning"
emby_managed.end()

print("✓ Emby-owned refresh has a delayed, actionable Windows-mode warning")


class UnavailableDisplay:
    def current_mode(self):
        raise RuntimeError("raw display failure")


class UnavailableAudio:
    def default_endpoint(self):
        raise RuntimeError("raw audio failure")


class UnavailableReceiver:
    def observe(self):
        return {
            "available": False,
            "host": "10.0.0.8",
            "error": "raw network failure",
        }


unavailable = CinemaStateMonitor(
    display=UnavailableDisplay(),
    audio_output=UnavailableAudio(),
    spatial_audio=spatial,
    receiver_manager=UnavailableReceiver(),
    television_manager=NoTelevisionManager(),
)
unavailable.begin(receiver={}, background=False)
unavailable_state = unavailable.observe_once()
unavailable_text = json.dumps(unavailable_state)

assert unavailable_state["status"] == "unavailable"
assert "raw display failure" not in unavailable_text
assert "raw audio failure" not in unavailable_text
assert "raw network failure" not in unavailable_text
assert "10.0.0.8" not in unavailable_text

print("✓ Observation failures cannot escape or disclose raw details")

observe_only = CinemaStateMonitor(
    display=display,
    audio_output=audio,
    spatial_audio=spatial,
    receiver_manager=receiver,
    television_manager=NoTelevisionManager(),
)
observe_only.begin(receiver={}, background=False)
observe_only_state = observe_only.observe_once()

assert observe_only_state["components"]["receiver"]["status"] == "healthy"
assert "observe-only" in observe_only_state["components"]["receiver"]["message"]

monitor.end()
assert monitor.get()["status"] == "inactive"
assert monitor.get()["active"] is False

print("✓ Observe-only receivers get no invented control target")
print("✓ Monitoring ends before session restoration")


class FakePushNotifier:

    def __init__(self):
        self.sent = []

    def broadcast(self, title, body, notification_type=None):
        self.sent.append((title, body, notification_type))
        return True


class FailingPushNotifier:

    def broadcast(self, title, body, notification_type=None):
        raise RuntimeError("push send failed")


class NoDevicesPushNotifier:

    # Stands in for a real PushNotifier with nothing registered -
    # broadcast() raises plainly (the same way it does with zero
    # registered devices), which must never interrupt cinema-state
    # observation, same as any other failing push.

    def __init__(self):
        self.sent = []

    def broadcast(self, title, body, notification_type=None):
        raise PushNotificationError("No push token is registered yet.")


class FakePushSecureSettings:

    def __init__(
        self,
        notify_receiver_disconnect=None,
        notify_cinema_mismatch=None,
    ):
        self.notify_receiver_disconnect = notify_receiver_disconnect
        self.notify_cinema_mismatch = notify_cinema_mismatch

    def get(self, key, default=None):
        if key == SecureSettingsStore.MOBILE_NOTIFY_RECEIVER_DISCONNECT:
            return self.notify_receiver_disconnect
        if key == SecureSettingsStore.MOBILE_NOTIFY_CINEMA_MISMATCH:
            return self.notify_cinema_mismatch
        return default


push_notifier = FakePushNotifier()
push_settings = FakePushSecureSettings()
push_monitor = CinemaStateMonitor(
    display=FakeDisplay(),
    audio_output=FakeAudioOutput(),
    spatial_audio=SimpleNamespace(tools=FakeSpatialTools()),
    receiver_manager=FakeReceiverManager(),
    television_manager=NoTelevisionManager(),
    push_notifier=push_notifier,
    secure_settings=push_settings,
)

push_monitor._notify_if_receiver_disconnected("healthy", "unavailable")
assert len(push_notifier.sent) == 1
assert push_notifier.sent[0][0] == "StreamGaffer"
assert push_notifier.sent[0][1] == (
    "The receiver disconnected during playback."
)
assert push_notifier.sent[0][2] == "receiver_disconnect"

push_monitor._notify_if_receiver_disconnected("mismatch", "unavailable")
assert len(push_notifier.sent) == 2

push_monitor._notify_if_receiver_disconnected("not_monitored", "unavailable")
assert len(push_notifier.sent) == 2

push_monitor._notify_if_receiver_disconnected("unavailable", "unavailable")
assert len(push_notifier.sent) == 2

push_monitor._notify_if_receiver_disconnected("healthy", "healthy")
assert len(push_notifier.sent) == 2

push_monitor._notify_if_receiver_disconnected("healthy", "mismatch")
assert len(push_notifier.sent) == 2

print(
    "✓ A push fires only on a genuine healthy/mismatch -> unavailable "
    "transition"
)

no_devices_notifier = NoDevicesPushNotifier()
no_devices_monitor = CinemaStateMonitor(
    display=FakeDisplay(),
    audio_output=FakeAudioOutput(),
    spatial_audio=SimpleNamespace(tools=FakeSpatialTools()),
    receiver_manager=FakeReceiverManager(),
    television_manager=NoTelevisionManager(),
    push_notifier=no_devices_notifier,
    secure_settings=push_settings,
)
no_devices_monitor._notify_if_receiver_disconnected("healthy", "unavailable")
assert no_devices_notifier.sent == []

print(
    "✓ No registered devices means broadcast() raises, and that "
    "failure doesn't interrupt observation or get recorded as sent"
)

failing_monitor = CinemaStateMonitor(
    display=FakeDisplay(),
    audio_output=FakeAudioOutput(),
    spatial_audio=SimpleNamespace(tools=FakeSpatialTools()),
    receiver_manager=FakeReceiverManager(),
    television_manager=NoTelevisionManager(),
    push_notifier=FailingPushNotifier(),
    secure_settings=push_settings,
)
failing_monitor._notify_if_receiver_disconnected("healthy", "unavailable")

print("✓ A failing push notifier cannot interrupt cinema-state observation")

integration_notifier = FakePushNotifier()
integration_receiver = FakeReceiverManager()
integration_monitor = CinemaStateMonitor(
    display=FakeDisplay(),
    audio_output=FakeAudioOutput(),
    spatial_audio=SimpleNamespace(tools=FakeSpatialTools()),
    receiver_manager=integration_receiver,
    television_manager=NoTelevisionManager(),
    push_notifier=integration_notifier,
    secure_settings=FakePushSecureSettings(),
)
integration_monitor.begin(
    receiver={"power": "on", "selected_input": "GAME", "muted": False},
    background=False,
)

first_observation = integration_monitor.observe_once()
assert first_observation["components"]["receiver"]["status"] == "healthy"
assert integration_notifier.sent == []

integration_receiver.result["available"] = False
dropped = integration_monitor.observe_once()
assert dropped["components"]["receiver"]["status"] == "unavailable"
assert len(integration_notifier.sent) == 1

still_dropped = integration_monitor.observe_once()
assert still_dropped["components"]["receiver"]["status"] == "unavailable"
assert len(integration_notifier.sent) == 1

integration_receiver.result["available"] = True
recovered = integration_monitor.observe_once()
assert recovered["components"]["receiver"]["status"] == "healthy"
assert len(integration_notifier.sent) == 1

integration_receiver.result["available"] = False
dropped_again = integration_monitor.observe_once()
assert dropped_again["components"]["receiver"]["status"] == "unavailable"
assert len(integration_notifier.sent) == 2

print(
    "✓ A real mid-session receiver drop triggers exactly one push per "
    "drop, through the actual observe_once pipeline"
)

opted_out_notifier = FakePushNotifier()
opted_out_monitor = CinemaStateMonitor(
    display=FakeDisplay(),
    audio_output=FakeAudioOutput(),
    spatial_audio=SimpleNamespace(tools=FakeSpatialTools()),
    receiver_manager=FakeReceiverManager(),
    television_manager=NoTelevisionManager(),
    push_notifier=opted_out_notifier,
    secure_settings=FakePushSecureSettings(
        notify_receiver_disconnect="off",
    ),
)
opted_out_monitor._notify_if_receiver_disconnected(
    "healthy", "unavailable"
)

assert opted_out_notifier.sent == []

print(
    "✓ Turning the receiver-disconnect preference off suppresses the "
    "push even with a real token registered"
)

mismatch_push_monitor = CinemaStateMonitor(
    display=FakeDisplay(),
    audio_output=FakeAudioOutput(),
    spatial_audio=SimpleNamespace(tools=FakeSpatialTools()),
    receiver_manager=FakeReceiverManager(),
    television_manager=NoTelevisionManager(),
    push_notifier=push_notifier,
    secure_settings=push_settings,
)

previous_all_healthy = {
    "display": {"status": "healthy"},
    "audio": {"status": "healthy"},
    "receiver": {"status": "healthy"},
}
new_one_mismatched = {
    "display": {"status": "mismatch"},
    "audio": {"status": "healthy"},
    "receiver": {"status": "healthy"},
}

# Found live 2026-10-02: a single poll's mismatch can be a transient
# snapshot of StreamGaffer's own deliberate action (the HDMI reconnect
# flip after a track change) rather than a genuine problem, so a push
# now requires the SAME component to still be mismatched on the very
# next poll too before it's trusted - the first poll only starts the
# streak, it never notifies by itself.
sent_before = len(push_notifier.sent)
mismatch_push_monitor._notify_if_cinema_mismatch(new_one_mismatched)
assert len(push_notifier.sent) == sent_before

mismatch_push_monitor._notify_if_cinema_mismatch(new_one_mismatched)
assert len(push_notifier.sent) == sent_before + 1
assert push_notifier.sent[-1][1] == (
    "The display didn't switch as expected during playback."
)
assert push_notifier.sent[-1][2] == "cinema_mismatch"

print(
    "✓ A cinema-state push only fires once the same component has "
    "been mismatched on two consecutive polls, not from a single "
    "poll that could just be catching StreamGaffer's own deliberate "
    "action mid-flight"
)

mismatch_push_monitor._notify_if_cinema_mismatch(new_one_mismatched)
assert len(push_notifier.sent) == sent_before + 1

mismatch_push_monitor._notify_if_cinema_mismatch(previous_all_healthy)
assert len(push_notifier.sent) == sent_before + 1

mismatch_push_monitor._notify_if_cinema_mismatch(new_one_mismatched)
assert len(push_notifier.sent) == sent_before + 1

mismatch_push_monitor._notify_if_cinema_mismatch(new_one_mismatched)
assert len(push_notifier.sent) == sent_before + 2

print(
    "✓ A confirmed mismatch doesn't push again while it persists, a "
    "recovery resets the streak, and a fresh recurrence after that "
    "needs its own two-poll confirmation again"
)

no_devices_mismatch_notifier = NoDevicesPushNotifier()
no_token_mismatch_monitor = CinemaStateMonitor(
    display=FakeDisplay(),
    audio_output=FakeAudioOutput(),
    spatial_audio=SimpleNamespace(tools=FakeSpatialTools()),
    receiver_manager=FakeReceiverManager(),
    television_manager=NoTelevisionManager(),
    push_notifier=no_devices_mismatch_notifier,
    secure_settings=push_settings,
)
no_token_mismatch_monitor._notify_if_cinema_mismatch(new_one_mismatched)
no_token_mismatch_monitor._notify_if_cinema_mismatch(new_one_mismatched)
assert no_devices_mismatch_notifier.sent == []

print(
    "✓ No registered devices means no cinema-mismatch notification is "
    "recorded as sent either"
)

opted_out_mismatch_monitor = CinemaStateMonitor(
    display=FakeDisplay(),
    audio_output=FakeAudioOutput(),
    spatial_audio=SimpleNamespace(tools=FakeSpatialTools()),
    receiver_manager=FakeReceiverManager(),
    television_manager=NoTelevisionManager(),
    push_notifier=push_notifier,
    secure_settings=FakePushSecureSettings(
        notify_cinema_mismatch="off",
    ),
)
opted_out_mismatch_monitor._notify_if_cinema_mismatch(new_one_mismatched)
opted_out_mismatch_monitor._notify_if_cinema_mismatch(new_one_mismatched)
assert len(push_notifier.sent) == sent_before + 2

print(
    "✓ Turning the cinema-mismatch preference off suppresses the push "
    "too, separately from the receiver-disconnect one"
)

integration_mismatch_notifier = FakePushNotifier()
integration_mismatch_receiver = FakeReceiverManager()
integration_mismatch_monitor = CinemaStateMonitor(
    display=FakeDisplay(),
    audio_output=FakeAudioOutput(),
    spatial_audio=SimpleNamespace(tools=FakeSpatialTools()),
    receiver_manager=integration_mismatch_receiver,
    television_manager=NoTelevisionManager(),
    push_notifier=integration_mismatch_notifier,
    secure_settings=FakePushSecureSettings(
        notify_cinema_mismatch="on",
    ),
)
integration_mismatch_monitor.begin(
    receiver={"power": "on", "selected_input": "GAME", "muted": False},
    background=False,
)

assert integration_mismatch_monitor.observe_once()[
    "components"
]["receiver"]["status"] == "healthy"
assert integration_mismatch_notifier.sent == []

integration_mismatch_receiver.result.update(
    power="standby", selected_input="TV", muted=True
)
first_real_mismatch = integration_mismatch_monitor.observe_once()
assert (
    first_real_mismatch["components"]["receiver"]["status"] == "mismatch"
)
# The first mismatched poll only starts the confirmation streak - a
# push here would risk firing on a transient blip, same reasoning as
# the cinema-mismatch tests above.
assert integration_mismatch_notifier.sent == []

confirmed_real_mismatch = integration_mismatch_monitor.observe_once()
assert (
    confirmed_real_mismatch["components"]["receiver"]["status"]
    == "mismatch"
)
assert len(integration_mismatch_notifier.sent) == 1

still_mismatched = integration_mismatch_monitor.observe_once()
assert still_mismatched["components"]["receiver"]["status"] == "mismatch"
assert len(integration_mismatch_notifier.sent) == 1

print(
    "✓ A real mid-session mismatch triggers exactly one push, through "
    "the actual observe_once pipeline, only once confirmed on a "
    "second consecutive poll, and never one push per poll while "
    "uncorrected"
)

# --- "restored" audio status clears the stale spatial target --------
# Found live 2026-10-01 from a real Emby session: a DTS target was set
# mid-film, the title then changed to a plain TrueHD track
# (spatial_control.transition()'s "restored" status, which carries no
# target_guid since there's no longer a spatial target at all), and the
# monitor kept expecting the old DTS format for the rest of the
# session - a real false "audio didn't switch as expected" phone alert.

restored_display = FakeDisplay()
restored_audio = FakeAudioOutput()
restored_spatial_tools = FakeSpatialTools()
restored_spatial_tools.guid = SpatialAudioController.FORMAT_GUIDS[
    "DTS:X"
]
restored_spatial = SimpleNamespace(tools=restored_spatial_tools)
restored_receiver = FakeReceiverManager()
restored_monitor = CinemaStateMonitor(
    display=restored_display,
    audio_output=restored_audio,
    spatial_audio=restored_spatial,
    receiver_manager=restored_receiver,
    television_manager=NoTelevisionManager(),
)
restored_monitor.begin(
    receiver={"power": "on", "selected_input": "GAME", "muted": False},
    background=False,
)

# The DTS track: a real spatial target is set and matches what the
# fake Windows endpoint already reports.
restored_monitor.update_intent(
    audio={
        "status": "switched",
        "changed": True,
        "target_guid": SpatialAudioController.FORMAT_GUIDS["DTS:X"],
    }
)

dts_state = restored_monitor.observe_once()
assert dts_state["components"]["audio"]["status"] == "healthy"
assert dts_state["components"]["audio"]["observed"] == (
    "DENON-AVR HDMI · DTS:X"
)

# The title changes to a plain track - Windows is put back to its
# non-spatial default, the same thing spatial_control.restore() does,
# and transition() reports "restored" with no target_guid at all.
restored_spatial_tools.guid = None
restored_monitor.update_intent(
    audio={
        "status": "restored",
        "changed": True,
        "message": (
            "The saved Windows sound format was restored for a plain "
            "audio track in the same film."
        ),
    }
)

plain_state = restored_monitor.observe_once()
assert plain_state["components"]["audio"]["status"] == "healthy"
assert plain_state["components"]["audio"]["observed"] == "DENON-AVR HDMI"
assert plain_state["status"] != "mismatch"

print(
    "✓ A successful 'restored' audio status clears the previous "
    "spatial target instead of leaving it stale - a plain track no "
    "longer reports a false mismatch against an old DTS/Atmos target"
)

# A failed restore attempt (restore() itself returned False) means
# Windows audio didn't actually change - the old spatial target is
# still the honest expectation, so it must NOT be cleared.
failed_restore_monitor = CinemaStateMonitor(
    display=FakeDisplay(),
    audio_output=FakeAudioOutput(),
    spatial_audio=SimpleNamespace(tools=FakeSpatialTools()),
    receiver_manager=FakeReceiverManager(),
    television_manager=NoTelevisionManager(),
)
failed_restore_monitor.begin(
    receiver={"power": "on", "selected_input": "GAME", "muted": False},
    background=False,
)
failed_restore_monitor.update_intent(
    audio={
        "status": "switched",
        "changed": True,
        "target_guid": SpatialAudioController.FORMAT_GUIDS[
            "Dolby Atmos"
        ],
    }
)
failed_restore_monitor.update_intent(
    audio={
        "status": "failed",
        "changed": False,
        "message": (
            "The saved Windows sound format could not be restored "
            "for this plain audio track."
        ),
    }
)

assert (
    failed_restore_monitor._intent["spatial_guid"]
    == SpatialAudioController.FORMAT_GUIDS["Dolby Atmos"]
)

print(
    "✓ A failed restore leaves the previous spatial target in place, "
    "since Windows audio genuinely did not change"
)

print()
print("✓ Read-only cinema state monitor test passed")
