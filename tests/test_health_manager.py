from app.health_manager import HealthManager


print("=" * 60)
print("HEALTH MANAGER TEST")
print("=" * 60)
print()


class FakeResponse:

    def __init__(self, status_code=200):

        self.status_code = status_code


class RecordingRequests:

    def __init__(self, response=None, raise_error=None):

        self.calls = []
        self.response = response or FakeResponse(200)
        self.raise_error = raise_error

    def get(self, url, timeout=None):

        self.calls.append((url, timeout))

        if self.raise_error:
            raise self.raise_error

        return self.response


import app.health_manager as health_manager_module

original_requests = health_manager_module.requests

try:

    # --- Every device adapter already refuses a non-local address -
    # HealthManager.check() must too, without needing every caller to
    # remember to validate first. ---

    recording = RecordingRequests()
    health_manager_module.requests = recording
    manager = HealthManager()

    for public_url in (
        "http://example.com",
        "https://evil.example/admin",
        "http://8.8.8.8:80",
        "not a url at all",
        "",
        None,
    ):
        result = manager.check(public_url)
        assert result == {
            "healthy": False,
            "status_code": None,
            "response_time": None,
        }, public_url

    assert recording.calls == []

    print(
        "✓ A public or malformed URL is refused before any request is "
        "made, the same posture every device adapter already takes"
    )

    # --- A genuinely local address still works exactly as before ---

    recording = RecordingRequests(response=FakeResponse(200))
    health_manager_module.requests = recording

    result = manager.check("http://127.0.0.1:8096/health")

    assert result["healthy"] is True
    assert result["status_code"] == 200
    assert result["response_time"] is not None
    assert recording.calls == [("http://127.0.0.1:8096/health", 3)]

    print(
        "✓ A loopback address still makes the real request and reports "
        "healthy, unchanged from before"
    )

    recording = RecordingRequests(response=FakeResponse(500))
    health_manager_module.requests = recording

    result = manager.check("http://192.168.1.50:8989/ping")

    assert result["healthy"] is False
    assert result["status_code"] == 500

    print(
        "✓ A private LAN address still makes the real request and "
        "reports its actual status code, unchanged from before"
    )

    # --- A 401 means the service is genuinely up - only Plex's own
    # web root actually does this today (see ServiceStatus._health_url,
    # which already routes around it via /identity), but the health
    # check itself must not call a service "offline" just because it
    # answered "not without credentials". ---

    recording = RecordingRequests(response=FakeResponse(401))
    health_manager_module.requests = recording

    result = manager.check("http://192.168.1.50:32400")

    assert result["healthy"] is True
    assert result["status_code"] == 401

    print(
        "✓ A 401 response is treated as the service responding, not "
        "offline - a container that isn't running can't produce one"
    )

    recording = RecordingRequests(response=FakeResponse(403))
    health_manager_module.requests = recording

    result = manager.check("http://192.168.1.50:8080")

    assert result["healthy"] is False
    assert result["status_code"] == 403

    print(
        "✓ Every other 4xx, including 403, is still reported unhealthy "
        "- this only carves out 401 specifically, not the whole range"
    )

    # --- A real network failure against a local address still fails
    # closed the same way it always did ---

    class RequestException(Exception):
        pass

    health_manager_module.requests = RecordingRequests(
        raise_error=RequestException("connection refused")
    )
    health_manager_module.requests.RequestException = RequestException

    failing_manager = HealthManager()
    result = failing_manager.check("http://127.0.0.1:9999/down")

    assert result == {
        "healthy": False,
        "status_code": None,
        "response_time": None,
    }

    print(
        "✓ An unreachable local service still reports unhealthy rather "
        "than raising, unchanged from before"
    )

finally:

    health_manager_module.requests = original_requests

print()
print("✓ Health manager test passed")
