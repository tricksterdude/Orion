import json
import os
import subprocess
from pathlib import Path


print("=" * 60)
print("WINDOWS RELEASE PAYLOAD TEST")
print("=" * 60)
print()

root = Path(__file__).resolve().parents[1]
builder = root / "scripts" / "build-windows-release.ps1"
definition_path = root / "packaging" / "windows" / "release.json"
lock_path = root / "packaging" / "windows" / "requirements.lock"
tray_path = root / "scripts" / "orion-tray.ps1"

assert builder.is_file()
assert definition_path.is_file()
assert lock_path.is_file()

definition = json.loads(definition_path.read_text(encoding="utf-8"))
assert definition == {
    "schema": 1,
    "distribution": "internal-only",
    "architecture": "x64",
    "python": {
        "version": "3.12.10",
        "url": (
            "https://www.python.org/ftp/python/3.12.10/"
            "python-3.12.10-embed-amd64.zip"
        ),
        "sha256": (
            "4acbed6dd1c744b0376e3b1cf57ce906"
            "f9dc9e95e68824584c8099a63025a3c3"
        ),
        "license_url": (
            "https://raw.githubusercontent.com/python/cpython/v3.12.10/LICENSE"
        ),
        "license_sha256": (
            "3b2f81fe21d181c499c59a256c8e1968"
            "455d6689d269aa85373bfb6af41da3bf"
        ),
    },
}

lock = lock_path.read_text(encoding="utf-8")
for dependency in (
    "Flask==",
    "psutil==",
    "requests==",
    "websocket-client==",
):
    assert dependency in lock
assert lock.count("--hash=sha256:") == 14
assert ">=" not in lock

source = builder.read_text(encoding="utf-8-sig")
assert "git -C $script:ProjectRoot ls-files" in source
assert '"^data/(?!media_profile\\.json$)"' in source
assert '"^logs/"' in source
assert '"^config/local\\.json$"' in source
assert "source_dirty = $Dirty" in source
assert 'distribution = "internal-only"' in source
assert 'license = "proprietary-private-test"' in source
assert 'license_file = "LICENSE"' in source
assert 'third_party_notice = "THIRD-PARTY-NOTICES.txt"' in source
assert "Assert-FirstPartyLicensePolicy" in source
assert "Add-ThirdPartyLicenseMaterial" in source
assert "signed = $false" in source
assert "New-DeterministicArchive" in source
assert '"SHA256SUMS.txt"' in source
assert '-Directory -Filter "tests" -Recurse' in source
assert '"stage\\StreamGaffer"' in source
assert 'product = "StreamGaffer"' in source
assert '"StreamGaffer/" + $relative' in source
assert '"StreamGaffer-$version-windows-x64-internal.zip"' in source
assert "STREAMGAFFER INTERNAL PREVIEW" in source

tray = tray_path.read_text(encoding="utf-8-sig")
assert '"runtime\\pythonw.exe"' in tray
assert '".venv\\Scripts\\pythonw.exe"' in tray
assert tray.index('"runtime\\pythonw.exe"') < tray.index(
    '".venv\\Scripts\\pythonw.exe"'
)

def verify_source_only_payload():
    output = root / "build" / "test-windows-release"
    result = subprocess.run(
        [
            "powershell.exe",
            "-NoProfile",
            "-ExecutionPolicy",
            "Bypass",
            "-File",
            str(builder),
            "-OutputDirectory",
            str(output),
            "-SourceOnly",
            "-AllowDirty",
        ],
        cwd=root,
        check=False,
        capture_output=True,
        text=True,
        encoding="utf-8-sig",
        env={**os.environ, "PYTHONUTF8": "1"},
    )
    assert result.returncode == 0, result.stdout + result.stderr

    stage = output / "stage" / "StreamGaffer"
    assert (stage / "app" / "runtime.py").is_file()
    assert (stage / "assets" / "orion.ico").is_file()
    assert (stage / "data" / "media_profile.json").is_file()
    assert (stage / "INTERNAL-PREVIEW.txt").is_file()
    assert (stage / "LICENSE").is_file()
    assert (stage / "THIRD-PARTY-NOTICES.txt").is_file()
    assert not (stage / "tests").exists()
    assert not (stage / "docs").exists()
    assert not (stage / "config" / "local.json").exists()
    assert not (stage / "data" / "profile").exists()
    assert not (stage / "logs").exists()
    assert not (stage / "runtime").exists()

    manifest = json.loads(
        (stage / "release-manifest.json").read_text(encoding="utf-8")
    )
    status = subprocess.run(
        ["git", "-C", str(root), "status", "--porcelain"],
        check=True,
        capture_output=True,
        text=True,
    )
    expected_dirty = bool(status.stdout.strip())
    assert manifest["product"] == "StreamGaffer"
    assert manifest["distribution"] == "internal-only"
    assert manifest["license"] == "proprietary-private-test"
    assert manifest["license_file"] == "LICENSE"
    assert manifest["third_party_notice"] == "THIRD-PARTY-NOTICES.txt"
    assert manifest["signed"] is False
    assert manifest["source_dirty"] is expected_dirty
    assert len(manifest["source_commit"]) == 40
    assert "StreamGaffer internal Windows release payload prepared" in result.stdout

    preview_notice = (stage / "INTERNAL-PREVIEW.txt").read_text(encoding="utf-8")
    assert preview_notice.startswith("STREAMGAFFER INTERNAL PREVIEW")


verify_source_only_payload()

print("✓ Release inputs and dependencies are versioned and hash-pinned")
print("✓ Payload is built from a privacy-safe tracked-file allowlist")
print("✓ Internal previews are explicitly unsigned and non-distributable")
print("✓ Packaged runtime is preferred without breaking source installs")
print()
print("✓ Windows release payload test passed")
