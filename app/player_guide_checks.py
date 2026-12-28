"""The "does it work yet?" checks at the end of a player's setup guide.

Each check says what it found in plain words, and is one of:

- ok:   done and working.
- todo: something to fix, with a short instruction (and, for the monitoring
        tick, a one-click fix).
- info: cannot be checked right now (for example the player is not open), or
        is a choice rather than a fault.

Nothing here changes anything. The one fix offered, ticking the player under
Playback monitoring, is a separate request the person presses.
"""

from pathlib import Path

PROVIDER_NAMES = {
    "mpc-hc": "MPC-HC",
    "mpc-be": "MPC-BE",
    "vlc": "VLC",
    "jellyfin": "Jellyfin",
    "emby": "Emby",
    "plex": "Plex",
    "kodi": "Kodi",
    "mpv": "mpv",
    "potplayer": "PotPlayer",
}

# Players Stremio can hand its films to (each one's guide shows a
# "Stremio hands its films to it" line).
STREMIO_EXTERNAL_PLAYERS = ("mpc-hc", "mpc-be", "mpv", "vlc")


def _check(label, state, detail, fix=None, link=None):

    result = {"label": label, "state": state, "detail": detail, "fix": fix}

    if link:
        # A word at the end of the sentence that opens something, for example
        # Windows' Default apps page.
        result["link"] = link

    return result


def _safe(call, default=None):

    try:
        return call()
    except Exception:
        return default


def _stremio_handoff_checks(identifier, name, row, playback, association):
    """Whether Windows hands Stremio's films to this player."""

    checks = []

    external = str(playback.get("stremio_external_player") or "")
    executable = Path(row["path"]).name if row and row.get("path") else name

    if external == identifier:
        if association is None:
            checks.append(
                _check(
                    "Stremio hands its films to it",
                    "info",
                    f"Stremio's external player is set to {name}. "
                    "StreamGaffer could not read what Windows opens .m3u "
                    "files with, so it cannot tell whether that is "
                    f"{name} yet. In Setup, press \"Choose Stremio's "
                    "player in Windows\", then check again.",
                )
            )
        elif executable.casefold() in association.casefold() or (
            # VLC registers its own file type, so Windows records "VLC.m3u"
            # rather than "Applications\vlc.exe".
            identifier == "vlc"
            and association.casefold().startswith("vlc.")
        ):
            checks.append(
                _check(
                    "Stremio hands its films to it",
                    "ok",
                    f"Stremio's external player is {name}, and Windows "
                    f"opens .m3u files with {executable}.",
                )
            )
        else:
            checks.append(
                _check(
                    "Stremio hands its films to it",
                    "todo",
                    f"Stremio's external player is {name}, but Windows "
                    "opens .m3u files with another application. Change the "
                    "default player for .m3u files in Windows apps settings",
                    link={
                        "text": "here",
                        "href": "ms-settings:defaultapps",
                    },
                )
            )
    else:
        checks.append(
            _check(
                "Stremio hands its films to it",
                "info",
                f"Stremio's external player is not {name}. That is fine if "
                f"you play files in {name} directly.",
            )
        )

    return checks


def _simple_player_checks(
    identifier, name, row, profile, controller, association
):
    """mpv and PotPlayer: no port and no web page, so their own checks."""

    checks = []
    playback = (profile or {}).get("media", {}).get("playback", {})
    reachable = bool(_safe(getattr(controller, "is_reachable", lambda: False)))

    if identifier == "mpv":
        pipe = str(playback.get("mpv_ipc") or "").strip() or "the default pipe"

        if reachable:
            checks.append(
                _check(
                    "StreamGaffer can reach mpv's pipe",
                    "ok",
                    f"mpv answers on {pipe}.",
                )
            )
        else:
            checks.append(
                _check(
                    "StreamGaffer can reach mpv's pipe",
                    "info",
                    "Nothing answers on the pipe. That is normal if mpv is "
                    "closed: open mpv, then check again. If mpv is open, "
                    "check that mpv.conf has the input-ipc-server line, that "
                    "its name matches the box above, and that mpv was "
                    "closed completely and opened again after you added it.",
                )
            )
    else:
        status = _safe(getattr(controller, "status", lambda: {})) or {}

        if reachable:
            checks.append(
                _check(
                    "A supported PotPlayer is open",
                    "ok",
                    "StreamGaffer can read the PotPlayer window.",
                )
            )
        else:
            checks.append(
                _check(
                    "A supported PotPlayer is open",
                    "info",
                    str(
                        status.get("message")
                        or "StreamGaffer could not find a supported "
                        "PotPlayer."
                    )
                    + " It must be version 26.08.19, the only PotPlayer "
                    "window open, and not run as administrator.",
                )
            )

    provider = PROVIDER_NAMES.get(identifier)

    if provider in (profile or {}).get("providers", []):
        checks.append(
            _check(
                "StreamGaffer is watching it",
                "ok",
                f"{provider} is ticked under Playback monitoring.",
            )
        )
    else:
        checks.append(
            _check(
                "StreamGaffer is watching it",
                "todo",
                f"{provider} is not ticked under Playback monitoring, so "
                "StreamGaffer ignores it.",
                fix="monitoring",
            )
        )

    if identifier in STREMIO_EXTERNAL_PLAYERS:
        checks.extend(
            _stremio_handoff_checks(
                identifier, name, row, playback, association
            )
        )

    return checks


def run_checks(
    identifier,
    rows,
    profile,
    controller,
    minimum_version=None,
    association=None,
    password_saved=None,
):

    row = next((item for item in rows if item["id"] == identifier), None)
    name = PROVIDER_NAMES.get(identifier, identifier)
    checks = []

    if row is None or not row.get("installed"):
        return [
            _check(
                f"{name} is installed",
                "todo",
                f"StreamGaffer cannot find {name} on this PC. Install it, "
                "then press Detect players on the dashboard.",
            )
        ]

    checks.append(
        _check(f"{name} is installed", "ok", f"Found at {row['path']}.")
    )

    if identifier in ("mpv", "potplayer"):
        return checks + _simple_player_checks(
            identifier, name, row, profile, controller, association
        )

    running = bool(_safe(getattr(controller, "is_running", lambda: False)))
    reachable = bool(
        _safe(getattr(controller, "is_reachable", lambda: False))
    )
    playback = (profile or {}).get("media", {}).get("playback", {})
    port = playback.get(f"{identifier.replace('-', '_')}_port")
    # VLC is found by an address (it can be on another computer), the MPC
    # players by a port on this PC.
    address = (
        str(playback.get("vlc_host") or "").strip()
        if identifier == "vlc"
        else ""
    )
    where = address if identifier == "vlc" else f"port {port}"

    if identifier == "vlc" and not address:
        checks.append(
            _check(
                "VLC's address is set",
                "todo",
                "No address is saved for VLC, so StreamGaffer does not know "
                "where to look. Type it in the first part of this page, for "
                "example localhost:8080, then check again.",
            )
        )
    elif identifier == "vlc":
        checks.append(
            _check("VLC's address is set", "ok", f"StreamGaffer looks for VLC at {address}.")
        )

    if minimum_version:
        outdated = _safe(getattr(controller, "outdated_version", lambda: None))

        if row.get("outdated") and row.get("problem"):
            checks.append(
                _check("The version is new enough", "todo", row["problem"])
            )
        elif outdated:
            checks.append(
                _check(
                    "The version is new enough",
                    "todo",
                    f"{name} {outdated} is installed, but StreamGaffer "
                    f"needs {name} {minimum_version} or newer. Install "
                    f"{name} {minimum_version} or newer (it is free), then "
                    "check again.",
                )
            )
        elif reachable:
            checks.append(
                _check(
                    "The version is new enough",
                    "ok",
                    f"{name} reports a version StreamGaffer can read.",
                )
            )
        else:
            checks.append(
                _check(
                    "The version is new enough",
                    "info",
                    f"Open {name} (with its web interface turned on) to "
                    f"check this. It must be {minimum_version} or newer.",
                )
            )

    problem = _safe(getattr(controller, "port_problem", lambda: None))

    if problem:
        checks.append(
            _check("The port is free", "todo", problem["message"])
        )
    elif identifier != "vlc":
        # (VLC may be on another computer, where this PC's port does not
        # matter, so it only ever reports a problem.)
        checks.append(
            _check(
                "The port is free",
                "ok",
                f"Windows has not reserved port {port}."
                if port
                else "Windows has not reserved the port.",
            )
        )

    if reachable:
        checks.append(
            _check(
                "StreamGaffer can reach the web interface",
                "ok",
                f"{name} answers on {where}.",
            )
        )
    elif running:
        checks.append(
            _check(
                "StreamGaffer can reach the web interface",
                "todo",
                f"{name} is open, but nothing answers on port {port}. "
                f"Check that \"Listen on port\" is ticked in {name}'s "
                "Options, that its port number is the same as the one in "
                f"Setup, and that {name} was closed with OK so the setting "
                "was saved.",
            )
        )
    elif identifier == "vlc":
        # StreamGaffer cannot tell whether VLC is open (it may be on another
        # computer), so this is advice, not a fault.
        checks.append(
            _check(
                "StreamGaffer can reach the web interface",
                "info",
                f"Nothing answers at {address or 'VLC'}. That is normal if "
                "VLC is closed: open VLC, then check again. If VLC is open, "
                "check that Web is ticked under Interface, Main interfaces, "
                "that a Lua HTTP password is set, that VLC was closed and "
                "opened again afterwards, and that the address above is "
                "right.",
            )
        )
    else:
        checks.append(
            _check(
                "StreamGaffer can reach the web interface",
                "info",
                f"{name} is not open, so this cannot be checked. Open "
                f"{name}, load a film, then check again.",
            )
        )

    if identifier == "vlc" and password_saved is not None:
        if password_saved:
            checks.append(
                _check(
                    "The password is saved",
                    "ok",
                    "A VLC password is saved in StreamGaffer.",
                )
            )
        else:
            checks.append(
                _check(
                    "The password is saved",
                    "todo",
                    "VLC's web interface always needs a password, and none "
                    "is saved in StreamGaffer. Type the one you set under "
                    "Lua HTTP in the first part of this page.",
                )
            )

    provider = PROVIDER_NAMES.get(identifier)
    ticked = provider in (profile or {}).get("providers", [])

    if ticked:
        checks.append(
            _check(
                "StreamGaffer is watching it",
                "ok",
                f"{provider} is ticked under Playback monitoring.",
            )
        )
    else:
        checks.append(
            _check(
                "StreamGaffer is watching it",
                "todo",
                f"{provider} is not ticked under Playback monitoring, so "
                "StreamGaffer ignores it.",
                fix="monitoring",
            )
        )

    if identifier in STREMIO_EXTERNAL_PLAYERS:
        checks.extend(
            _stremio_handoff_checks(
                identifier, name, row, playback, association
            )
        )

    return checks


def run_server_checks(
    identifier,
    profile,
    controller,
    key_saved=None,
    key_noun="API key",
    key_required=True,
    shared_server=True,
):
    """The same kind of list for a media server: is its address set, is the
    key saved and accepted, is it really that server, and is anything playing
    on this PC. Nothing here changes anything."""

    name = PROVIDER_NAMES.get(identifier, identifier)
    playback = (profile or {}).get("media", {}).get("playback", {})
    address = str(playback.get(f"{identifier}_host") or "").strip()
    checks = []

    if not address:
        checks.append(
            _check(
                f"{name}'s address is set",
                "todo",
                f"No address is saved for {name}, so StreamGaffer does not "
                "know where to look. Type it in the first part of this "
                "page, then check again.",
            )
        )
    else:
        checks.append(
            _check(
                f"{name}'s address is set",
                "ok",
                f"StreamGaffer looks for {name} at {address}.",
            )
        )

    if key_saved is False and not key_required:
        # e.g. Kodi with authentication off: a missing password is fine.
        checks.append(
            _check(
                f"The {key_noun} is saved",
                "info",
                f"No {name} {key_noun} is saved. That is fine if "
                f"{name}'s authentication is off; if it is on, type the "
                f"{key_noun} in the box above.",
            )
        )
    elif key_saved is False:
        checks.append(
            _check(
                f"The {key_noun} is saved",
                "todo",
                f"No {name} {key_noun} is saved in StreamGaffer. Follow "
                f"step 2 below and paste it into the {key_noun} box above.",
            )
        )
    elif key_saved:
        checks.append(
            _check(
                f"The {key_noun} is saved",
                "ok",
                f"A {name} {key_noun} is saved.",
            )
        )

    problem = _safe(getattr(controller, "port_problem", lambda: None))

    if problem:
        checks.append(
            _check("The port is free", "todo", problem["message"])
        )

    if address and (key_saved or not key_required):
        # No secret in use (Kodi without authentication): say only that
        # StreamGaffer reaches it.
        works = f" and the {key_noun} works" if key_saved else ""
        accepted = f" and accepted the {key_noun}" if key_saved else ""
        right_one = (
            f", and that the {key_noun} is the right one and has not "
            "been deleted or changed"
            if key_saved
            else ""
        )
        reachable = bool(
            _safe(getattr(controller, "is_reachable", lambda: False))
        )

        if reachable:
            checks.append(
                _check(
                    f"StreamGaffer reaches {name}{works}",
                    "ok",
                    f"{name} answered at {address}{accepted}.",
                )
            )

            server = _safe(getattr(controller, "identify_server", lambda: None))
            kind = (server or {}).get("kind")

            if kind and kind != name:
                checks.append(
                    _check(
                        f"It really is {name}",
                        "todo",
                        f"The address {address} answers as {kind}, not "
                        f"{name}. Both use port 8096 by default, so the two "
                        "addresses may be swapped. Check each server's "
                        "address in Setup.",
                    )
                )

            playing = _safe(getattr(controller, "now_playing", lambda: None))

            where = " on this PC" if shared_server else ""

            if playing and not shared_server:
                checks.append(
                    _check(
                        f"A film is playing in {name}",
                        "ok",
                        f"StreamGaffer can see what {name} is playing.",
                    )
                )
            elif not playing and not shared_server:
                checks.append(
                    _check(
                        f"A film is playing in {name}",
                        "info",
                        f"Nothing is playing in {name} right now. Start a "
                        "film in it, then check again.",
                    )
                )
            elif playing:
                checks.append(
                    _check(
                        f"A film is playing{where}",
                        "ok",
                        f"StreamGaffer can see what {name} is playing here.",
                    )
                )
            else:
                checks.append(
                    _check(
                        f"A film is playing{where}",
                        "info",
                        f"Nothing from {name} is playing on this PC right "
                        "now. Start a film in the desktop app (or in the "
                        "browser you named above), then check again. A "
                        "film playing on a phone or TV is ignored on "
                        "purpose.",
                    )
                )
        else:
            checks.append(
                _check(
                    f"StreamGaffer reaches {name}{works}",
                    "todo",
                    f"Nothing useful answered at {address}. Check that "
                    f"{name} is running and that the address is right"
                    f"{right_one}.",
                )
            )

    provider = PROVIDER_NAMES.get(identifier)
    ticked = provider in (profile or {}).get("providers", [])

    if ticked:
        checks.append(
            _check(
                "StreamGaffer is watching it",
                "ok",
                f"{provider} is ticked under Playback monitoring.",
            )
        )
    else:
        checks.append(
            _check(
                "StreamGaffer is watching it",
                "todo",
                f"{provider} is not ticked under Playback monitoring, so "
                "StreamGaffer ignores it.",
                fix="monitoring",
            )
        )

    return checks


EXTERNAL_PLAYER_NAMES = {
    "mpv": "mpv",
    "mpc-hc": "MPC-HC",
    "mpc-be": "MPC-BE",
    "vlc": "VLC",
}


def run_stremio_checks(rows, profile, status, chosen_controller, association=None):
    """Stremio is detected through the outside player it hands films to, so
    this looks at Stremio, that player, the Windows hand-off and the tick."""

    playback = (profile or {}).get("media", {}).get("playback", {})
    chosen = str(playback.get("stremio_external_player") or "mpv")

    if chosen not in EXTERNAL_PLAYER_NAMES:
        chosen = "mpv"

    player = EXTERNAL_PLAYER_NAMES[chosen]
    checks = []
    stremio_row = next((r for r in rows if r["id"] == "stremio"), None)

    if stremio_row and stremio_row.get("installed"):
        checks.append(
            _check(
                "Stremio is installed",
                "ok",
                f"Found at {stremio_row['path']}.",
            )
        )
    else:
        checks.append(
            _check(
                "Stremio is installed",
                "todo",
                "StreamGaffer cannot find Stremio on this PC. Install it, "
                "then press Detect players on the dashboard.",
            )
        )

    state = str((status or {}).get("state") or "")
    message = str((status or {}).get("message") or "")

    if state == "ready":
        checks.append(
            _check(
                "StreamGaffer is detecting Stremio's playback",
                "ok",
                message or "Stremio's playback is being detected.",
            )
        )
    elif state in ("restart_required", "unavailable"):
        checks.append(
            _check(
                "StreamGaffer is detecting Stremio's playback",
                "todo",
                message or "Stremio's playback is not being detected.",
            )
        )
    else:
        checks.append(
            _check(
                "StreamGaffer is detecting Stremio's playback",
                "info",
                "Stremio is not open, so this cannot be checked. Open "
                "Stremio, play a film, then check again.",
            )
        )

    player_row = next((r for r in rows if r["id"] == chosen), None)

    if not player_row or not player_row.get("installed"):
        checks.append(
            _check(
                f"{player} is installed",
                "todo",
                f"StreamGaffer cannot find {player} on this PC. Install it "
                "or choose another player above.",
            )
        )
    else:
        checks.append(
            _check(
                f"{player} is installed",
                "ok",
                f"Found at {player_row['path']}.",
            )
        )

        if bool(_safe(getattr(chosen_controller, "is_reachable", lambda: False))):
            checks.append(
                _check(
                    f"StreamGaffer can reach {player}",
                    "ok",
                    f"{player} answers.",
                )
            )
        else:
            checks.append(
                _check(
                    f"StreamGaffer can reach {player}",
                    "info",
                    f"{player} is not open or not set up yet. Use {player}'s "
                    "own setup page (from Setup), open it, then check again.",
                )
            )

    checks.extend(
        _stremio_handoff_checks(chosen, player, player_row, playback, association)
    )

    provider = player
    ticked = provider in (profile or {}).get("providers", [])

    if ticked:
        checks.append(
            _check(
                "StreamGaffer is watching it",
                "ok",
                f"{provider} is ticked under Playback monitoring.",
            )
        )
    else:
        checks.append(
            _check(
                "StreamGaffer is watching it",
                "todo",
                f"{provider} is not ticked under Playback monitoring, so "
                "StreamGaffer cannot see what Stremio plays.",
                fix="monitoring",
            )
        )

    return checks


def run_nuvio_checks(rows, profile, status, readiness):
    """Nuvio goes through StreamGaffer's local bridge to your AIOStreams, so
    the checks are the pieces of that chain."""

    status = status or {}
    readiness = readiness or {}
    checks = []
    version = str(status.get("version") or "")
    installed = bool(readiness.get("nuvio_installed") or status.get("installed"))

    if installed:
        checks.append(
            _check(
                "Nuvio is installed",
                "ok",
                f"Nuvio Desktop {version} is installed.".replace("  ", " "),
            )
        )
    else:
        checks.append(
            _check(
                "Nuvio is installed",
                "todo",
                "StreamGaffer cannot find Nuvio Desktop on this PC. Install "
                "it, then press Detect players on the dashboard.",
            )
        )

    if installed:
        confirmed = bool(status.get("telemetry_confirmed"))

        if confirmed:
            checks.append(
                _check(
                    "Playback detection for this Nuvio",
                    "ok",
                    "StreamGaffer has seen playback signals from this "
                    "version, so automatic cinema switching works with "
                    "it.",
                )
            )
        else:
            checks.append(
                _check(
                    "Playback detection for this Nuvio",
                    "info",
                    "StreamGaffer is trying playback detection with "
                    f"Nuvio {version or '(unknown version)'}, but has not "
                    "seen playback signals from it yet. Detection stays "
                    "on: play something in Nuvio once, and StreamGaffer "
                    "confirms this version automatically the first time "
                    "it sees playback signals. If cinema switching still "
                    "does not start, update StreamGaffer.",
                )
            )

    if readiness.get("service_configured"):
        checks.append(
            _check(
                "Your local AIOStreams is set up",
                "ok",
                "StreamGaffer knows your AIOStreams service.",
            )
        )
    else:
        checks.append(
            _check(
                "Your local AIOStreams is set up",
                "todo",
                "StreamGaffer does not know a local AIOStreams service yet. "
                "Set it up from Setup, then check again.",
            )
        )

    if readiness.get("linked"):
        checks.append(
            _check(
                "Your AIOStreams configuration is linked",
                "ok",
                "Linked"
                + (
                    f" (last checked {readiness['template_version']})."
                    if readiness.get("template_version")
                    else "."
                ),
            )
        )
    else:
        checks.append(
            _check(
                "Your AIOStreams configuration is linked",
                "todo",
                "Open the AIOStreams service page in StreamGaffer and press "
                "Link existing configuration.",
            )
        )

    if readiness.get("provider_enabled"):
        checks.append(
            _check(
                "StreamGaffer is watching it",
                "ok",
                "Nuvio is ticked under Playback monitoring.",
            )
        )
    else:
        checks.append(
            _check(
                "StreamGaffer is watching it",
                "todo",
                "Nuvio is not ticked under Playback monitoring, so "
                "StreamGaffer ignores it.",
                fix="monitoring",
            )
        )

    if status.get("playback_capture_active"):
        checks.append(
            _check(
                "Nuvio was opened from StreamGaffer",
                "ok",
                "StreamGaffer can see Nuvio's playback.",
            )
        )
    else:
        checks.append(
            _check(
                "Nuvio was opened from StreamGaffer",
                "info",
                "StreamGaffer cannot tell yet. After you add the address to "
                "Nuvio, close Nuvio completely and start it with "
                "StreamGaffer's Launch Nuvio, play a film, then check again.",
            )
        )

    return checks
