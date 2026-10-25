"""The last four findings of the 10 October code review (A2, B2, B3, B5)
and the .gitignore tidy-up."""

import ctypes
import importlib
import inspect
import json
from pathlib import Path

from app import mpv_controller, windows_named_pipe
from app.audio import windows_output
from app.jellyfin_controller import JellyfinController
from app.mpv_controller import MpvIpcError, NamedPipeClient
from app.receivers.base import ReceiverAdapter
from app.receivers.models import ReceiverCapabilities
from app.windows_named_pipe import PipeIpcError, PipeTimeoutError


# ---- A2: PROPVARIANT is large enough --------------------------------------

if ctypes.sizeof(ctypes.c_void_p) == 8:
    assert ctypes.sizeof(windows_output._PROPVARIANT) >= 24
assert ctypes.sizeof(windows_output._PROPVARIANT) >= 16

variant = windows_output._PROPVARIANT()
assert variant.variant_type == 0 and variant.wide_string is None

print("✓ The PROPVARIANT buffer is at least as big as Windows' own "
      "(24 bytes on 64-bit)")


# ---- B2: mpv replies are matched to their requests ------------------------

class Script:
    """Feeds NamedPipeClient from a list of byte chunks and records what
    it writes. A chunk that is an exception is raised."""

    def __init__(self, chunks):
        self.chunks = list(chunks)
        self.written = []

    def write_pipe(self, handle, data):
        self.written.append(json.loads(data.decode("utf-8")))

    def read_chunk(self, handle, timeout, **_):
        if not self.chunks:
            raise PipeTimeoutError("nothing more")
        chunk = self.chunks.pop(0)
        if isinstance(chunk, Exception):
            raise chunk
        return chunk


def line(**payload):
    return json.dumps(payload).encode("utf-8") + b"\n"


def client_with(chunks):
    script = Script(chunks)
    client = NamedPipeClient("test")
    client._handle = object()
    mpv_controller.write_pipe = script.write_pipe
    mpv_controller.read_chunk = script.read_chunk
    return client, script


original_write, original_read = mpv_controller.write_pipe, mpv_controller.read_chunk

try:

    # An event line arrives first, in the same read as the reply.
    client, script = client_with([
        line(event="pause") + line(request_id=1, error="success", data=True),
    ])
    assert client.request(["get_property", "pause"]) is True
    assert script.written[0]["request_id"] == 1

    # An event in one read, the reply in the next.
    client, script = client_with([
        line(event="seek"),
        line(event="playback-restart"),
        line(request_id=1, error="success", data="a.mkv"),
    ])
    assert client.request(["get_property", "path"]) == "a.mkv"

    print("✓ mpv's own event lines are never taken for a reply")

    # Reply and a later event arrive together; the next request still
    # gets its own reply, and nothing is dropped.
    client, script = client_with([
        line(request_id=1, error="success", data="one")
        + line(event="pause")
        + line(request_id=2, error="success", data="two"),
    ])
    assert client.request(["get_property", "a"]) == "one"
    assert client.request(["get_property", "b"]) == "two"
    assert [m["request_id"] for m in script.written] == [1, 2]

    print("✓ Two replies in one read are both kept, and each request has "
          "its own id")

    # A late answer to an earlier request is skipped.
    client, script = client_with([
        line(request_id=7, error="success", data="stale"),
        line(request_id=1, error="success", data="right"),
    ])
    assert client.request(["get_property", "x"]) == "right"

    print("✓ A late answer to an earlier request is skipped")

    # A reply split across two reads.
    whole = line(request_id=1, error="success", data="split")
    client, script = client_with([whole[:10], whole[10:]])
    assert client.request(["get_property", "x"]) == "split"

    # mpv's own error is still raised.
    client, script = client_with([
        line(request_id=1, error="property unavailable"),
    ])
    try:
        client.request(["get_property", "nothing"])
        raise AssertionError("an mpv error was ignored")
    except MpvIpcError as error:
        assert "property unavailable" in str(error)

    # Nothing arrives: bounded wait, then an MpvIpcError, not a hang.
    client, script = client_with([])
    try:
        client.request(["get_property", "x"])
        raise AssertionError("a missing reply did not fail")
    except MpvIpcError:
        pass

    # Garbage is reported, not guessed at.
    client, script = client_with([b"not json\n"])
    try:
        client.request(["get_property", "x"])
        raise AssertionError("garbage was accepted")
    except MpvIpcError as error:
        assert "unreadable" in str(error)

    # The pipe closing is reported.
    client, script = client_with([PipeIpcError("The pipe closed.")])
    try:
        client.request(["get_property", "x"])
        raise AssertionError("a closed pipe was ignored")
    except MpvIpcError:
        pass

    print("✓ Split replies work; mpv errors, timeouts, garbage and a "
          "closed pipe are all reported")

finally:

    mpv_controller.write_pipe = original_write
    mpv_controller.read_chunk = original_read


class FakeKernel32:
    """Stands in for kernel32 so read_chunk can run without a real pipe."""

    def __init__(self, available, data):
        self.available = list(available)
        self.data = data

    def PeekNamedPipe(self, handle, a, b, c, available_ref, d):
        value = self.available.pop(0) if self.available else 0
        if value is None:
            return 0
        available_ref._obj.value = value
        return 1

    def ReadFile(self, handle, buffer, to_read, read_ref, overlapped):
        chunk = self.data[:to_read]
        ctypes.memmove(buffer, chunk, len(chunk))
        read_ref._obj.value = len(chunk)
        return 1


original_kernel32 = windows_named_pipe._kernel32

try:

    windows_named_pipe._kernel32 = lambda: FakeKernel32([0, 0, 5], b"hello")
    ticks = iter(range(0, 1000))
    chunk = windows_named_pipe.read_chunk(
        object(), 5, clock=lambda: next(ticks) * 0.01, sleep=lambda s: None
    )
    assert chunk == b"hello"

    windows_named_pipe._kernel32 = lambda: FakeKernel32([0] * 50, b"")
    ticks = iter(range(0, 1000))
    try:
        windows_named_pipe.read_chunk(
            object(), 0.2, clock=lambda: next(ticks) * 0.01,
            sleep=lambda s: None,
        )
        raise AssertionError("an empty pipe did not time out")
    except PipeTimeoutError:
        pass

    windows_named_pipe._kernel32 = lambda: FakeKernel32([None], b"")
    try:
        windows_named_pipe.read_chunk(object(), 1)
        raise AssertionError("a broken pipe was not reported")
    except PipeIpcError:
        pass

finally:

    windows_named_pipe._kernel32 = original_kernel32

print("✓ read_chunk returns what is waiting, times out on silence and "
      "reports a closed pipe")


# ---- B3: Jellyfin keeps the phone's choice while the server catches up -----

assert JellyfinController.PENDING_SELECTION_SECONDS >= 30
assert JellyfinController.PENDING_SELECTION_SECONDS <= 60

print("✓ The Jellyfin choice is kept 45 seconds (bounded), not 15")


# ---- B5: only adapters that can set the volume say so ---------------------

modules = [
    "denon_marantz", "yamaha", "onkyo", "nad", "rotel", "anthem", "sony",
]
can_set = {}

for name in modules:
    module = importlib.import_module(f"app.receivers.{name}")
    adapters = [
        cls for _n, cls in inspect.getmembers(module, inspect.isclass)
        if "CAPABILITIES" in vars(cls)
    ]
    assert len(adapters) == 1, name
    adapter = adapters[0]
    capabilities = adapter.CAPABILITIES
    overrides = adapter.set_volume is not ReceiverAdapter.set_volume
    assert capabilities.set_volume is overrides, name
    can_set[name] = capabilities.set_volume
    assert capabilities.volume is True, name

assert can_set == {
    "denon_marantz": True, "yamaha": False, "onkyo": False, "nad": False,
    "rotel": False, "anthem": False, "sony": False,
}
assert ReceiverCapabilities().set_volume is False
assert "set_volume" in ReceiverCapabilities().as_dict()

print("✓ set_volume is advertised only by Denon / Marantz; the other six "
      "keep reporting the volume")


# ---- Housekeeping ---------------------------------------------------------

ignored = Path(".gitignore").read_text(encoding="utf-8").splitlines()
assert "data/player_locations.json" in [l.strip() for l in ignored]

print("✓ data/player_locations.json is git-ignored")

print()
print("✓ Review final four test passed")
