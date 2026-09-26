from app.mpv_privilege_bridge import (
    ElevatedMpvBridge,
    NoFurtherElevation,
    _handle_request,
    _json_line,
)
from app.windows_named_pipe import PipeIpcError


print("=" * 60)
print("MPV ELEVATED BRIDGE TEST")
print("=" * 60)
print()


class FakeClock:

    def __init__(self, start=0.0):
        self.now = start

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


def sleeper(_seconds):
    return None


# --- ElevatedMpvBridge -------------------------------------------------

try:
    ElevatedMpvBridge().request("shutdown")
    raise AssertionError("a non-whitelisted op was accepted")
except ValueError:
    pass

print("✓ Only the whitelisted read-only ops are accepted")

calls = []


def succeeding_transact(_pipe_name, op):
    calls.append(op)
    return {"data": True}


def never_launch():
    raise AssertionError("the helper should not be launched")


direct = ElevatedMpvBridge(
    transact=succeeding_transact,
    launcher=never_launch,
    clock=FakeClock(),
    sleep=sleeper,
)
assert direct.request("is_reachable") is True
assert calls == ["is_reachable"]

print("✓ An already-running helper answers without launching anything")

idle_calls = []


def idle_transact(_pipe_name, _op):
    idle_calls.append(1)
    return {"data": None}


idle = ElevatedMpvBridge(
    transact=idle_transact,
    launcher=never_launch,
    clock=FakeClock(),
    sleep=sleeper,
)
assert idle.request("now_playing") is None
assert len(idle_calls) == 1

print(
    "✓ A legitimate null reply (mpv idle) is returned as-is, "
    "not mistaken for 'no helper running'"
)

attempts = {"count": 0}


def fails_then_succeeds(_pipe_name, _op):
    attempts["count"] += 1
    if attempts["count"] < 3:
        raise PipeIpcError("not listening yet")
    return {"data": {"path": "movie.mkv"}}


launch_calls = []


def launch_started():
    launch_calls.append(1)
    return "started"


bridge = ElevatedMpvBridge(
    transact=fails_then_succeeds,
    launcher=launch_started,
    clock=FakeClock(),
    sleep=sleeper,
)
result = bridge.request("now_playing")
assert result == {"path": "movie.mkv"}
assert launch_calls == [1]

print(
    "✓ A missing helper is launched exactly once, then the request "
    "is retried until it answers"
)

# --- cooldown ------------------------------------------------------

clock = FakeClock()
relaunches = []


def always_fails(_pipe_name, _op):
    raise PipeIpcError("still not listening")


def counted_launch():
    relaunches.append(1)
    return "started"


cooldown_bridge = ElevatedMpvBridge(
    transact=always_fails,
    launcher=counted_launch,
    clock=clock,
    sleep=sleeper,
)
assert cooldown_bridge.request("is_reachable") is None
assert len(relaunches) == 1

# A caller polling again well within the cooldown window (e.g. the mpv
# playback watcher's 3s poll) must not trigger a second UAC prompt.
clock.advance(5)
assert cooldown_bridge.request("is_reachable") is None
assert len(relaunches) == 1

clock.advance(cooldown_bridge.LAUNCH_COOLDOWN_SECONDS + 1)
assert cooldown_bridge.request("is_reachable") is None
assert len(relaunches) == 2

print(
    "✓ A failed launch is not retried until the cooldown window "
    "passes - no UAC prompt loop"
)

# --- decline ---------------------------------------------------------

decline_calls = []


def declining_launch():
    decline_calls.append(1)
    return "declined"


declined_bridge = ElevatedMpvBridge(
    transact=always_fails,
    launcher=declining_launch,
    clock=FakeClock(),
    sleep=sleeper,
)
assert declined_bridge.request("is_reachable") is None
assert len(decline_calls) == 1

# Even long after any cooldown would have expired, a decline is final
# for the rest of this process's life.
assert declined_bridge.request("is_reachable") is None
assert declined_bridge.request("now_playing") is None
assert len(decline_calls) == 1

print(
    "✓ A user who cancels the UAC prompt is never asked again this run"
)

# --- NoFurtherElevation ------------------------------------------------

assert NoFurtherElevation.request("is_reachable") is None
assert NoFurtherElevation.request("now_playing") is None

print(
    "✓ The elevated helper's own controller cannot recurse into "
    "another elevation attempt"
)

# --- _handle_request (server-side request handling) --------------------


class StubController:

    def __init__(self, reachable=True, playing=None, raise_error=None):
        self.reachable = reachable
        self.playing = playing
        self.raise_error = raise_error

    def is_reachable(self):
        if self.raise_error:
            raise self.raise_error
        return self.reachable

    def now_playing(self):
        if self.raise_error:
            raise self.raise_error
        return self.playing


def factory_for(controller):
    return lambda: controller


reachable_response = _handle_request(
    _json_line({"op": "is_reachable"}),
    factory_for(StubController(reachable=True)),
)
assert reachable_response == _json_line({"data": True})

playing_response = _handle_request(
    _json_line({"op": "now_playing"}),
    factory_for(StubController(playing={"path": "a.mkv"})),
)
assert playing_response == _json_line({"data": {"path": "a.mkv"}})

print("✓ Whitelisted requests are answered from a fresh mpv detection")

rejected_response = _handle_request(
    _json_line({"op": "shutdown"}),
    factory_for(StubController()),
)
assert rejected_response == _json_line({"error": "unsupported_operation"})

malformed_response = _handle_request(
    b"not json\n",
    factory_for(StubController()),
)
assert malformed_response == _json_line({"error": "bad_request"})

error_response = _handle_request(
    _json_line({"op": "is_reachable"}),
    factory_for(StubController(raise_error=RuntimeError("boom"))),
)
assert error_response == _json_line({"error": "boom"})

print(
    "✓ Anything other than a whitelisted op is refused, and a "
    "detection failure is reported without crashing the server loop"
)

print()
print("mpv elevated bridge test passed")
