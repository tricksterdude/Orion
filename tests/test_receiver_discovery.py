import socket

from app.receivers.discovery import ReceiverDiscovery


print("=" * 60)
print("RECEIVER DISCOVERY TEST")
print("=" * 60)
print()


class Response:

    def __init__(self, payload):
        self.payload = payload

    def __enter__(self):
        return self

    def __exit__(self, *_):
        return False

    def read(self, limit):
        return self.payload[:limit]


class Socket:

    def __init__(self, responses):
        self.responses = list(responses)
        self.sent = []
        self.closed = False

    def setsockopt(self, *_):
        pass

    def settimeout(self, _):
        pass

    def bind(self, address):
        self.bound = address

    def sendto(self, payload, address):
        self.sent.append((payload, address))

    def recvfrom(self, _):
        if not self.responses:
            raise socket.timeout()
        return self.responses.pop(0)

    def close(self):
        self.closed = True


def response(location, extra=""):
    return (
        "HTTP/1.1 200 OK\r\n"
        f"LOCATION: {location}\r\n"
        "ST: urn:schemas-upnp-org:device:MediaRenderer:1\r\n"
        f"{extra}"
        "\r\n"
    ).encode("ascii")


xml = b"""<?xml version="1.0"?>
<root xmlns="urn:schemas-upnp-org:device-1-0">
  <device>
    <friendlyName>Living Room AVR</friendlyName>
    <manufacturer>Denon</manufacturer>
    <modelName>AVR-X1700H</modelName>
  </device>
</root>
"""

network = Socket(
    [
        (
            response("http://192.168.1.203:8080/description.xml"),
            ("192.168.1.203", 1900),
        ),
        (
            response(
                "http://192.168.1.203:8080/description.xml",
                'X-AV-Physical-Unit-Info: fn="Denon AVR"\r\n',
            ),
            ("192.168.1.203", 1900),
        ),
        (
            response(
                "http://8.8.8.8/device.xml",
                'X-AV-Physical-Unit-Info: fn="Denon outside LAN"\r\n',
            ),
            ("8.8.8.8", 1900),
        ),
    ]
)
opened = []


def open_description(url, timeout):
    opened.append((url, timeout))
    return Response(xml)


result = ReceiverDiscovery(
    socket_factory=lambda *_: network,
    url_opener=open_description,
    interface_addresses=lambda: ["192.168.1.10"],
    timeout=0.1,
).discover()

assert network.closed is True
assert network.bound == ("", 0)
assert len(network.sent) == 3
assert all(
    address == ReceiverDiscovery.ADDRESS
    for _, address in network.sent
)
assert len(result["candidates"]) == 1
candidate = result["candidates"][0]
assert candidate == {
    "id": "denon_marantz-192.168.1.203",
    "adapter": "denon_marantz",
    "family": "Denon / Marantz",
    "name": "Living Room AVR",
    "manufacturer": "Denon",
    "model": "AVR-X1700H",
    "host": "192.168.1.203",
    "source": "SSDP / UPnP",
    "verified": False,
}
assert opened
assert len(opened) == 1

print("✓ Announcements are collected before descriptions and deduplicated")


unsafe_calls = []
unknown = Socket(
    [
        (
            response(
                "http://192.168.1.99/device.xml",
                "SERVER: Generic renderer\r\n",
            ),
            ("192.168.1.50", 1900),
        )
    ]
)

safe = ReceiverDiscovery(
    socket_factory=lambda *_: unknown,
    url_opener=lambda *args, **kwargs: unsafe_calls.append(args),
    interface_addresses=lambda: ["192.168.1.10"],
    timeout=0.1,
).discover()

assert safe["candidates"] == []
assert unsafe_calls == []

print("✓ Description URLs cannot redirect discovery to another host")


class ReceiverStatus:

    def as_dict(self):
        return {
            "name": "Denon / Marantz",
            "available": True,
        }


class ConfiguredReceiver:

    def __init__(self, host):
        assert host == "192.168.1.203"

    def status(self):
        return ReceiverStatus()


configured_network = Socket([])
configured = ReceiverDiscovery(
    socket_factory=lambda *_: configured_network,
    interface_addresses=lambda: ["192.168.1.10"],
    receiver_factory=ConfiguredReceiver,
    timeout=0.1,
).discover(
    configured_receiver={
        "adapter": "denon_marantz",
        "host": "192.168.1.203",
        "name": "Living Room",
    }
)

assert configured["candidates"][0]["host"] == "192.168.1.203"
assert configured["candidates"][0]["name"] == "Living Room"
assert configured["candidates"][0]["verified"] is True
assert "status verified" in configured["candidates"][0]["source"]

print("✓ A configured receiver remains discoverable when multicast is silent")


class BrokenSocket:

    def __init__(self, *_):
        raise OSError("Discovery blocked")


blocked = ReceiverDiscovery(
    socket_factory=BrokenSocket,
).discover()

assert blocked["candidates"] == []
assert blocked["errors"] == ["Discovery blocked"]

print("✓ Network failures are harmless and remain manually recoverable")
print()
print("✓ Receiver discovery test passed")
