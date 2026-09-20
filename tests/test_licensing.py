import json
import subprocess
import sys
import tempfile
from pathlib import Path


print("=" * 60)
print("PROPRIETARY LICENSING TEST")
print("=" * 60)
print()

root = Path(__file__).resolve().parents[1]
first_party = (root / "LICENSE").read_text(encoding="utf-8")
installer = (root / "packaging" / "wix" / "License.rtf").read_text(
    encoding="utf-8"
)
notice = (root / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
contributing = (root / "CONTRIBUTING.md").read_text(encoding="utf-8")

for text in (first_party, installer):
    assert "All rights reserved" in text
    assert "private test" in text.lower() or "private-test" in text.lower()
    assert "MIT License" not in text
    assert "Permission is hereby granted, free of charge" not in text

assert "proprietary" in first_party.lower()
assert "redistribute" in first_party
assert "FFmpeg" in first_party
assert "FFprobe" in first_party
assert "third-party" in notice.lower()
assert "Neither project is licensed under the StreamGaffer Private Test License" in notice
assert "is an open-source" not in contributing

pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
assert 'license = { file = "LICENSE" }' in pyproject

wix_builder = (root / "scripts" / "build-wix-installer.ps1").read_text(
    encoding="utf-8-sig"
)
assert 'distribution = "private-test-unsigned"' in wix_builder
assert 'license = "proprietary-private-test"' in wix_builder
assert "source_dirty = $sourceDirty" in wix_builder
assert "Assert-LicensePolicyInDist" in wix_builder

collector = root / "scripts" / "collect_third_party_licenses.py"
with tempfile.TemporaryDirectory() as temporary:
    workspace = Path(temporary)
    site_packages = workspace / "site-packages"
    metadata = site_packages / "Example_Dep-1.2.3.dist-info"
    licences = metadata / "licenses"
    licences.mkdir(parents=True)
    (metadata / "METADATA").write_text(
        "Metadata-Version: 2.4\n"
        "Name: Example-Dep\n"
        "Version: 1.2.3\n"
        "License-Expression: BSD-3-Clause\n",
        encoding="utf-8",
    )
    (metadata / "RECORD").write_text(
        "Example_Dep-1.2.3.dist-info/METADATA,,\n"
        "Example_Dep-1.2.3.dist-info/licenses/LICENSE.txt,,\n",
        encoding="utf-8",
    )
    (licences / "LICENSE.txt").write_text(
        "Example dependency licence text\n", encoding="utf-8"
    )
    requirements = workspace / "requirements.txt"
    requirements.write_text("Example-Dep>=1\n", encoding="utf-8")
    python_license = workspace / "PYTHON-LICENSE.txt"
    python_license.write_text("Python licence text\n", encoding="utf-8")
    output = workspace / "payload"
    output.mkdir()

    subprocess.run(
        [
            sys.executable,
            str(collector),
            "--site-packages",
            str(site_packages),
            "--requirements",
            str(requirements),
            "--notice-template",
            str(root / "THIRD-PARTY-NOTICES.txt"),
            "--python-license",
            str(python_license),
            "--python-version",
            "3.12.10",
            "--fallback-root",
            str(root / "packaging" / "third-party"),
            "--output-root",
            str(output),
        ],
        check=True,
    )
    generated_notice = (output / "THIRD-PARTY-NOTICES.txt").read_text(
        encoding="utf-8"
    )
    assert "Example-Dep 1.2.3 — BSD-3-Clause" in generated_notice
    copied = (
        output
        / "THIRD-PARTY-LICENSES"
        / "Example-Dep-1.2.3"
        / "licenses"
        / "LICENSE.txt"
    )
    assert copied.read_text(encoding="utf-8") == "Example dependency licence text\n"
    assert (
        output
        / "THIRD-PARTY-LICENSES"
        / "Python-3.12.10"
        / "LICENSE.txt"
    ).is_file()

release_definition = json.loads(
    (root / "packaging" / "windows" / "release.json").read_text(encoding="utf-8")
)
assert release_definition["python"]["license_url"].endswith("/v3.12.10/LICENSE")
assert len(release_definition["python"]["license_sha256"]) == 64
proxy_fallback = root / "packaging" / "third-party" / "proxy_tools-0.1.0"
assert (proxy_fallback / "LICENSE.txt").is_file()
assert "70b751e" in (proxy_fallback / "SOURCE.txt").read_text(encoding="utf-8")

print("✓ StreamGaffer's first-party terms are proprietary private-test terms")
print("✓ Third-party projects are expressly kept under separate licences")
print("✓ Package builds collect dependency and CPython licence material")
print("✓ Licensing metadata and stale-payload build guards are present")
print()
print("✓ Proprietary licensing test passed")
