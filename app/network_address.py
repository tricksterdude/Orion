import ipaddress
import re
import socket
from urllib.parse import urlsplit


# A plain DNS host name: dot-separated labels of letters, digits and
# hyphens, 253 characters at most. Shared by every player connection
# (Plex, Emby, Jellyfin, Kodi, VLC) that is allowed to hold a host name.
HOST_NAME_PATTERN = re.compile(
    r"^(?=.{1,253}$)(?!-)(?:[A-Za-z0-9-]{1,63}\.)*"
    r"[A-Za-z0-9][A-Za-z0-9-]{0,62}$"
)

# Why a configured host was refused by host_address_problem().
INVALID_HOST = "invalid"
PUBLIC_HOST = "public"


def is_local_network_ip(value):
    """True when value is an IP address on this PC or the local network
    (private, loopback or link-local) - the only places a stored player
    key or password may ever be sent."""

    try:
        address = ipaddress.ip_address(str(value or ""))
    except ValueError:
        return False

    return bool(
        address.is_private
        or address.is_loopback
        or address.is_link_local
    )


def _resolved_addresses(hostname):
    """Every IP address a host name currently resolves to, or an empty
    set when it cannot be resolved right now."""

    try:
        results = socket.getaddrinfo(hostname, None)
    except (OSError, UnicodeError):
        return set()

    return {
        str(result[4][0])
        for result in results
        if result and len(result) > 4 and result[4]
    }


def host_address_problem(hostname, resolve=True):
    """Check a player's configured host (no scheme or port) before it is
    saved. Returns None when it is acceptable, INVALID_HOST when it is
    not a usable address at all, or PUBLIC_HOST when it is - or points
    to - an address outside the local network.

    A literal IP address is checked directly. A host name used to be
    accepted on its shape alone, so "plex.example.com" could quietly
    send a stored Plex/Emby/Jellyfin key or a Kodi/VLC password to an
    internet server. A host name is now resolved and refused if ANY
    address it points to is outside the local network (the connection
    may use any of them). A name that cannot be resolved right now
    (e.g. a "*.local" server that is switched off) is still accepted:
    is_local_network_url() re-checks it before anything is sent, so it
    can never be used while it points outside the local network.

    resolve=False checks only the shape, for re-reading an
    already-saved profile without a network lookup on every read.
    """

    hostname = str(hostname or "").strip()

    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        return None if is_local_network_ip(hostname) else PUBLIC_HOST

    if not HOST_NAME_PATTERN.fullmatch(hostname):
        return INVALID_HOST

    if not resolve:
        return None

    if any(
        not is_local_network_ip(address)
        for address in _resolved_addresses(hostname)
    ):
        return PUBLIC_HOST

    return None


def is_local_network_url(url):
    """True only when url's host is a local network IP address, or a
    host name that resolves - right now - exclusively to local network
    addresses. Checked immediately before a stored player key or
    password is sent, so a host name that has since been re-pointed at
    the internet (or one saved before names were checked at all) never
    receives it. A name that cannot be resolved fails closed."""

    try:
        hostname = urlsplit(str(url or "")).hostname
    except ValueError:
        return False

    if not hostname:
        return False

    try:
        ipaddress.ip_address(hostname)
    except ValueError:
        pass
    else:
        return is_local_network_ip(hostname)

    if not HOST_NAME_PATTERN.fullmatch(hostname):
        return False

    addresses = _resolved_addresses(hostname)

    return bool(addresses) and all(
        is_local_network_ip(address) for address in addresses
    )


def local_network_address():
    """The IPv4 address this PC would actually use to reach the rest of
    the local network - not just any address on any adapter.

    A PC often has several IPv4 addresses at once (a real Ethernet/WiFi
    adapter, plus virtual ones from WSL, Hyper-V, VPN clients, Docker,
    and similar) - enumerating adapters and guessing which one is "the
    real one" by name is unreliable, confirmed live: a WSL virtual
    adapter was mistaken for the real network address on this exact
    machine (23 September 2026).

    Asking the OS's own routing table instead sidesteps that guessing
    entirely: opening a UDP socket and "connecting" it to an address
    outside this machine (no packet is actually sent - UDP connect only
    picks a route and a local address for it) reports back the address
    the OS would really use to reach the network, the same address
    another device on that network would use to reach this PC.

    Returns the address as a string, or None if it could not be
    determined (no network connectivity, or an unexpected platform
    error) - callers must treat that as "unknown," not as an error to
    surface, since this is only ever used for an informational hint.
    """

    try:
        probe = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)

        try:
            # A public, unroutable-from-here address is fine - nothing
            # is actually sent to it. 8.8.8.8 is only used because it is
            # very likely to have a route from any normal network.
            probe.connect(("8.8.8.8", 80))
            address = probe.getsockname()[0]
        finally:
            probe.close()

    except OSError:
        return None

    if not address or address.startswith("127."):
        return None

    return address
