import socket
from unittest.mock import patch

import app.network_address as network_address_module
from app.network_address import (
    INVALID_HOST,
    PUBLIC_HOST,
    host_address_problem,
    is_local_network_ip,
    is_local_network_url,
    local_network_address,
)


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

for local in ("192.168.1.50", "10.0.0.5", "172.16.0.1", "127.0.0.1",
              "::1", "169.254.1.1", "fe80::1", "fe80::1%12", "fd00::1"):
    assert is_local_network_ip(local), local

for not_local in ("8.8.8.8", "1.1.1.1", "2001:4860:4860::8888", "",
                  None, "not-an-ip"):
    assert not is_local_network_ip(not_local), not_local

print("✓ Only private, loopback and link-local IPs count as local")


DNS_ANSWERS = {
    "localhost": ["127.0.0.1", "::1"],
    "media-box": ["192.168.1.50", "fe80::1%12"],
    "media.attacker.example": ["8.8.8.8"],
    "mixed.example": ["192.168.1.50", "8.8.8.8"],
}


def fake_getaddrinfo(host, *_args, **_kwargs):

    if host not in DNS_ANSWERS:
        raise socket.gaierror(11001, "No such host is known.")

    return [
        (
            socket.AF_INET6 if ":" in address else socket.AF_INET,
            socket.SOCK_STREAM,
            6,
            "",
            (address, 0),
        )
        for address in DNS_ANSWERS[host]
    ]


with patch(
    "app.network_address.socket.getaddrinfo",
    side_effect=fake_getaddrinfo,
) as fake_dns:

    # Literal IPs are checked directly, with no lookup.
    assert host_address_problem("192.168.1.50") is None
    assert host_address_problem("127.0.0.1") is None
    assert host_address_problem("8.8.8.8") == PUBLIC_HOST
    assert fake_dns.call_count == 0

    # Names are resolved; any public answer is refused.
    assert host_address_problem("media-box") is None
    assert host_address_problem("localhost") is None
    assert host_address_problem("media.attacker.example") == PUBLIC_HOST
    assert host_address_problem("mixed.example") == PUBLIC_HOST

    # A name that can't be resolved right now is left to the check
    # made right before sending.
    assert host_address_problem("offline.local") is None

    # Not a host name at all.
    assert host_address_problem("bad_name!") == INVALID_HOST
    assert host_address_problem("") == INVALID_HOST

    # Shape-only (reading an already-saved profile): no lookup.
    fake_dns.reset_mock()
    assert host_address_problem(
        "media.attacker.example",
        resolve=False,
    ) is None
    assert host_address_problem("8.8.8.8", resolve=False) == PUBLIC_HOST
    assert fake_dns.call_count == 0

    print("✓ A saved host name is resolved and refused if it points "
          "outside the local network")

    assert is_local_network_url("http://192.168.1.50:8096")
    assert is_local_network_url("http://[::1]:8096")
    assert is_local_network_url("http://media-box:32400")
    assert is_local_network_url("https://localhost:8920")
    assert not is_local_network_url("http://8.8.8.8:8096")
    assert not is_local_network_url("http://media.attacker.example:443")
    assert not is_local_network_url("http://mixed.example:8096")
    # Unresolvable fails closed: nothing is sent.
    assert not is_local_network_url("http://offline.local:8080")
    assert not is_local_network_url("")
    assert not is_local_network_url("http://")

    print("✓ Before sending, a host must resolve only to local addresses")

print()
print("✓ Local network address test passed")
