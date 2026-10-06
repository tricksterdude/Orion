import hashlib
import re
import subprocess
import uuid
from pathlib import Path


print("=" * 60)
print("MSI PRODUCT CODE TEST")
print("=" * 60)
print()

root = Path(__file__).resolve().parents[1]
script = (root / "scripts" / "build-wix-installer.ps1").read_text(
    encoding="utf-8-sig"
)
UPGRADE_CODE = "484d1f5e-4ee7-49b8-9339-04d476406da5"
package = (root / "packaging" / "wix" / "Package.wxs").read_text(
    encoding="utf-8"
)
assert UPGRADE_CODE in package

# The build script derives the product code from the version. Pull out
# exactly that block and run it, so the test checks the real formula.
start = script.index('$upgradeCode = "')
end = script.index("$script:ProductCode = $parsedProductCode.ToString()")
block = script[start:end] + "$script:ProductCode = $parsedProductCode.ToString()"


def code_from_script(version):
    command = (
        f'$script:ProductVersion = "{version}"; '
        + block
        + "; Write-Output $script:ProductCode"
    )
    result = subprocess.run(
        ["powershell.exe", "-NoProfile", "-Command", command],
        capture_output=True,
        text=True,
        check=True,
    )
    return result.stdout.strip()


def code_reference(version):
    digest = hashlib.sha256(
        f"StreamGaffer MSI product|{UPGRADE_CODE}|{version}".encode("utf-8")
    ).digest()[:16]
    data = bytearray(digest)
    data[7] = (data[7] & 0x0F) | 0x50
    data[8] = (data[8] & 0x3F) | 0x80
    return str(uuid.UUID(bytes_le=bytes(data)))


versions = ["0.6.2", "0.7.0", "0.7.1", "0.8.0", "1.0.0"]
codes = {}

for version in versions:
    codes[version] = code_from_script(version)
    assert codes[version] == code_reference(version), version
    uuid.UUID(codes[version])

assert len(set(codes.values())) == len(versions)
assert codes["0.7.0"] == code_from_script("0.7.0")
print("✓ Every version gets its own product code, the same every time")

# The fixed code the 0.6.2 and first 0.7.0 trial builds shared, which made
# Windows refuse the upgrade, must never come back.
OLD_SHARED_CODE = "c802d884-3e29-4f5f-951f-5c5603f6644e"
assert all(code != OLD_SHARED_CODE for code in codes.values())
assert OLD_SHARED_CODE not in script
release = (root / "packaging" / "windows" / "release.json").read_text(
    encoding="utf-8"
)
assert OLD_SHARED_CODE not in release
assert not re.search(r'"product_code"', release)
print("✓ The old shared product code is gone from the build")

# The upgrade rule that depends on it is still in the package.
assert "<MajorUpgrade" in package
print("✓ The package still upgrades older versions of the same product")

print()
print("✓ MSI product code test passed")
