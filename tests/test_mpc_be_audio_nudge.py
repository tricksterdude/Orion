import time
from types import SimpleNamespace

from app.mpc_be_controller import MpcBeController
from app.runtime import OrionRuntime


print("=" * 60)
print("MPC-BE AUDIO NUDGE TEST")
print("=" * 60)
print()


class FakeConfiguration:

    def read(self, kind):
        return {"playback": {"mpc_be_port": 24685}}


class FakeResponse:

    def __init__(self, text="", status_code=200):
        self.text = text
        self.status_code = status_code


class MovingSession:
    """A stand-in MPC-BE web interface that moves its position when it is
    sent the jump commands, like the real thing."""

    def __init__(
        self,
        responds_to_jump=True,
        reply_times_out=False,
        lose_first_back=False,
    ):
        self.position = 60_000
        self.responds_to_jump = responds_to_jump
        self.reply_times_out = reply_times_out
        self.lose_first_back = lose_first_back
        self.commands = []

    def get(self, url, timeout=None):
        if "command.html" in url:
            command = int(url.rsplit("=", 1)[1])
            self.commands.append(command)

            if self.responds_to_jump:
                if command == 900:
                    self.position += 5_000
                elif command == 899:
                    if self.lose_first_back:
                        # The first backward jump never arrives.
                        self.lose_first_back = False
                    else:
                        self.position -= 5_000

            if self.reply_times_out:
                raise TimeoutError("slow reply")

            return FakeResponse()

        return FakeResponse(
            '<p id="file">Film.mkv</p><p id="filepath">C:\\Media\\Film.mkv</p>'
            '<p id="state">2</p><p id="hdr">HDR</p><p id="version">1.9.1</p>'
            f'<p id="position">{self.position}</p>'
        )


def controller_for(session):
    return MpcBeController(
        configuration=FakeConfiguration(),
        session=session,
    )


# Jumps forward, sees it move, then jumps back: net position unchanged.
session = MovingSession()
outcome = controller_for(session).restart_audio_output(sleep=lambda s: None)
assert outcome["ok"] is True
assert session.commands == [900, 899]
assert session.position == 60_000
print("✓ The nudge jumps forward a little and straight back, ending where it began")

# A slow reply (MPC-BE straight after the HDMI link comes back) must not
# count as failure when the jump really happened - this is what the first
# live try tripped over.
session = MovingSession(reply_times_out=True)
outcome = controller_for(session).restart_audio_output(sleep=lambda s: None)
assert outcome["ok"] is True, outcome
assert session.commands == [900, 899]
assert session.position == 60_000
assert "TimeoutError" in outcome["message"]
print("✓ A slow reply to the jump does not count as failure; the position decides")

# A backward jump that never lands is sent once more, so the film is not left
# a few seconds ahead; one that did land is not doubled.
session = MovingSession(lose_first_back=True)
outcome = controller_for(session).restart_audio_output(sleep=lambda s: None)
assert outcome["ok"] is True and outcome["resent_back"] is True
assert session.commands == [900, 899, 899]
assert session.position == 60_000
print("✓ A backward jump that did not land is sent once more")

session = MovingSession()
outcome = controller_for(session).restart_audio_output(sleep=lambda s: None)
assert outcome["resent_back"] is False
assert session.commands == [900, 899]
print("✓ A backward jump that did land is not doubled")

# The film keeps playing while the nudge works. With a small jump (a second)
# the film's own playing time during the wait is bigger than the jump, which
# made the first version think the backward jump had not landed and send it
# again (test PC, 6 October 2026: "back HTTP 200, then again HTTP 200").
class Timeline:
    def __init__(self):
        self.now = 100.0

    def sleep(self, seconds):
        self.now += seconds

    def clock(self):
        return self.now


class LivePlayback:
    def __init__(self, timeline, jump=1000, lose_first_back=False):
        self.timeline = timeline
        self.jump = jump
        self.offset = 0
        self.lose_first_back = lose_first_back
        self.commands = []

    def position(self):
        return int(60_000 + (self.timeline.now - 100.0) * 1000 + self.offset)

    def get(self, url, timeout=None):
        if "command.html" in url:
            command = int(url.rsplit("=", 1)[1])
            self.commands.append(command)
            self.timeline.sleep(0.05)

            if command == 900:
                self.offset += self.jump
            elif command == 899:
                if self.lose_first_back:
                    self.lose_first_back = False
                else:
                    self.offset -= self.jump

            return FakeResponse()

        return FakeResponse(
            '<p id="file">Film.mkv</p><p id="filepath">C:\\Media\\Film.mkv</p>'
            '<p id="state">2</p><p id="hdr">HDR</p><p id="version">1.9.1</p>'
            f'<p id="position">{self.position()}</p>'
        )


for jump in (1000, 5000, 20000):
    timeline = Timeline()
    live = LivePlayback(timeline, jump=jump)
    outcome = controller_for(live).restart_audio_output(
        sleep=timeline.sleep, clock=timeline.clock
    )
    assert outcome["ok"] is True
    assert live.commands == [900, 899], (jump, live.commands)
    assert outcome["resent_back"] is False
    # Back where it would have been: no skip beyond the jump itself.
    assert live.offset == 0

lost_timeline = Timeline()
lost = LivePlayback(lost_timeline, jump=1000, lose_first_back=True)
outcome = controller_for(lost).restart_audio_output(
    sleep=lost_timeline.sleep, clock=lost_timeline.clock
)
assert lost.commands == [900, 899, 899], lost.commands
assert lost.offset == 0 and outcome["resent_back"] is True
print("✓ With the film playing in real time, a small jump is not sent back "
      "twice, and a backward jump that really did not land still is")

# If the jump does nothing, the command id is wrong: nothing more is sent.
session = MovingSession(responds_to_jump=False)
outcome = controller_for(session).restart_audio_output(sleep=lambda s: None)
assert outcome["ok"] is False
assert session.commands == [900]
print("✓ If MPC-BE does not move, the nudge stops instead of sending the "
      "backward command blind")

# MPC-BE not reachable.
class DeadSession:
    def get(self, url, timeout=None):
        raise OSError("refused")

outcome = controller_for(DeadSession()).restart_audio_output(
    sleep=lambda s: None
)
assert outcome["ok"] is False
print("✓ An unreachable MPC-BE is reported, not raised")


# The runtime only nudges after a real screen switch, for MPC-BE only.
class FakeMpcBe:
    def __init__(self):
        self.calls = 0

    def restart_audio_output(self):
        self.calls += 1
        return {"ok": True, "message": "done"}


def runtime():
    instance = OrionRuntime.__new__(OrionRuntime)
    instance.mpc_be_controller = FakeMpcBe()
    instance.AUDIO_NUDGE_SETTLE_SECONDS = 0
    return instance


mode_a = SimpleNamespace(width=3840, height=2160, refresh=120)
mode_b = SimpleNamespace(width=3840, height=2160, refresh=23)


def wait_for(check):
    deadline = time.monotonic() + 2

    while time.monotonic() < deadline:
        if check():
            return True
        time.sleep(0.01)

    return False


switched = runtime()
assert switched._nudge_mpc_be_audio(
    SimpleNamespace(source="MPC-BE"),
    {"switched": True, "current": mode_a, "target": mode_b},
) is True
assert wait_for(lambda: switched.mpc_be_controller.calls == 1)
print("✓ MPC-BE is nudged after the screen really switched")

refreshed = runtime()
assert refreshed._nudge_mpc_be_audio(
    SimpleNamespace(source="MPC-BE"),
    {"switched": False, "current": mode_b, "target": mode_b},
    after_link_refresh=True,
) is True
assert wait_for(lambda: refreshed.mpc_be_controller.calls == 1)
print("✓ MPC-BE is also nudged after the HDMI audio link was refreshed "
      "for a phone track change (no screen switch)")

other = runtime()
assert other._nudge_mpc_be_audio(
    SimpleNamespace(source="MPC-HC"),
    {"switched": False, "current": mode_b, "target": mode_b},
    after_link_refresh=True,
) is False
time.sleep(0.05)
assert other.mpc_be_controller.calls == 0
print("✓ Other players are not nudged after a link refresh")

for label, request, result in (
    ("already on the target mode", SimpleNamespace(source="MPC-BE"),
     {"switched": True, "current": mode_b, "target": mode_b}),
    ("the switch failed", SimpleNamespace(source="MPC-BE"),
     {"switched": False, "current": mode_a, "target": mode_b}),
    ("another player", SimpleNamespace(source="Nuvio via AIOStreams"),
     {"switched": True, "current": mode_a, "target": mode_b}),
):
    idle = runtime()
    assert idle._nudge_mpc_be_audio(request, result) is False, label
    time.sleep(0.05)
    assert idle.mpc_be_controller.calls == 0, label

print("✓ No nudge when the screen did not change, the switch failed, or "
      "it is another player")

print()
print("✓ MPC-BE audio nudge test passed")
