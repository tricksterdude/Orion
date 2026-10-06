import mimetypes
import threading
import time

from flask import Flask, Response, request

from app.api.host_guard import host_header_allowed
from app.api.routes import (
    history,
    home,
    port_protection,
    secure_settings_store,
)
from app.local_configuration import local_configuration
from app.mobile_tls import (
    MOBILE_TLS_PORT,
    MobileTlsCertificate,
    set_mobile_tls_listener_active,
    set_mobile_tls_listener_problem,
)
from app.windows_port_reservations import (
    PORT_DENIED,
    PORT_IN_USE,
    PORT_RESERVED,
    port_reservations,
)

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
    # Only opened when the mobile API itself is enabled (see
    # _mobile_api_enabled()) - see docs/standout-roadmap.md and the
    # mobile-token-over-HTTP finding this closes. The port number
    # itself lives in app.mobile_tls, shared with the pairing payload
    # builder in app.api.routes.
    MOBILE_TLS_PORT = MOBILE_TLS_PORT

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

        # DNS-rebinding protection - see app/api/host_guard.py. Both
        # ports are StreamGaffer's own (the plain dashboard port and
        # the mobile app's separate TLS port), and this same
        # before_request hook runs for whichever one a request
        # actually arrived on.
        if host_header_allowed(
            request.headers.get("Host"),
            {self.PORT, self.MOBILE_TLS_PORT},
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

    def _mobile_api_enabled(self):

        # Same opt-in the mobile API's own routes already require (see
        # _require_mobile_api_token() in routes.py) - the TLS listener
        # has no reason to exist unless both switches are already on,
        # and any failure to read the profile stays off, matching every
        # other fail-closed check in this file.
        try:
            playback = self.configuration.read("media").get(
                "playback",
                {},
            )
            return (
                playback.get("mobile_api_enabled", False) is True
                and playback.get(
                    "network_access_enabled",
                    False,
                )
                is True
            )
        except Exception:
            return False

    def _start_mobile_tls_listener(self, bind_host):

        # Found 2026-10-03: Windows can reserve this port for itself
        # after a reboot (see app/windows_port_reservations.py). The
        # listener thread then died on its own while this method
        # still marked it active - so the plain port refused the
        # phones and the encrypted one did not exist. Checked first
        # now, so diagnostics can say why.
        #
        # Since 2026-10-05 a listener that cannot start no longer
        # falls back to the plain port (see app/mobile_tls.py): the
        # phone apps cannot connect until it is fixed, and each way
        # of failing leaves a plain sentence saying so.
        problem = self._port_problem(
            bind_host,
            self.MOBILE_TLS_PORT,
            "the connection the phone apps use to reach StreamGaffer "
            "securely",
        )

        retryable = bool(problem) and "Another program is using" in problem

        if problem:
            problem += " The phone apps cannot connect until it is free."

        set_mobile_tls_listener_problem(problem)

        if problem:
            print(f"! {problem}")

            if retryable and self.TLS_RETRY_SECONDS > 0:
                self._retry_mobile_tls_listener(bind_host)

            return

        self._launch_mobile_tls_listener(bind_host)

    # After an in-app restart the old StreamGaffer can still be letting go of
    # the phone port for a moment when the new one starts. Giving up for good
    # on the first look left the phone timing out until the next restart
    # (test PC, 6 October 2026). A port held by another program is looked at
    # again for a while; one Windows has reserved is not.
    TLS_RETRY_SECONDS = 60
    TLS_RETRY_INTERVAL_SECONDS = 2

    def _retry_mobile_tls_listener(self, bind_host):

        def retry():
            deadline = time.monotonic() + self.TLS_RETRY_SECONDS

            while time.monotonic() < deadline:
                time.sleep(self.TLS_RETRY_INTERVAL_SECONDS)

                problem = self._port_problem(
                    bind_host,
                    self.MOBILE_TLS_PORT,
                    "the connection the phone apps use to reach "
                    "StreamGaffer securely",
                )

                if problem and "Another program is using" not in problem:
                    # Something else is wrong now (reserved by Windows):
                    # say so, and stop trying.
                    set_mobile_tls_listener_problem(
                        problem + " The phone apps cannot connect until "
                        "it is free."
                    )
                    return

                if not problem:
                    set_mobile_tls_listener_problem(None)

                    if self._launch_mobile_tls_listener(bind_host):
                        print(
                            "The phone connection is now available "
                            f"(port {self.MOBILE_TLS_PORT})."
                        )

                    return

        threading.Thread(
            target=retry, name="orion-mobile-tls-retry", daemon=True
        ).start()

    def _launch_mobile_tls_listener(self, bind_host):

        try:
            certificate = MobileTlsCertificate(
                secure_settings=secure_settings_store
            )
            cert_path, key_path = certificate.materialize()
        except Exception:
            # A certificate problem must never take the whole app down
            # - the dashboard and playback carry on - but the phone
            # apps are not let in unencrypted instead.
            problem = (
                "StreamGaffer could not prepare the security "
                "certificate the phone apps use to connect securely, "
                "so the phone apps cannot connect. Restarting "
                "StreamGaffer usually fixes it."
            )
            set_mobile_tls_listener_problem(problem)
            print(f"! {problem}")
            return False

        thread = threading.Thread(
            target=lambda: self.app.run(
                host=bind_host,
                port=self.MOBILE_TLS_PORT,
                debug=False,
                use_reloader=False,
                threaded=True,
                ssl_context=(str(cert_path), str(key_path)),
            ),
            name="orion-mobile-tls",
            daemon=True,
        )
        thread.start()
        # Certificate and key resolved and the listener thread is up.
        set_mobile_tls_listener_active(True)
        return True

    @staticmethod
    def _port_problem(bind_host, port, purpose, reservations=None):
        """None when the port can be opened, otherwise one plain
        sentence saying why it cannot."""

        reservations = reservations or port_reservations

        try:
            state = reservations.probe(port, host=bind_host)
        except Exception:
            return None

        if state == PORT_RESERVED:
            return (
                f"Windows has taken over {purpose} (port {port}). "
                "This can happen after a restart. Restarting Windows "
                "usually frees it."
            )

        if state in (PORT_DENIED, PORT_IN_USE):
            return (
                f"Another program is using {purpose} (port {port}). "
                "Close that program or restart Windows, then start "
                "StreamGaffer again."
            )

        return None

    def start(self):

        bind_host = self._bind_host()
        self.network_access_active = (
            bind_host == self.ALL_INTERFACES
        )

        # Only does anything when the Protect button left work behind
        # (see app/port_protection.py) - has to happen here, before
        # StreamGaffer's own ports are opened below.
        try:
            port_protection.finish_pending()
        except Exception:
            pass

        if self._mobile_api_enabled():
            self._start_mobile_tls_listener(bind_host)

        # Said in plain words in the log before Flask's own traceback,
        # since with this port gone there is no dashboard to say it on.
        problem = self._port_problem(
            bind_host, self.PORT, "StreamGaffer's own dashboard"
        )

        if problem:
            print(f"! {problem}")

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