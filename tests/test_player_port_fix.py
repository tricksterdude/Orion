"""The one-click repair for a player whose web-interface port no
longer works with StreamGaffer (app/player_port_fix.py). Everything
here is a fake - no real registry, player or profile is touched."""

from app.player_port_fix import (
    PlayerPortFix,
    RegistryPortSetting,
    default_player_port_fixes,
)


class FakeConfiguration:

    def __init__(self, playback, fail_write=False):
        self.media = {"playback": dict(playback), "other": "kept"}
        self.fail_write = fail_write
        self.writes = 0

    def read(self, kind):
        assert kind == "media"
        return {**self.media, "playback": dict(self.media["playback"])}

    def write(self, kind, document):
        assert kind == "media"

        if self.fail_write:
            raise RuntimeError("disk full")

        self.writes += 1
        self.media = document


class FakeSetting:

    def __init__(self, port, fail_write=False):
        self.port = port
        self.fail_write = fail_write
        self.written = []

    def read(self):
        return self.port

    def write(self, port):
        if self.fail_write:
            raise OSError("access denied")

        self.written.append(port)
        self.port = port


class FakeController:

    DEFAULT_PORT = 13579

    def __init__(
        self,
        configuration,
        reachable=False,
        problem=None,
        running=False,
        closes=True,
    ):
        self.configuration = configuration
        self.reachable = reachable
        self.problem = problem
        self.running = running
        self.closes = closes
        self.close_calls = 0

    @staticmethod
    def validate_port(value):
        return int(value) if value else FakeController.DEFAULT_PORT

    def is_reachable(self):
        return self.reachable

    def port_problem(self):
        return self.problem

    def close(self):
        self.close_calls += 1

        if self.closes:
            self.running = False

        return {"ok": self.closes, "message": ""}


class FakeClock:

    def __init__(self):
        self.now = 0.0

    def __call__(self):
        return self.now

    def sleep(self, seconds):
        self.now += seconds


def build(
    playback,
    stored,
    *,
    reachable=False,
    problem=None,
    running=False,
    closes=True,
    fail_setting=False,
    fail_profile=False,
):

    configuration = FakeConfiguration(playback, fail_write=fail_profile)
    controller = FakeController(
        configuration,
        reachable=reachable,
        problem=problem,
        running=running,
        closes=closes,
    )
    setting = FakeSetting(stored, fail_write=fail_setting)
    clock = FakeClock()
    fix = PlayerPortFix(
        "mpc-hc",
        "MPC-HC",
        controller,
        "mpc_hc_port",
        setting,
        other_profile_keys=("mpc_be_port",),
        is_running=lambda: controller.running,
        sleep=clock.sleep,
        clock=clock,
    )

    return fix, controller, setting, configuration


RESERVED = {
    "port": 13579,
    "suggested_port": 24680,
    "message": "Windows has taken over the connection MPC-HC uses.",
}

# ---- Nothing wrong -------------------------------------------------------

fix, controller, setting, configuration = build(
    {"mpc_hc_port": 13579}, 13579, reachable=True, problem=RESERVED
)

assert fix.plan() is None
assert fix.fix()["ok"] is True
assert setting.written == []
assert configuration.writes == 0

fix, *_ = build({"mpc_hc_port": 13579}, 13579)

assert fix.plan() is None

print(
    "✓ A working player, or one that is simply closed with matching "
    "numbers, needs no fix and nothing is changed"
)

# ---- Windows reserved the port -------------------------------------------

fix, controller, setting, configuration = build(
    {"mpc_hc_port": 13579, "mpc_be_port": 13580},
    13579,
    problem=RESERVED,
)
plan = fix.plan()

assert plan["kind"] == "reserved"
assert plan["target_port"] == 24680
assert plan["can_fix"] is True

result = fix.fix()

assert result["ok"] is True
assert setting.written == [24680]
assert configuration.media["playback"]["mpc_hc_port"] == 24680
assert configuration.media["playback"]["mpc_be_port"] == 13580
assert configuration.media["other"] == "kept"
assert controller.close_calls == 0
assert "Open MPC-HC and play as normal" in result["message"]
assert "port" not in result["message"].casefold()

print(
    "✓ A reserved port is fixed in one go: the player and "
    "StreamGaffer are both moved to the free number, nothing else in "
    "the profile is touched, and the result never says 'port'"
)

fix, controller, setting, configuration = build(
    {"mpc_hc_port": 13579}, 13579, problem=RESERVED, running=True
)
result = fix.fix()

assert result["ok"] is True
assert controller.close_calls == 1
assert setting.written == [24680]
assert "your place was saved" in result["message"]

print(
    "✓ An open player is closed gently first (it would otherwise "
    "write its old number back on exit) and the user is told"
)

fix, controller, setting, configuration = build(
    {"mpc_hc_port": 13579},
    13579,
    problem=RESERVED,
    running=True,
    closes=False,
)
result = fix.fix()

assert result["ok"] is False
assert "Close MPC-HC yourself" in result["message"]
assert setting.written == []
assert configuration.writes == 0

print(
    "✓ A player that will not close is left alone - nothing is "
    "changed and the user is asked to close it"
)

fix, *_ = build(
    {"mpc_hc_port": 13579},
    13579,
    problem={**RESERVED, "suggested_port": None},
)

assert fix.plan()["can_fix"] is False
assert fix.fix()["ok"] is False

fix, controller, setting, configuration = build(
    {"mpc_hc_port": 13579}, None, problem=RESERVED
)

assert fix.plan()["can_fix"] is False
assert fix.fix()["ok"] is False
assert configuration.writes == 0

print(
    "✓ No free number, or a player whose settings StreamGaffer "
    "cannot find (a portable copy), is reported but not auto-fixed"
)

# ---- Player and StreamGaffer disagree ------------------------------------

fix, controller, setting, configuration = build(
    {"mpc_hc_port": 24680, "mpc_be_port": 24681}, 13579
)
plan = fix.plan()

assert plan["kind"] == "mismatch"
assert plan["target_port"] == 24680
assert plan["can_fix"] is True
assert "13579" in plan["message"] and "24680" in plan["message"]

result = fix.fix()

assert result["ok"] is True
assert setting.written == [24680]
assert configuration.writes == 0

print(
    "✓ A player left on a different number from StreamGaffer "
    "(Richard's PC, 2026-10-03) is moved to StreamGaffer's number; "
    "the profile is already right and is not rewritten"
)

fix, *_ = build({"mpc_hc_port": 24680, "mpc_be_port": 24680}, 13579)

assert fix.plan()["can_fix"] is False

print(
    "✓ Never moves a player onto the number another player is "
    "already saved with"
)

# ---- Failures ------------------------------------------------------------

fix, controller, setting, configuration = build(
    {"mpc_hc_port": 13579}, 13579, problem=RESERVED, fail_setting=True
)
result = fix.fix()

assert result["ok"] is False
assert "Nothing was changed" in result["message"]
assert configuration.writes == 0

fix, controller, setting, configuration = build(
    {"mpc_hc_port": 13579}, 13579, problem=RESERVED, fail_profile=True
)
result = fix.fix()

assert result["ok"] is False
assert "24680" in result["message"]
assert "Setup" in result["message"]

print(
    "✓ A refused settings change leaves StreamGaffer untouched; a "
    "failed profile save says exactly which number to enter in Setup"
)

# ---- The real wiring ------------------------------------------------------


class Bare:
    configuration = FakeConfiguration({})


hc, be = default_player_port_fixes(Bare(), Bare())

assert (hc.player_id, hc.profile_key) == ("mpc-hc", "mpc_hc_port")
assert (be.player_id, be.profile_key) == ("mpc-be", "mpc_be_port")
assert hc.setting.key_path == r"Software\MPC-HC\MPC-HC\Settings"
assert hc.setting.port_value == "WebServerPort"
assert be.setting.key_path == r"Software\MPC-BE\WebServer"
assert be.setting.port_value == "Port"
assert hc.other_profile_keys == ("mpc_be_port",)
assert be.other_profile_keys == ("mpc_hc_port",)

missing = RegistryPortSetting(
    r"Software\StreamGaffer-test-key-that-does-not-exist",
    "Port",
    "Enable",
)

assert missing.read() is None

try:
    missing.write(24680)
except OSError:
    pass
else:
    raise AssertionError("write() must never create a missing key")

print(
    "✓ MPC-HC and MPC-BE point at their own real settings, and a "
    "player that has never saved settings is never given a made-up key"
)

print()
print("✓ Player port fix test passed")
