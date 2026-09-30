from app.api import routes
from app.api.server import OrionAPIServer
from app.receivers.base import ReceiverControlError
from app.receivers.models import ReceiverCapabilities, ReceiverStatus


print("=" * 60)
print("DESKTOP REMOTE CONTROL ROUTE TEST")
print("=" * 60)
print()


CAPABILITIES = ReceiverCapabilities(
    power=True,
    selected_input=True,
    volume=True,
    mute=True,
    sound_mode=True,
    signal_format=False,
    control=True,
)


class FakeAdapter:

    def __init__(self):

        self.volume_state = -30.0
        self.muted_state = False
        self.calls = []
        self.raise_on_next = None

    def set_volume(self, level_db):

        self.calls.append(("set_volume", level_db))

        if self.raise_on_next:
            raise self.raise_on_next

        self.volume_state = level_db

    def set_muted(self, muted):

        self.calls.append(("set_muted", muted))

        if self.raise_on_next:
            raise self.raise_on_next

        self.muted_state = muted

    def status(self):

        return ReceiverStatus(
            adapter="denon_marantz",
            name="Fake receiver",
            host="192.0.2.1",
            available=True,
            capabilities=CAPABILITIES,
            power="on",
            selected_input="AUX1",
            muted=self.muted_state,
            volume_db=self.volume_state,
            volume_max_db=0.0,
            sound_mode="DOLBY ATMOS",
        )


class FakeReceiverManager:

    def __init__(self, adapter=None):

        self.adapter = adapter

    def configured(self):

        return self.adapter


class TrackPlayer:

    def __init__(self, track_list=None, audio_ok=True, subtitle_ok=True):

        self.track_list = track_list
        self.audio_ok = audio_ok
        self.subtitle_ok = subtitle_ok
        self.audio_calls = []
        self.subtitle_calls = []

    def set_audio_track(self, index):

        self.audio_calls.append(index)
        return self.audio_ok

    def set_subtitle_track(self, index):

        self.subtitle_calls.append(index)
        return self.subtitle_ok

    def tracks(self):

        return self.track_list


original_receiver_manager = routes.receiver_manager
original_mpv = routes.mpv_controller
original_history_store_current = routes.history_store.current
original_token = routes.remote_control_token

TOKEN = "a-real-remote-control-token-value"
routes.remote_control_token = TOKEN

try:

    client = OrionAPIServer().app.test_client()

    # --- GET /remote: open access, no token needed, like every other
    # desktop dashboard page ---

    routes.receiver_manager = FakeReceiverManager(adapter=None)
    routes.history_store.current = None

    response = client.get("/remote")

    assert response.status_code == 200
    assert b"Remote Control" in response.data

    print("✓ The remote-control page loads with no auth, same as home/operations")

    # --- GET /remote/status: combined confirmed/receiver/players payload ---

    response = client.get("/remote/status")

    assert response.status_code == 200
    body = response.get_json()
    assert body["confirmed"] == {"active": False}
    assert body["receiver"] == {"configured": False}
    assert isinstance(body["players"], list)

    print(
        "✓ /remote/status combines confirmed-status, receiver status "
        "and the player catalog in one response, reusing the exact "
        "same underlying calls as the mobile routes"
    )

    # --- Receiver actions require the action token, not the mobile
    # bearer token ---

    response = client.post(
        "/remote/receiver/volume",
        json={"value": -20.0},
    )
    assert response.status_code == 403

    print("✓ A receiver action without the page's own token is refused")

    fake_adapter = FakeAdapter()
    routes.receiver_manager = FakeReceiverManager(adapter=fake_adapter)

    response = client.post(
        "/remote/receiver/volume",
        json={"value": -20.0, "token": TOKEN},
    )

    assert response.status_code == 200
    assert fake_adapter.calls == [("set_volume", -20.0)]
    assert response.get_json()["volume_db"] == -20.0

    print(
        "✓ A correctly-tokened volume request calls the same "
        "receiver_manager.configured()/adapter.set_volume() the "
        "mobile route uses, and returns fresh status"
    )

    response = client.post(
        "/remote/receiver/mute",
        json={"value": True, "token": TOKEN},
    )

    assert response.status_code == 200
    assert fake_adapter.calls[-1] == ("set_muted", True)
    assert response.get_json()["muted"] is True

    print("✓ A correctly-tokened mute request works the same way")

    fake_adapter.raise_on_next = ReceiverControlError(
        "The receiver did not accept StreamGaffer's control request."
    )

    response = client.post(
        "/remote/receiver/volume",
        json={"value": -5.0, "token": TOKEN},
    )

    assert response.status_code == 400
    assert "did not accept" in response.get_json()["error"]

    print(
        "✓ A receiver control failure surfaces as a plain 400 error, "
        "not a crash"
    )

    fake_adapter.raise_on_next = None
    routes.receiver_manager = FakeReceiverManager(adapter=None)

    response = client.post(
        "/remote/receiver/volume",
        json={"value": -5.0, "token": TOKEN},
    )

    assert response.status_code == 400
    assert "No receiver is configured" in response.get_json()["error"]

    print(
        "✓ No configured receiver is refused with a clear error, same "
        "wording as the mobile route"
    )

    # --- Track listing: open access (read-only, matches players/status) ---

    routes.mpv_controller = TrackPlayer(track_list=None)

    response = client.get("/remote/players/mpv/tracks")

    assert response.status_code == 409
    assert "No active session" in response.get_json()["error"]

    print(
        "✓ Listing tracks with no active session is refused with a "
        "409, no token required to read it"
    )

    routes.mpv_controller = TrackPlayer(
        track_list={
            "audio_tracks": [
                {"index": 0, "label": "English (DTS)", "selected": True},
            ],
            "subtitle_tracks": [],
        }
    )

    response = client.get("/remote/players/mpv/tracks")

    assert response.status_code == 200
    assert response.get_json()["audio_tracks"][0]["selected"] is True

    print(
        "✓ Listing tracks for a real session returns the same shape "
        "the mobile route returns, via the same _player_tracks_payload()"
    )

    response = client.get("/remote/players/plex/tracks")

    assert response.status_code == 404

    print(
        "✓ A player with no track-switch controller is refused with a "
        "404, same as the mobile route"
    )

    # --- Track switching: requires the action token ---

    switch_player = TrackPlayer(track_list=None)
    routes.mpv_controller = switch_player

    response = client.post(
        "/remote/players/mpv/audio-track",
        json={"index": 2},
    )
    assert response.status_code == 403
    assert switch_player.audio_calls == []

    print("✓ Switching a track without the page's own token is refused")

    response = client.post(
        "/remote/players/mpv/audio-track",
        json={"index": 2, "token": TOKEN},
    )

    assert response.status_code == 200
    assert switch_player.audio_calls == [2]
    assert response.get_json() == {"ok": True}

    print(
        "✓ A correctly-tokened audio-track switch calls the same "
        "controller.set_audio_track() the mobile route uses"
    )

    response = client.post(
        "/remote/players/mpv/subtitle-track",
        json={"index": 1, "token": TOKEN},
    )

    assert response.status_code == 200
    assert switch_player.subtitle_calls == [1]

    print("✓ A correctly-tokened subtitle-track switch works the same way")

finally:

    routes.receiver_manager = original_receiver_manager
    routes.mpv_controller = original_mpv
    routes.history_store.current = original_history_store_current
    routes.remote_control_token = original_token

print()
print("✓ Desktop remote control route test passed")
