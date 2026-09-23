import socket

import app.network_address as network_address_module
from app.network_address import local_network_address


print("=" * 60)
print("LOCAL NETWORK ADDRESS TEST")
print("=" * 60)
print()


address = local_network_address()

assert address is None or isinstance(address, str)

if address is not None:
    assert not address.startswith("127.")
    assert address.count(".") == 3

print(
    "✓ A real detection attempt returns either a plausible IPv4 "
    "address or None, never a loopback address"
)


class FailingSocket:

    def __init__(self, *_args, **_kwargs):
        pass

    def connect(self, *_args, **_kwargs):
        raise OSError("network unreachable")

    def close(self):
        pass


original_socket = network_address_module.socket.socket
network_address_module.socket.socket = FailingSocket

try:
    assert local_network_address() is None
finally:
    network_address_module.socket.socket = original_socket

print(
    "✓ Any socket failure is treated as unknown, not surfaced as an "
    "error"
)


class LoopbackSocket:

    def __init__(self, *_args, **_kwargs):
        pass

    def connect(self, *_args, **_kwargs):
        return None

    def getsockname(self):
        return ("127.0.0.1", 0)

    def close(self):
        pass


network_address_module.socket.socket = LoopbackSocket

try:
    assert local_network_address() is None
finally:
    network_address_module.socket.socket = original_socket

print(
    "✓ A loopback result is treated as unknown rather than shown as "
    "this PC's real network address"
)

print()
print("✓ Local network address test passed")
