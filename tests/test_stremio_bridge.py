import json
import time
from pathlib import Path
from tempfile import TemporaryDirectory

from app.api.aiostreams_templates import TemplateUpdateError
from app.stremio_bridge import (
    StremioAIOStreamsBridge,
    StremioPlaybackTelemetry,
)


print("=" * 60)
print("STREMIO AIOSTREAMS BRIDGE TEST")
print("=" * 60)
print()


class Updates:

    @staticmethod
    def _load_state():
        return {
            "uuid": "11111111-2222-3333-4444-555555555555",
            "encrypted_password": "opaque/session+token",
        }

    @staticmethod
    def _local_base_url(value):
        assert value == "http://127.0.0.1:3500"
        return value


class UnlinkedUpdates(Updates):

    @staticmethod
    def _load_state():
        return None


class Response:

    def __init__(self, document):
        self.content = json.dumps(document).encode("utf-8")
        self.status_code = 200
        self.headers = {"Content-Type": "application/json"}


class Session:

    def __init__(self, streams):
        self.urls = []
        self.closed = False
        self.streams = streams

    def get(self, url, **options):
        self.urls.append((url, options))

        if url.endswith("manifest.json"):
            return Response(
                {
                    "id": "com.aiostreams",
                    "name": "AIOStreams",
                    "resources": ["stream"],
                    "types": ["movie", "series"],
                }
            )

        return Response({"streams": self.streams})

    def close(self):
        self.closed = True


with TemporaryDirectory() as directory:
    services = Path(directory) / "services.json"
    services.write_text(
        json.dumps(
            {
                "services": [
                    {
                        "name": "AIOStreams",
                        "container": "aiostreams",
                        "url": "http://127.0.0.1:3500",
                    }
                ]
            }
        ),
        encoding="utf-8",
    )

    telemetry = StremioPlaybackTelemetry()
    sessions = []

    def session_factory(streams):
        def factory():
            session = Session(streams)
            sessions.append(session)
            return session

        return factory

    bridge = StremioAIOStreamsBridge(
        telemetry=telemetry,
        template_updates=Updates(),
        services_path=services,
        session_factory=session_factory(
            [
                {
                    "url": "https://media.invalid/signed/one",
                    "behaviorHints": {
                        "filename": "Example.One.mkv"
                    },
                }
            ]
        ),
    )

    manifest = bridge.fetch("manifest.json")
    manifest_document = json.loads(manifest.body)
    assert manifest.status_code == 200
    assert manifest_document["id"].endswith(".orion.stremio")
    assert manifest_document["name"].endswith(" via Orion")
    assert (
        "opaque/session+token"
        not in manifest.body.decode("utf-8")
    )
    assert sessions[-1].closed is True

    print("✓ Bridge manifest hides the saved AIOStreams credential")

    streams = bridge.fetch(
        "stream/movie/tt1234567.json",
        "bingeGroup=test",
    )
    assert streams.status_code == 200

    selection = telemetry.confirmed_selection()
    assert selection is None

    print(
        "✓ A single stream option is recorded but not yet "
        "confirmed as playing"
    )

    try:
        bridge.fetch("../../etc/passwd")
        raise AssertionError(
            "An unsafe bridge path was accepted"
        )
    except TemplateUpdateError:
        pass

    print("✓ Unsafe proxy paths fail closed")

    unlinked_bridge = StremioAIOStreamsBridge(
        telemetry=StremioPlaybackTelemetry(),
        template_updates=UnlinkedUpdates(),
        services_path=services,
        session_factory=session_factory([]),
    )

    try:
        unlinked_bridge.fetch("manifest.json")
        raise AssertionError(
            "An unlinked AIOStreams account was allowed to serve "
            "the Stremio bridge"
        )
    except TemplateUpdateError as error:
        assert "Relink AIOStreams" in str(error)

    print(
        "✓ An unlinked AIOStreams account fails closed rather than "
        "installing a broken bridge"
    )


# Multiple stream options leave no way to know which one Stremio's
# user actually picked without a real attach signal, so they must
# never be treated as a confirmed selection.
now = [100.0]
ambiguous_telemetry = StremioPlaybackTelemetry(
    clock=lambda: now[0]
)
ambiguous_telemetry.record_request(
    "movie",
    "tt1",
    [
        {"url": "https://media.invalid/a"},
        {"url": "https://media.invalid/b"},
    ],
)
now[0] += (
    StremioPlaybackTelemetry.DEBOUNCE_SECONDS + 1
)
assert ambiguous_telemetry.confirmed_selection() is None

print("✓ Ambiguous multi-option responses are never guessed at")

# A newer request for different content resets the debounce window,
# so quickly browsing several titles never fires a false confirmation.
now = [100.0]
browsing_telemetry = StremioPlaybackTelemetry(
    clock=lambda: now[0]
)
browsing_telemetry.record_request(
    "movie", "tt1", [{"url": "https://media.invalid/a"}]
)
now[0] += 3.0
browsing_telemetry.record_request(
    "movie", "tt2", [{"url": "https://media.invalid/b"}]
)
now[0] += (
    StremioPlaybackTelemetry.DEBOUNCE_SECONDS - 1
)
assert browsing_telemetry.confirmed_selection() is None

now[0] += 2.0
selection = browsing_telemetry.confirmed_selection()
assert selection is not None
assert selection["url"] == "https://media.invalid/b"

# The same confirmed selection is only ever surfaced once.
assert browsing_telemetry.confirmed_selection() is None

print(
    "✓ Only the most recent title is confirmed, once it has stayed "
    "current for the debounce window"
)

print()
print("✓ Stremio AIOStreams bridge test passed")
