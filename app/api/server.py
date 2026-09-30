import mimetypes

from flask import Flask, Response, request

from app.api.host_guard import host_header_allowed
from app.api.routes import (
    history,
    home,
)
from app.local_configuration import local_configuration

# Some Windows/Python installs have no ".woff2" entry in their mimetypes
# database, so Flask's static file handler would otherwise send the bundled
# Inter font as a generic "application/octet-stream". Registering it
# explicitly does not depend on the host machine's own configuration.
mimetypes.add_type("font/woff2", ".woff2")


def _capitalised_name(value):

    # Docker container names are routinely all-lowercase
    # ("aiostreams", "usenetstreamer") - every dashboard page that
    # shows a name as a section/card/page label runs it through this
    # first, regardless of how it was actually stored, so a name added
    # before any per-service capitalisation existed still reads
    # properly. See docs/ui-conventions.md.
    text = str(value or "")

    return (text[:1].upper() + text[1:]) if text else text


class OrionAPIServer:

    LOCALHOST_ONLY = "127.0.0.1"
    # Every interface on this PC - the deliberate, explicit opt-in for
    # reaching Setup from another device (a phone/tablet) on the same
    # network. Never the default - see _bind_host().
    ALL_INTERFACES = "0.0.0.0"
    PORT = 8765

    def __init__(self, configuration=None):

        self.app = Flask(__name__)
        self.app.jinja_env.filters["capitalised_name"] = (
            _capitalised_name
        )
        self.configuration = configuration or local_configuration

        # Whether the running server was actually bound to every
        # interface. Only start() sets this, from the same decision it
        # binds with, so the Host check can never be looser than the
        # socket itself.
        self.network_access_active = False

        # Registered before any blueprint so it runs ahead of every
        # route, static files included.
        self.app.before_request(self._reject_unexpected_host)
        self.app.before_request(self._reject_non_mobile_remote_access)

        self.app.register_blueprint(home)
        self.app.register_blueprint(history)

    def _reject_unexpected_host(self):

        # DNS-rebinding protection - see app/api/host_guard.py.
        if host_header_allowed(
            request.headers.get("Host"),
            self.PORT,
            network_access=self.network_access_active,
        ):
            return None

        return Response(
            "Bad Request: unrecognised Host header.",
            status=400,
            mimetype="text/plain",
        )

    def _reject_non_mobile_remote_access(self):

        # Network access exists for exactly one reason: letting the
        # mobile app reach /api/mobile/* from a phone on the same
        # network. Turning it on binds this whole server to every
        # interface (_bind_host() below), not just those routes - every
        # ordinary dashboard page (Setup, Settings, Operations,
        # Diagnostics, the homepage, and everything else) was reachable
        # by anyone else on the same network too, with nothing but a
        # page-embedded action token standing in the way. That token is
        # not a login - it is readable in the page's own HTML by
        # anyone who can load the page at all, so it only ever stopped
        # a different website from submitting a form (its actual,
        # narrower job), never a person who can just open the page
        # directly. The homepage itself is the worst case: it embeds
        # the real mobile API bearer token in mobile_connect.html while
        # pairing is pending, so an unrestricted homepage leaked the
        # one secret meant to gate the mobile routes in the first
        # place. Applied unconditionally (not just "when network access
        # is on") rather than trusting network_access_active alone -
        # if a request ever reaches this process from somewhere other
        # than 127.0.0.1/::1, refusing it is correct regardless of why.
        if request.path.startswith("/api/mobile/"):
            return None

        # The one deliberate, narrow exception to the lockdown above:
        # a "Pair" press on this PC opens a short-lived, single-purpose
        # link (see TelevisionManager.access_token()) so someone without
        # the mobile app can still finish code-based TV pairing from a
        # second device. The path itself is reachable from the LAN: the
        # actual secret is the token the route handlers check, the same
        # way a password-reset link's path is public but its token
        # isn't. Without a valid token, /pair shows nothing but an
        # "expired" state - no television name, no pairing action.
        if request.path == "/pair" or request.path.startswith("/pair/"):
            return None

        if request.remote_addr in {"127.0.0.1", "::1"}:
            return None

        return Response(
            "Forbidden: this page is only available on this PC. Use "
            "the mobile app to reach StreamGaffer from another "
            "device.",
            status=403,
            mimetype="text/plain",
        )

    def _bind_host(self):

        # Localhost-only unless the profile explicitly opts in - and any
        # failure to read the profile also stays localhost-only, never
        # the other way around.
        try:
            media = self.configuration.read("media")
            enabled = (
                media.get("playback", {}).get(
                    "network_access_enabled",
                    False,
                )
                is True
            )
        except Exception:
            return self.LOCALHOST_ONLY

        return self.ALL_INTERFACES if enabled else self.LOCALHOST_ONLY

    def start(self):

        bind_host = self._bind_host()
        self.network_access_active = (
            bind_host == self.ALL_INTERFACES
        )

        self.app.run(
            host=bind_host,
            port=self.PORT,
            debug=False,
            use_reloader=False,
            # A container update's own subprocess calls can take up
            # to 300 seconds - without this, Flask's single-threaded
            # dev server would block every other request (including
            # the dashboard's own status polling) for that whole time.
            threaded=True,
        )