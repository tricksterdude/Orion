import mimetypes

from flask import Flask

from app.api.routes import (
    configure_playback_handler,
    history,
    home,
    playback,
)

# Some Windows/Python installs have no ".woff2" entry in their mimetypes
# database, so Flask's static file handler would otherwise send the bundled
# Inter font as a generic "application/octet-stream". Registering it
# explicitly does not depend on the host machine's own configuration.
mimetypes.add_type("font/woff2", ".woff2")


class OrionAPIServer:

    def __init__(self, on_playback=None):

        self.app = Flask(__name__)

        configure_playback_handler(on_playback)

        self.app.register_blueprint(home)
        self.app.register_blueprint(playback)
        self.app.register_blueprint(history)

    def start(self):

        self.app.run(
            host="127.0.0.1",
            port=8765,
            debug=False,
            use_reloader=False,
            # A container update's own subprocess calls can take up
            # to 300 seconds - without this, Flask's single-threaded
            # dev server would block every other request (including
            # the dashboard's own status polling) for that whole time.
            threaded=True,
        )