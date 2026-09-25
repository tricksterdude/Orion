import mimetypes

from flask import Flask

from app.api.routes import (
    configure_playback_handler,
    history,
    home,
    playback,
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

    def __init__(self, on_playback=None, configuration=None):

        self.app = Flask(__name__)
        self.app.jinja_env.filters["capitalised_name"] = (
            _capitalised_name
        )
        self.configuration = configuration or local_configuration

        configure_playback_handler(on_playback)

        self.app.register_blueprint(home)
        self.app.register_blueprint(playback)
        self.app.register_blueprint(history)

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

        self.app.run(
            host=self._bind_host(),
            port=8765,
            debug=False,
            use_reloader=False,
            # A container update's own subprocess calls can take up
            # to 300 seconds - without this, Flask's single-threaded
            # dev server would block every other request (including
            # the dashboard's own status polling) for that whole time.
            threaded=True,
        )