"""Host-header check that stops DNS-rebinding attacks on the local API.

A web page on some other site can point a domain it controls at
127.0.0.1. The browser still treats that page and that domain as the
same origin, so the page's script can then read StreamGaffer's own pages
(including the per-process tokens embedded in them) and use those tokens
on protected POST routes. The loopback-only check in routes.py does not
help here, because the connection really does come from 127.0.0.1.

What the attacker cannot change is the Host header: the browser always
sends the name in the address bar (their domain). So every request must
name this PC itself - a loopback name by default, and additionally this
PC's own network addresses only when Network access is switched on.
"""

import ipaddress
import socket

from app.network_address import local_network_address


LOOPBACK_HOSTNAMES = frozenset(
    {
        "127.0.0.1",
        "localhost",
        "::1",
    }
)


def split_host_header(value):
    """Return ``(hostname, port)`` from a Host header, or ``None``.

    The hostname is lower-cased and IPv6 brackets are removed; the port
    is an int, or ``None`` when the header names no port. Anything that
    does not parse cleanly returns ``None`` so the caller rejects it.
    """

    if not isinstance(value, str):
        return None

    value = value.strip().lower()

    if not value:
        return None

    if value.startswith("["):
        closing = value.find("]")

        if closing == -1:
            return None

        hostname = value[1:closing]
        remainder = value[closing + 1:]

        if remainder == "":
            port_text = None
        elif remainder.startswith(":"):
            port_text = remainder[1:]
        else:
            return None

    elif value.count(":") > 1:
        # An unbracketed IPv6 literal is not a valid Host header.
        return None

    else:
        hostname, separator, port_text = value.partition(":")

        if not separator:
            port_text = None

    if not hostname:
        return None

    if port_text is None:
        return hostname, None

    if not port_text.isascii() or not port_text.isdigit():
        return None

    port = int(port_text)

    if not 0 < port < 65536:
        return None

    return hostname, port


def this_pc_network_names():
    """Every name another device on the network could use for this PC.

    Only consulted when Network access is on and the request did not use
    a loopback name, so the normal localhost path never pays for it.
    Every adapter's own address is included (not just the "main" one
    local_network_address() reports), because a request that arrived on
    any of them genuinely reached this PC.
    """

    names = set()

    try:
        import psutil

        for addresses in psutil.net_if_addrs().values():
            for address in addresses:
                if address.family in (socket.AF_INET, socket.AF_INET6):
                    # Drop an IPv6 zone index such as "%12".
                    names.add(
                        str(address.address).split("%", 1)[0].lower()
                    )
    except Exception:
        pass

    primary = local_network_address()

    if primary:
        names.add(primary)

    try:
        computer_name = socket.gethostname().strip().lower()
    except OSError:
        computer_name = ""

    if computer_name:
        names.add(computer_name)
        names.add(f"{computer_name}.local")

    return names


def host_header_allowed(
    value,
    port,
    network_access=False,
    network_names=None,
):
    """True when a Host header names this PC on StreamGaffer's port.

    ``port`` is either a single port number or an iterable of the ones
    StreamGaffer itself actually listens on (the plain dashboard port
    and, when the mobile API is on, its separate TLS port - see
    OrionAPIServer.MOBILE_TLS_PORT). A request that really arrived on
    one of those ports is legitimate regardless of which one the Host
    header names, since a rebinding attacker cannot choose it anyway.

    A missing port is tolerated: DNS rebinding depends only on the
    hostname the browser shows, and a port-less loopback Host (which
    Flask's own test client sends) cannot be produced by another site.
    A port that is present must be one of StreamGaffer's own.
    """

    parsed = split_host_header(value)

    if parsed is None:
        return False

    hostname, requested_port = parsed

    allowed_ports = {port} if isinstance(port, int) else set(port)

    if requested_port is not None and requested_port not in allowed_ports:
        return False

    if hostname in LOOPBACK_HOSTNAMES:
        return True

    if not network_access:
        return False

    try:
        # Normalise IP literals, e.g. an expanded IPv6 form.
        hostname = str(ipaddress.ip_address(hostname))
    except ValueError:
        pass

    names = (
        network_names()
        if network_names is not None
        else this_pc_network_names()
    )

    return hostname in names
