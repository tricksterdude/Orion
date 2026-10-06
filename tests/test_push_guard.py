import os
import sys
import tempfile
from pathlib import Path
from unittest import mock

from app import push_notifications
from app.push_notifications import (
    PushNotificationError,
    PushNotifier,
    _running_from_tests,
)


print("=" * 60)
print("PUSH GUARD TEST")
print("=" * 60)
print()

# This script lives in tests/, so it counts as a test run.
assert _running_from_tests() is True

# Found 6 October 2026: real phone notifications ("You watched The Matrix")
# were sent to Richard's phone by the test suite from a checkout that held
# his real registration. A notifier on the real saved settings must refuse to
# send, and must not even try the network.
with mock.patch.object(push_notifications.requests, "post") as post:
    notifier = PushNotifier()

    try:
        notifier.send("token", "StreamGaffer", "You watched The Matrix")
    except PushNotificationError as error:
        assert "not sent while tests run" in str(error)
    else:
        raise AssertionError("a real send went out from a test")

    assert post.call_count == 0

    # The things the app does with it all fail safely, as for any send error.
    try:
        notifier.broadcast("StreamGaffer", "Display didn't switch")
    except PushNotificationError:
        pass

    assert post.call_count == 0

print("✓ A notifier on the real settings refuses to send while tests run, "
      "and never reaches the network")

# A test that gives the notifier its own settings is not blocked by this
# guard (it still has to supply its own credentials and transport).
class OwnSettings:
    def get(self, key):
        return None

    def set(self, key, value):
        pass

own = PushNotifier(secure_settings=OwnSettings())
assert own._block_real_sends is False
print("✓ A notifier given its own settings is left alone")

# Not run from the tests folder: the real app is never blocked.
with mock.patch.object(sys, "argv", [str(Path("background.py").resolve())]):
    assert _running_from_tests() is False
    assert PushNotifier()._block_real_sends is False
print("✓ The real app, started from background.py, is never blocked")

# The explicit way round, for a deliberate live push test.
with mock.patch.dict(os.environ, {"STREAMGAFFER_ALLOW_PUSH_IN_TESTS": "1"}):
    assert _running_from_tests() is False
print("✓ A deliberate live push test can still be allowed")

print()
print("✓ Push guard test passed")
