import socket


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
