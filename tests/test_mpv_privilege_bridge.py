import ctypes
import os
import subprocess
import sys
import threading
import time
import uuid
from ctypes import wintypes

import app.mpv_privilege_bridge as bridge_module
from app.mpv_privilege_bridge import (
    BridgePipeSquattedError,
    BridgeServerError,
    ElevatedMpvBridge,
    HelperLaunch,
    NoFurtherElevation,
    ParentProcessGoneError,
    UntrustedPipeServerError,
    _BridgePipeInstances,
    _create_bridge_pipe,
    _default_transact,
    _exit_when_parent_process_dies,
    _handle_request,
    _helper_command,
    _json_line,
    _serve_connection,
    current_process_creation_time,
    run_bridge_server,
)
from app.windows_named_pipe import (
    PipeBusyError,
    PipeIpcError,
    PipeTimeoutError,
    close_pipe,
    open_pipe,
    pipe_server_process_id,
    read_line,
    write_pipe,
)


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


class FakeHelper:

    def __init__(self, pid=4242, alive=True):
        self.pid = pid
        self.alive = alive
        self.closed = False

    def is_alive(self):
        return self.alive

    def close(self):
        self.closed = True


def started_launcher(helper=None, calls=None):

    def launcher():
        if calls is not None:
            calls.append(1)
        return HelperLaunch("started", helper or FakeHelper())

    return launcher


def unique_pipe_name():
    return rf"\\.\pipe\streamgaffer-bridge-test-{uuid.uuid4().hex}"


# --- ElevatedMpvBridge -------------------------------------------------

try:
    ElevatedMpvBridge().request("shutdown")
    raise AssertionError("a non-whitelisted op was accepted")
except ValueError:
    pass

for not_a_string in ([], {"op": "is_reachable"}, None, 1):
    try:
        ElevatedMpvBridge().request(not_a_string)
        raise AssertionError(f"{not_a_string!r} was accepted as an op")
    except ValueError:
        pass

print(
    "✓ Only the whitelisted ops are accepted (and a non-string op is "
    "a clean ValueError, not a TypeError)"
)

calls = []
params = []
launches = []


def succeeding_transact(_pipe_name, op, expected_pid, param=None):
    assert expected_pid == 4242
    calls.append(op)
    params.append(param)
    return {"data": True}


direct = ElevatedMpvBridge(
    transact=succeeding_transact,
    launcher=started_launcher(calls=launches),
    clock=FakeClock(),
    sleep=sleeper,
)
assert direct.request("is_reachable") is True
assert launches == [1]
assert direct.request("is_reachable") is True
assert direct.request("now_playing") is True
assert direct.request("close") is True
assert direct.request("set_audio_track", 2) is True
assert direct.request("set_subtitle_track", -1) is True
assert launches == [1]
assert calls == [
    "is_reachable",
    "is_reachable",
    "now_playing",
    "close",
    "set_audio_track",
    "set_subtitle_track",
]
assert params == [None, None, None, None, 2, -1]

try:
    direct.request("set_audio_track", "not-a-number")
    raise AssertionError("a non-integer track index was accepted")
except ValueError:
    pass

print(
    "✓ Track-switching ops carry their index through to transact(), "
    "every other op always sends None regardless of what's passed, "
    "and a non-integer index is refused before it ever reaches the "
    "pipe"
)

print(
    "✓ The helper is launched once; after that it answers without "
    "launching anything"
)

transacted = []


def must_not_connect(_pipe_name, _op, _pid, _param=None):
    transacted.append(1)
    return {"data": True}


def declining_launcher():
    return HelperLaunch("declined", None)


no_helper = ElevatedMpvBridge(
    transact=must_not_connect,
    launcher=declining_launcher,
    clock=FakeClock(),
    sleep=sleeper,
)
assert no_helper.request("is_reachable") is None
assert transacted == []

print(
    "✓ Without a helper this process launched, whatever is serving the "
    "bridge pipe is never even connected to"
)

idle_calls = []


def idle_transact(_pipe_name, _op, _pid, _param=None):
    idle_calls.append(1)
    return {"data": None}


idle = ElevatedMpvBridge(
    transact=idle_transact,
    launcher=started_launcher(),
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


def fails_then_succeeds(_pipe_name, _op, _pid, _param=None):
    attempts["count"] += 1
    if attempts["count"] < 3:
        raise PipeIpcError("not listening yet")
    return {"data": {"path": "movie.mkv"}}


launch_calls = []

bridge = ElevatedMpvBridge(
    transact=fails_then_succeeds,
    launcher=started_launcher(calls=launch_calls),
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

# --- a running-but-silent helper is never launched twice -------------


def always_fails(_pipe_name, _op, _pid, _param=None):
    raise PipeIpcError("still not listening")


clock = FakeClock()
relaunches = []
stuck_helper = FakeHelper(alive=True)
stuck = ElevatedMpvBridge(
    transact=always_fails,
    launcher=started_launcher(helper=stuck_helper, calls=relaunches),
    clock=clock,
    sleep=sleeper,
)
assert stuck.request("is_reachable") is None
clock.advance(stuck.LAUNCH_COOLDOWN_SECONDS * 10)
assert stuck.request("is_reachable") is None
assert len(relaunches) == 1

print(
    "✓ While the helper we launched is still running, it is never "
    "launched a second time (no second UAC prompt)"
)

# --- cooldown ------------------------------------------------------

clock = FakeClock()
relaunches = []


def dead_helper_launcher():
    relaunches.append(1)
    return HelperLaunch("started", FakeHelper(alive=False))


cooldown_bridge = ElevatedMpvBridge(
    transact=always_fails,
    launcher=dead_helper_launcher,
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


def counted_decline():
    decline_calls.append(1)
    return HelperLaunch("declined", None)


declined_bridge = ElevatedMpvBridge(
    transact=always_fails,
    launcher=counted_decline,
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

# --- busy pipe is not "no helper" (issue 8) ---------------------------

busy_launches = []


def busy_transact(_pipe_name, _op, _pid, _param=None):
    raise PipeBusyError("every instance busy")


busy_bridge = ElevatedMpvBridge(
    transact=busy_transact,
    launcher=started_launcher(helper=FakeHelper(alive=False),
                              calls=busy_launches),
    clock=FakeClock(),
    sleep=sleeper,
)
# Launch once so a helper is known, then make it look alive-but-busy.
busy_bridge._helper = FakeHelper(alive=True)
assert busy_bridge.request("is_reachable") is None
assert busy_launches == []

print(
    "✓ A busy bridge pipe is reported as 'no answer this time', never "
    "treated as a missing helper that needs launching"
)

# --- untrusted server -------------------------------------------------


def untrusted_transact(_pipe_name, _op, _pid, _param=None):
    raise UntrustedPipeServerError("served by someone else")


untrusted = ElevatedMpvBridge(
    transact=untrusted_transact,
    launcher=started_launcher(),
    clock=FakeClock(),
    sleep=sleeper,
)
assert untrusted.request("now_playing") is None

print("✓ A reply from an untrusted pipe server is never returned")

# --- setup_complete gates the very first (automatic, background) launch

not_set_up_calls = []
not_set_up = ElevatedMpvBridge(
    transact=must_not_connect,
    launcher=started_launcher(calls=not_set_up_calls),
    clock=FakeClock(),
    sleep=sleeper,
    setup_complete=lambda: False,
)
assert not_set_up.needs_setup() is True
assert not_set_up.request("is_reachable") is None
assert not_set_up_calls == []

print(
    "✓ Before the one-time Setup step has completed, the background "
    "request path never triggers a UAC prompt on its own - no surprise "
    "elevation mid-playback"
)

already_set_up_calls = []
already_set_up = ElevatedMpvBridge(
    transact=succeeding_transact,
    launcher=started_launcher(calls=already_set_up_calls),
    clock=FakeClock(),
    sleep=sleeper,
    setup_complete=lambda: True,
)
assert already_set_up.needs_setup() is False
assert already_set_up.request("is_reachable") is True
assert already_set_up_calls == [1]

print(
    "✓ Once Setup has completed, the background path launches and "
    "works exactly as it always has"
)

# --- setup_now() is the explicit path that bypasses needs_setup() ------

setup_now_calls = []
setup_now_bridge = ElevatedMpvBridge(
    transact=succeeding_transact,
    launcher=started_launcher(calls=setup_now_calls),
    clock=FakeClock(),
    sleep=sleeper,
    setup_complete=lambda: False,
)
assert setup_now_bridge.needs_setup() is True
assert setup_now_bridge.setup_now() is True
assert setup_now_calls == [1]

print(
    "✓ setup_now() launches the helper even while needs_setup() is "
    "still true - this call is the consent, not something it waits for"
)

# A normal request now just talks to the already-running helper directly
# (_send() only calls _try_launch() when there's no live helper yet) -
# never launches a second one. needs_setup() still reports True here
# since nothing updates _setup_complete() itself; the real signal (a
# protected copy existing) only flips once the elevated helper has
# actually run and installed it, which this fake launcher doesn't do.
assert setup_now_bridge.request("is_reachable") is True
assert setup_now_calls == [1]

print(
    "✓ After setup_now() has started the helper, a normal request "
    "talks straight to it instead of launching a second one"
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

    def __init__(
        self,
        reachable=True,
        playing=None,
        closed=True,
        stop_playback_result=True,
        raise_error=None,
    ):
        self.reachable = reachable
        self.playing = playing
        self.closed = closed
        self.stop_playback_result = stop_playback_result
        self.raise_error = raise_error
        self.close_calls = 0
        self.stop_playback_calls = 0

    def is_reachable(self):
        if self.raise_error:
            raise self.raise_error
        return self.reachable

    def now_playing(self):
        if self.raise_error:
            raise self.raise_error
        return self.playing

    def close(self):
        if self.raise_error:
            raise self.raise_error
        self.close_calls += 1
        return self.closed

    def stop_playback(self):
        if self.raise_error:
            raise self.raise_error
        self.stop_playback_calls += 1
        return self.stop_playback_result

    def set_audio_track(self, index):
        if self.raise_error:
            raise self.raise_error
        self.audio_track_set_to = index
        return True

    def set_subtitle_track(self, index):
        if self.raise_error:
            raise self.raise_error
        self.subtitle_track_set_to = index
        return True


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

close_controller = StubController(closed=True)
close_response = _handle_request(
    _json_line({"op": "close"}),
    factory_for(close_controller),
)
assert close_response == _json_line({"data": True})
assert close_controller.close_calls == 1

stop_playback_controller = StubController(stop_playback_result=True)
stop_playback_response = _handle_request(
    _json_line({"op": "stop_playback"}),
    factory_for(stop_playback_controller),
)
assert stop_playback_response == _json_line({"data": True})
assert stop_playback_controller.stop_playback_calls == 1

track_controller = StubController()
audio_track_response = _handle_request(
    _json_line({"op": "set_audio_track", "param": 2}),
    factory_for(track_controller),
)
assert audio_track_response == _json_line({"data": True})
assert track_controller.audio_track_set_to == 2

subtitle_track_response = _handle_request(
    _json_line({"op": "set_subtitle_track", "param": -1}),
    factory_for(track_controller),
)
assert subtitle_track_response == _json_line({"data": True})
assert track_controller.subtitle_track_set_to == -1

print(
    "✓ Whitelisted requests are answered from a fresh mpv detection, "
    "including close and the two set_*_track ops - the non-read-only "
    "ones, always a fixed command shape, the track ops' only "
    "caller-supplied part being the plain integer index"
)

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


def exploding_factory():
    raise RuntimeError("factory failed")


factory_error = _handle_request(
    _json_line({"op": "now_playing"}), exploding_factory
)
assert factory_error == _json_line({"error": "factory failed"})

print(
    "✓ Anything other than a whitelisted op is refused, and a "
    "detection failure is reported without crashing the server loop"
)

for unhashable in ([], ["is_reachable"], {"x": 1}):
    response = _handle_request(
        _json_line({"op": unhashable}),
        factory_for(StubController()),
    )
    assert response == _json_line({"error": "unsupported_operation"})

print(
    "✓ A non-string op (e.g. {\"op\": []}) is refused cleanly instead "
    "of raising TypeError inside the elevated helper"
)

# --- _serve_connection survives a misbehaving client (issue 4) --------


class RecordingInstances:

    def __init__(self):
        self.released = []

    def release(self, handle):
        self.released.append(handle)


original_read_line = bridge_module.read_line
original_write_pipe = bridge_module.write_pipe

try:
    bridge_module.read_line = (
        lambda _handle, timeout=None: _json_line({"op": "is_reachable"})
    )

    def vanishing_client_write(_handle, _data):
        raise PipeIpcError("client went away mid-reply")

    bridge_module.write_pipe = vanishing_client_write
    instances = RecordingInstances()
    _serve_connection(
        "handle-1", factory_for(StubController()), instances, 1.0
    )
    assert instances.released == ["handle-1"]

    def unexpected_read(_handle, timeout=None):
        raise ValueError("something nobody anticipated")

    bridge_module.read_line = unexpected_read
    instances = RecordingInstances()
    _serve_connection(
        "handle-2", factory_for(StubController()), instances, 1.0
    )
    assert instances.released == ["handle-2"]

    # A client that keeps talking is cut off after a bounded number of
    # requests rather than holding its instance forever.
    served = []
    bridge_module.read_line = (
        lambda _handle, timeout=None: _json_line({"op": "is_reachable"})
    )
    bridge_module.write_pipe = lambda _handle, data: served.append(data)
    instances = RecordingInstances()
    _serve_connection(
        "handle-3", factory_for(StubController()), instances, 1.0
    )
    assert len(served) == bridge_module.MAX_REQUESTS_PER_CONNECTION
    assert instances.released == ["handle-3"]
finally:
    bridge_module.read_line = original_read_line
    bridge_module.write_pipe = original_write_pipe

print(
    "✓ A client that vanishes mid-reply, or any unexpected error, ends "
    "only that connection - the instance is always released"
)

# --- ctypes declarations (issue 1) ------------------------------------

kernel32 = bridge_module._kernel32()
for name in (
    "CreateNamedPipeW",
    "OpenProcess",
    "GetCurrentProcess",
):
    assert getattr(kernel32, name).restype is wintypes.HANDLE, name

for name in (
    "ConnectNamedPipe",
    "DisconnectNamedPipe",
    "CloseHandle",
    "GetProcessTimes",
):
    assert getattr(kernel32, name).restype is wintypes.BOOL, name
    assert getattr(kernel32, name).argtypes, name

assert bridge_module._shell32().ShellExecuteExW.argtypes
assert bridge_module._advapi32().OpenProcessToken.argtypes

try:
    _create_bridge_pipe("not-a-valid-pipe-name")
    raise AssertionError("an invalid pipe creation was not detected")
except OSError as error:
    assert getattr(error, "error_code", None) == 123, error

print(
    "✓ Win32 calls have explicit 64-bit-safe return types, so a failed "
    "CreateNamedPipeW is detected as a failure"
)

# The server must fail loudly - not spin - when the very first pipe
# instance can't be created.
sleeps = []
started = time.monotonic()
try:
    run_bridge_server(
        parent_pid=os.getpid(),
        pipe_name="not-a-valid-pipe-name",
        mpv_controller_factory=factory_for(StubController()),
        sleep=sleeps.append,
    )
    raise AssertionError("the server kept running without a pipe")
except BridgeServerError:
    pass
assert time.monotonic() - started < 5
assert sleeps == []

# A later instance failing is retried with a growing delay, then gives
# up - never a zero-delay loop.
fake_instances = {"created": 0}
original_create = bridge_module._create_bridge_pipe


def one_instance_then_failures(_pipe_name, first_instance=False):
    fake_instances["created"] += 1
    if fake_instances["created"] == 1:
        return "fake-handle"
    raise bridge_module._PipeCreateError("out of resources", 1450)


class FakeKernel:

    @staticmethod
    def ConnectNamedPipe(_handle, _overlapped):
        return True

    @staticmethod
    def DisconnectNamedPipe(_handle):
        return True

    @staticmethod
    def CloseHandle(_handle):
        return True


original_kernel32 = bridge_module._kernel32
original_start_serving = bridge_module._start_serving

sleeps = []
try:
    bridge_module._create_bridge_pipe = one_instance_then_failures
    bridge_module._kernel32 = lambda: FakeKernel
    bridge_module._start_serving = lambda *_args: None
    bridge_module._exit_when_parent_process_dies = (
        lambda _pid, _created=None: None
    )
    run_bridge_server(
        parent_pid=os.getpid(),
        pipe_name=unique_pipe_name(),
        mpv_controller_factory=factory_for(StubController()),
        sleep=sleeps.append,
    )
    raise AssertionError("repeated failures never stopped the server")
except BridgeServerError:
    pass
finally:
    bridge_module._create_bridge_pipe = original_create
    bridge_module._kernel32 = original_kernel32
    bridge_module._start_serving = original_start_serving
    bridge_module._exit_when_parent_process_dies = (
        _exit_when_parent_process_dies
    )

assert len(sleeps) == bridge_module._MAX_CONSECUTIVE_CREATE_FAILURES - 1
assert all(delay > 0 for delay in sleeps)
assert sleeps == sorted(sleeps)

print(
    "✓ Pipe creation failures stop the helper (first instance) or back "
    "off and eventually stop it (later instances) - no busy loop"
)

# --- FILE_FLAG_FIRST_PIPE_INSTANCE (issue 2) --------------------------

squatted_name = unique_pipe_name()
squatter = _create_bridge_pipe(squatted_name, first_instance=True)

try:
    try:
        _create_bridge_pipe(squatted_name, first_instance=True)
        raise AssertionError("a squatted pipe name was accepted")
    except BridgePipeSquattedError:
        pass

    try:
        run_bridge_server(
            parent_pid=os.getpid(),
            pipe_name=squatted_name,
            mpv_controller_factory=factory_for(StubController()),
            sleep=sleeper,
        )
        raise AssertionError("the helper served a squatted pipe")
    except BridgePipeSquattedError:
        pass
finally:
    close_pipe(squatter)

instances = _BridgePipeInstances(unique_pipe_name())
first = instances.create()
second = instances.create()
assert instances.count == 2
instances.release(first)
instances.release(second)
assert instances.count == 0

print(
    "✓ The helper refuses to start if another process already created "
    "the bridge pipe's name"
)

# --- real bridge server end to end (issues 3, 4, 5) -------------------

live_pipe = unique_pipe_name()
server_errors = []


def serve_live():
    try:
        run_bridge_server(
            parent_pid=os.getpid(),
            parent_creation_time=current_process_creation_time(),
            mpv_controller_factory=factory_for(
                StubController(reachable=True, playing={"path": "a.mkv"})
            ),
            pipe_name=live_pipe,
            read_timeout=0.5,
        )
    except BaseException as error:
        server_errors.append(error)


threading.Thread(target=serve_live, daemon=True).start()


def transact_when_ready(op, expected_pid, timeout=5.0):
    deadline = time.monotonic() + timeout
    while True:
        try:
            return _default_transact(live_pipe, op, expected_pid)
        except UntrustedPipeServerError:
            raise
        except PipeIpcError:
            if time.monotonic() > deadline:
                raise
            time.sleep(0.05)


assert transact_when_ready("is_reachable", os.getpid()) == {"data": True}
assert _default_transact(live_pipe, "now_playing", os.getpid()) == {
    "data": {"path": "a.mkv"}
}

handle = open_pipe(live_pipe, busy_timeout=2)
try:
    assert pipe_server_process_id(handle) == os.getpid()
finally:
    close_pipe(handle)

try:
    _default_transact(live_pipe, "is_reachable", os.getpid() + 4)
    raise AssertionError("a pipe served by the wrong process was trusted")
except UntrustedPipeServerError:
    pass

print(
    "✓ The bridge client checks the pipe's server process ID and "
    "refuses one that isn't the helper it launched"
)

# Malformed and vanishing clients don't take the server down.
handle = open_pipe(live_pipe, busy_timeout=2)
try:
    write_pipe(handle, _json_line({"op": []}))
    assert read_line(handle, timeout=2) == _json_line(
        {"error": "unsupported_operation"}
    ).rstrip(b"\n")
finally:
    close_pipe(handle)

handle = open_pipe(live_pipe, busy_timeout=2)
write_pipe(handle, b'{"op": "is_rea')
close_pipe(handle)

handle = open_pipe(live_pipe, busy_timeout=2)
write_pipe(handle, _json_line({"op": "now_playing"}))
close_pipe(handle)

assert transact_when_ready("is_reachable", os.getpid()) == {"data": True}
assert server_errors == []

print(
    "✓ The live server answers a malformed op with an error and keeps "
    "serving after clients vanish mid-request"
)

# A silent client neither blocks real requests nor holds its instance.
silent = open_pipe(live_pipe, busy_timeout=2)
try:
    started = time.monotonic()
    assert transact_when_ready("is_reachable", os.getpid(), 2.0) == {
        "data": True
    }
    assert time.monotonic() - started < 2.0

    started = time.monotonic()
    try:
        read_line(silent, timeout=5)
        raise AssertionError("the server sent a silent client data")
    except PipeTimeoutError:
        raise AssertionError("the server never dropped a silent client")
    except PipeIpcError:
        pass
    assert time.monotonic() - started < 3.0
finally:
    close_pipe(silent)

assert server_errors == []

print(
    "✓ A connected-but-silent client doesn't block other requests, and "
    "the server drops it after its read timeout"
)

# --- read_line timeout (issue 5) --------------------------------------

timeout_pipe = unique_pipe_name()
server_handle = _create_bridge_pipe(timeout_pipe, first_instance=True)
client_handle = open_pipe(timeout_pipe)
try:
    started = time.monotonic()
    try:
        read_line(server_handle, timeout=0.3)
        raise AssertionError("read_line returned with no data")
    except PipeTimeoutError:
        pass
    elapsed = time.monotonic() - started
    assert 0.25 <= elapsed < 2.0, elapsed

    write_pipe(client_handle, b"hello\n")
    assert read_line(server_handle, timeout=1) == b"hello"
finally:
    close_pipe(client_handle)
    close_pipe(server_handle)

print("✓ read_line with a timeout gives up on a silent peer")

# --- busy pipe handling (issue 8) -------------------------------------

busy_pipe = unique_pipe_name()
only_instance = _create_bridge_pipe(busy_pipe, first_instance=True)
occupant = open_pipe(busy_pipe)
extra_instance = []
try:
    started = time.monotonic()
    try:
        open_pipe(busy_pipe, busy_timeout=0.3)
        raise AssertionError("a busy pipe was opened")
    except PipeBusyError:
        pass
    assert time.monotonic() - started < 2.0

    def free_an_instance_soon():
        time.sleep(0.3)
        extra_instance.append(_create_bridge_pipe(busy_pipe))

    threading.Thread(target=free_an_instance_soon, daemon=True).start()
    waited = open_pipe(busy_pipe, busy_timeout=5)
    close_pipe(waited)
finally:
    close_pipe(occupant)
    close_pipe(only_instance)
    for handle in extra_instance:
        close_pipe(handle)

try:
    open_pipe(unique_pipe_name(), busy_timeout=5)
    raise AssertionError("a missing pipe was opened")
except PipeBusyError:
    raise AssertionError("a missing pipe was reported as busy")
except PipeIpcError:
    pass

print(
    "✓ A busy pipe is waited on with WaitNamedPipe and reported as "
    "busy, distinct from a pipe that doesn't exist"
)

# --- parent process watch (issue 6) -----------------------------------

try:
    _exit_when_parent_process_dies(0)
    raise AssertionError("an unopenable parent was tolerated")
except ParentProcessGoneError:
    pass

exited = subprocess.Popen([sys.executable, "-c", "pass"])
exited.wait()
try:
    _exit_when_parent_process_dies(exited.pid)
    raise AssertionError("an already-exited parent was tolerated")
except ParentProcessGoneError:
    pass

own_creation_time = current_process_creation_time()
assert own_creation_time

try:
    _exit_when_parent_process_dies(os.getpid(), own_creation_time + 1)
    raise AssertionError("a PID with the wrong creation time was trusted")
except ParentProcessGoneError:
    pass

_exit_when_parent_process_dies(os.getpid(), own_creation_time)

command, arguments = _helper_command(
    argv0=sys.executable, packaged=False, parent_creation_time=12345
)
assert f"--parent-pid {os.getpid()}" in arguments
assert "--parent-created 12345" in arguments

print(
    "✓ The helper exits instead of running orphaned when its parent "
    "can't be opened, has exited, or its PID was reused"
)

# --- packaged _helper_command() prefers a protected copy once one exists

from pathlib import Path  # noqa: E402
from tempfile import TemporaryDirectory  # noqa: E402

with TemporaryDirectory() as packaged_test_root:

    root = Path(packaged_test_root)
    per_user_exe = root / "install" / "mpv_elevation_helper.exe"
    per_user_exe.parent.mkdir(parents=True)
    per_user_exe.write_bytes(b"packaged build")
    program_files = root / "Program Files"

    original_program_files = os.environ.get("ProgramFiles")
    os.environ["ProgramFiles"] = str(program_files)

    try:
        # _helper_command() resolves the per-user path (Path.resolve())
        # before using it, so the expected value here must go through the
        # same resolution - comparing against the raw, unresolved path
        # happened to match on one machine's temp-directory layout but
        # not another's (caught by CI, not local testing).
        resolved_per_user_exe = per_user_exe.resolve()

        command, _arguments = _helper_command(
            argv0=str(per_user_exe), packaged=True
        )
        assert command == str(resolved_per_user_exe)

        print(
            "✓ With no protected copy installed yet, _helper_command() "
            "falls back to the per-user path - the one elevation that "
            "also bootstraps the protected copy"
        )

        protected_path = (
            program_files
            / "StreamGaffer"
            / "mpv-helper"
            / "mpv_elevation_helper.exe"
        )
        protected_path.parent.mkdir(parents=True)
        protected_path.write_bytes(b"packaged build")

        command, _arguments = _helper_command(
            argv0=str(per_user_exe), packaged=True
        )
        assert command == str(protected_path)

        print(
            "✓ Once a matching protected copy exists, _helper_command() "
            "chooses it over the per-user path"
        )
    finally:
        if original_program_files is None:
            os.environ.pop("ProgramFiles", None)
        else:
            os.environ["ProgramFiles"] = original_program_files

# --- SECURITY_SQOS_PRESENT | SECURITY_IDENTIFICATION (issue 7) --------

advapi32 = ctypes.WinDLL("advapi32", use_last_error=True)
advapi32.ImpersonateNamedPipeClient.argtypes = [wintypes.HANDLE]
advapi32.ImpersonateNamedPipeClient.restype = wintypes.BOOL
advapi32.OpenThreadToken.argtypes = [
    wintypes.HANDLE,
    wintypes.DWORD,
    wintypes.BOOL,
    ctypes.POINTER(wintypes.HANDLE),
]
advapi32.OpenThreadToken.restype = wintypes.BOOL
advapi32.GetTokenInformation.argtypes = [
    wintypes.HANDLE,
    ctypes.c_int,
    wintypes.LPVOID,
    wintypes.DWORD,
    ctypes.POINTER(wintypes.DWORD),
]
advapi32.GetTokenInformation.restype = wintypes.BOOL
advapi32.RevertToSelf.argtypes = []
advapi32.RevertToSelf.restype = wintypes.BOOL
test_kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
test_kernel32.GetCurrentThread.restype = wintypes.HANDLE
test_kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
test_kernel32.CreateFileW.argtypes = [
    wintypes.LPCWSTR,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.LPVOID,
    wintypes.DWORD,
    wintypes.DWORD,
    wintypes.HANDLE,
]
test_kernel32.CreateFileW.restype = wintypes.HANDLE


def impersonation_level_granted(open_client):
    """Level the server gets when impersonating a client opened by
    open_client(name): 1 = Identification, 2 = Impersonation."""

    name = unique_pipe_name()
    server = _create_bridge_pipe(name, first_instance=True)
    client = open_client(name)
    result = {}

    try:
        write_pipe(client, b"hi\n")
        read_line(server, timeout=2)

        def impersonate():
            assert advapi32.ImpersonateNamedPipeClient(server)
            try:
                token = wintypes.HANDLE()
                assert advapi32.OpenThreadToken(
                    test_kernel32.GetCurrentThread(),
                    0x0008,  # TOKEN_QUERY
                    True,
                    ctypes.byref(token),
                ), ctypes.get_last_error()
                level = ctypes.c_int()
                size = wintypes.DWORD()
                assert advapi32.GetTokenInformation(
                    token,
                    9,  # TokenImpersonationLevel
                    ctypes.byref(level),
                    ctypes.sizeof(level),
                    ctypes.byref(size),
                )
                test_kernel32.CloseHandle(token)
                result["level"] = level.value
            finally:
                advapi32.RevertToSelf()

        worker = threading.Thread(target=impersonate)
        worker.start()
        worker.join()
    finally:
        close_pipe(client)
        close_pipe(server)

    return result.get("level")


def open_without_sqos(name):
    return test_kernel32.CreateFileW(
        name, 0xC0000000, 0, None, 3, 0, None
    )


assert impersonation_level_granted(open_without_sqos) == 2
assert impersonation_level_granted(open_pipe) == 1

print(
    "✓ Pipe clients only ever grant a server Identification-level "
    "impersonation, never full Impersonation"
)

print()
print("mpv elevated bridge test passed")
