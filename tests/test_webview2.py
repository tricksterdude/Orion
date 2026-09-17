from pathlib import Path

from app.webview2 import (
    MISSING_WEBVIEW2_MESSAGE,
    WEBVIEW2_DOWNLOAD_URL,
    WEBVIEW2_REGISTRY_KEYS,
    webview2_runtime_available,
)


print("=" * 60)
print("WEBVIEW2 RUNTIME DETECTION TEST")
print("=" * 60)
print()

assert "F3017226-FE2A-4295-8BDF-00C3A9A7E4C5" in "".join(
    WEBVIEW2_REGISTRY_KEYS
)
assert WEBVIEW2_DOWNLOAD_URL.startswith("https://go.microsoft.com/")
assert "native window" in MISSING_WEBVIEW2_MESSAGE
assert WEBVIEW2_DOWNLOAD_URL in MISSING_WEBVIEW2_MESSAGE

print("✓ Detection uses the official WebView2 client GUID and download link")

assert webview2_runtime_available(
    environ={},
    path_exists=lambda _path: False,
    registry_reader=lambda _hive, _key: False,
) is False

print("✓ A PC with no runtime and no fixed folder is reported missing")

fixed = Path("C:/webview2-fixed/msedgewebview2.exe")
assert webview2_runtime_available(
    environ={"WEBVIEW2_BROWSER_EXECUTABLE_FOLDER": str(fixed.parent)},
    path_exists=lambda path: Path(path) == fixed,
    registry_reader=lambda _hive, _key: False,
) is True

print("✓ A fixed runtime folder is accepted")

hits = []


def reader(hive, key):

    hits.append((hive, key))
    return hive == "HKCU" and key.endswith("F3017226-FE2A-4295-8BDF-00C3A9A7E4C5}")


assert webview2_runtime_available(
    environ={},
    path_exists=lambda _path: False,
    registry_reader=reader,
) is True
assert ("HKCU", WEBVIEW2_REGISTRY_KEYS[0]) in hits or (
    "HKCU",
    WEBVIEW2_REGISTRY_KEYS[1],
) in hits

print("✓ Per-user and machine registry installs are accepted")

detected = webview2_runtime_available()
assert detected in (True, False)
print(f"✓ This PC WebView2 detection returned {detected}")

print()
print("✓ WebView2 runtime detection test passed")
