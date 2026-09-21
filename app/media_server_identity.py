from concurrent.futures import ThreadPoolExecutor

import requests


JELLYFIN = "Jellyfin"
EMBY = "Emby"

IDENTITY_TIMEOUT = 1.5


def identify_media_server(base_url, session=None):
    """Say which media server really answers at an address.

    Jellyfin and Emby share a family of APIs and both default to port
    8096, so a saved address can quietly reach the other one - most
    often "localhost" on a PC that runs both, where IPv4 and IPv6 can be
    answered by different servers.

    The public info reply is open (no key needed) and differs in one
    verified way: Jellyfin's says ProductName "Jellyfin Server"; Emby's
    (checked against Emby Server 4.10) has no ProductName at all.

    Returns {"kind": "Jellyfin" | "Emby", "name": <server name>} or None
    when nothing recognisable answers, so an offline server, a wrong
    port or some other program never produces a claim.
    """

    if not base_url:
        return None

    try:
        response = (session or requests).get(
            f"{base_url}/System/Info/Public",
            timeout=IDENTITY_TIMEOUT,
        )

        if response.status_code != 200:
            return None

        document = response.json()
    except Exception:
        return None

    if not isinstance(document, dict):
        return None

    product = str(document.get("ProductName") or "").casefold()
    name = str(document.get("ServerName") or "").strip()

    if "jellyfin" in product:
        return {"kind": JELLYFIN, "name": name}

    if not product and document.get("Id") and document.get("Version"):
        return {"kind": EMBY, "name": name}

    return None


def wrong_server_note(expected, host, answering):
    """A plain-language warning when the saved address is answered by
    the other server, else None. Only ever describes something the user
    can fix, never a missing capability."""

    if not answering or answering["kind"] == expected:
        return None

    other = answering["kind"]
    called = (
        f' (its server name is "{answering["name"]}")'
        if answering["name"]
        else ""
    )

    return (
        f"The {expected} address {host} is answered by {other}"
        f"{called}, not {expected}. Emby and Jellyfin both use port "
        f"8096 unless you change one, and \"localhost\" can reach the "
        f"other one. Give one of them a different port, or use the "
        f"address of the server you meant."
    )


def saved_address_notes(controllers):
    """Check every saved Jellyfin/Emby address at once (so a slow or
    absent server costs one short wait, not one each).

    controllers maps a page key to (name, controller), e.g.
    {"jellyfin": ("Jellyfin", JellyfinController())}. Returns the same
    keys, each a warning sentence or None. An address that is empty,
    offline or answered by something unrecognised gives None: this
    only speaks up when it can name the other server that answers.
    """

    def check(item):

        key, (expected, controller) = item

        try:
            host = controller.configured_host()

            if not host:
                return key, None

            return key, wrong_server_note(
                expected,
                host,
                controller.identify_server(),
            )
        except Exception:
            return key, None

    with ThreadPoolExecutor(
        max_workers=max(1, len(controllers))
    ) as pool:
        return dict(pool.map(check, controllers.items()))
