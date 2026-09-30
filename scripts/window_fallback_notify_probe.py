"""Manual probe: fire the real "window fell back to the browser" push
notification against a real, already-running StreamGaffer instance.

Not an automated test - StreamGaffer must already be running on this
PC (the normal tray-managed instance), with a phone already paired via
the mobile app so a push token is registered. Posts to the same
loopback-only route the desktop window's own helper process calls when
WebView2 is missing, the dashboard doesn't answer in time, or
pywebview itself fails - so a successful run here proves the push
actually reaches the phone, without needing to break WebView2 or the
dashboard for real to trigger it.
"""

import json
import urllib.error
import urllib.request

from app.product_identity import dashboard_url


url = dashboard_url().rstrip("/") + "/window/fallback-notify"

print("=" * 60)
print("WINDOW FALLBACK PUSH NOTIFICATION PROBE")
print("=" * 60)
print()
print("Posting to:", url)
print()

try:
    with urllib.request.urlopen(
        urllib.request.Request(url, data=b"", method="POST"),
        timeout=10,
    ) as response:
        body = json.loads(response.read().decode("utf-8"))
except urllib.error.HTTPError as error:
    print(f"StreamGaffer refused the request: HTTP {error.code}")
    print(error.read().decode("utf-8", errors="ignore"))
    raise SystemExit(1)
except urllib.error.URLError as error:
    raise SystemExit(
        "Could not reach StreamGaffer at "
        f"{url} - is it running? ({error})"
    )

print("Response:", body)
print()

if body.get("acknowledged"):
    print(
        "Request acknowledged. If a phone is paired with a push token "
        "registered, and the 'window_fallback' notification preference "
        "is on (the default), a real push should now have arrived on "
        "the phone reading:"
    )
    print(
        '  "StreamGaffer opened in your browser instead of its usual '
        'window - the native window couldn\'t start."'
    )
    print()
    print("Check the phone now to confirm.")
else:
    print("Unexpected response - check StreamGaffer's own logs.")
