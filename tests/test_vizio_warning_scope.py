import re
import subprocess
import sys
import warnings
from pathlib import Path

import urllib3

from app.televisions.vizio import VizioSmartCastTelevision


print("=" * 60)
print("VIZIO CERTIFICATE WARNING SCOPE TEST")
print("=" * 60)
print()

root = Path(__file__).resolve().parents[1]
source = (root / "app" / "televisions" / "vizio.py").read_text(encoding="utf-8")

# The old module-level switch hid urllib3's insecure-request warning for the
# whole app. It must stay gone.
code_lines = [
    line for line in source.splitlines() if not line.lstrip().startswith("#")
]
assert not any("disable_warnings" in line for line in code_lines)
print("✓ Nothing in the Vizio adapter switches the warning off for the whole app")

# Importing the adapter must not change what warnings do anywhere else. Run in
# a fresh interpreter so nothing else in this test can mask it.
code = (
    "import warnings, urllib3\n"
    "from app.televisions import vizio\n"
    "with warnings.catch_warnings(record=True) as caught:\n"
    "    warnings.simplefilter('default')\n"
    "    warnings.warn('Unverified HTTPS request is being made to host "
    "\\'10.9.9.9\\'. x', urllib3.exceptions.InsecureRequestWarning)\n"
    "print(len(caught))\n"
)
result = subprocess.run(
    [sys.executable, "-c", code],
    cwd=root,
    capture_output=True,
    text=True,
    env={"PYTHONPATH": str(root), "SYSTEMROOT": "C:\\Windows"},
)
assert result.stdout.strip() == "1", result.stdout + result.stderr
print("✓ Importing the adapter leaves the warning working for other code")


def message(host):
    return (
        f"Unverified HTTPS request is being made to host '{host}'. "
        "Adding certificate verification is strongly advised."
    )


with warnings.catch_warnings(record=True) as caught:
    warnings.resetwarnings()
    VizioSmartCastTelevision("192.168.1.50")
    # Anything not covered by the TV's own rule is still reported.
    warnings.simplefilter(
        "always", urllib3.exceptions.InsecureRequestWarning, append=True
    )

    warnings.warn(message("192.168.1.50"), urllib3.exceptions.InsecureRequestWarning)
    warnings.warn(message("192.168.1.51"), urllib3.exceptions.InsecureRequestWarning)
    warnings.warn(message("example.com"), urllib3.exceptions.InsecureRequestWarning)
    # A host that merely starts like the TV's address is not the TV.
    warnings.warn(message("192.168.1.500"), urllib3.exceptions.InsecureRequestWarning)
    warnings.warn("something else", UserWarning)

hosts = [
    re.search(r"host '([^']+)'", str(item.message)).group(1)
    for item in caught
    if isinstance(item.message, urllib3.exceptions.InsecureRequestWarning)
]
assert hosts == ["192.168.1.51", "example.com", "192.168.1.500"], hosts
assert any(isinstance(item.message, UserWarning) for item in caught)
print(
    "✓ Only the television's own address is quiet: the same warning for any "
    "other address (even one that looks similar) still shows"
)

# Two adapters for the same TV (the app builds one per request) do not pile
# up filters.
with warnings.catch_warnings():
    warnings.resetwarnings()
    before = len(warnings.filters)
    VizioSmartCastTelevision("192.168.1.60")
    after_one = len(warnings.filters)
    for _ in range(20):
        VizioSmartCastTelevision("192.168.1.60")
    assert len(warnings.filters) == after_one == before + 1
print("✓ Building the adapter again for the same television adds no extra rules")

# Certificate checking is skipped for Vizio's own calls and nowhere else in
# this file.
assert source.count("verify=False") == 1
assert "ssl._create_unverified_context" not in source
print("✓ Within this file, only the Vizio request itself skips certificate checking")

print()
print("✓ Vizio certificate warning scope test passed")
