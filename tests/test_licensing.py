import json
import subprocess
import sys
import tempfile
from pathlib import Path


print("=" * 60)
print("GPL-3.0 LICENSING TEST")
print("=" * 60)
print()

root = Path(__file__).resolve().parents[1]
first_party = (root / "LICENSE").read_text(encoding="utf-8")
installer = (root / "packaging" / "wix" / "License.rtf").read_text(
    encoding="utf-8"
)
notice = (root / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
contributing = (root / "CONTRIBUTING.md").read_text(encoding="utf-8")
readme = (root / "README.md").read_text(encoding="utf-8")

# The licence file is the verbatim GNU General Public License version 3
# with the standard closing notice naming the copyright holder.
assert "GNU GENERAL PUBLIC LICENSE" in first_party
assert "Version 3, 29 June 2007" in first_party
assert "Copyright (C) 2026 Richard Nelson" in first_party
assert "redistribute it and/or modify" in first_party
assert "<https://www.gnu.org/licenses/>" in first_party

# Nothing from the old private-testing terms survives in any first-party
# text. "proprietary" is checked everywhere except LICENSE and the
# installer licence, because the GPL's own text uses that word.
for text in (first_party, installer, notice, contributing, readme):
    assert "private test" not in text.lower()
    assert "private-test" not in text.lower()
    assert "All rights reserved" not in text
    assert "MIT License" not in text
    assert "Permission is hereby granted, free of charge" not in text
for text in (notice, contributing, readme):
    assert "proprietary" not in text.lower()

# ---- The move to GPL-3.0 (28 December 2026) ------------------------------
#
# Whitespace is folded so these do not depend on where lines happen to wrap.
licence_text = " ".join(first_party.split())
notice_text = " ".join(notice.split())
installer_text = " ".join(installer.split())
contributing_text = " ".join(contributing.split())

# The project describes itself as free and open source under GPL-3.0.
assert "GNU General Public License version 3" in contributing_text
assert "free and open source" in contributing_text
assert "GNU General Public License" in readme
assert "Richard Nelson" in readme

# The installer shows the whole licence, so a tester accepts exactly what
# is in LICENSE and the clause numbers cannot drift apart. Strip the RTF
# markup and compare the words.
rtf_words = (
    installer.replace(r"{\rtf1\ansi\deff0", "")
    .replace(r"{\fonttbl{\f0 Calibri;}}", "")
    .replace(r"\f0\fs22", "")
    .replace(r"\b0\par", " ")
    .replace(r"\par", " ")
    .replace(r"\b ", "")
    .replace("\\{", "{")
    .replace("\\}", "}")
    .replace("\\\\", "\\")
)
# List bullets are drawn as a leading "- " in both; compare the words only.
folded_licence = [word for word in first_party.split() if word != "-"]
folded_installer = [
    word for word in rtf_words.rstrip("} \r\n").split() if word != "-"
]
assert folded_installer == folded_licence
assert "GNU GENERAL PUBLIC LICENSE" in installer_text
assert "Copyright (C) 2026 Richard Nelson" in installer_text

# The notice: FFprobe is now really bundled, and NirSoft is not.
assert (
    "FFmpeg and FFprobe are not licensed under the GNU General Public "
    "License version 3" in notice_text
)
assert "does not load these libraries itself" in notice_text
# The source address is the real, published release page, and it matches the
# release the bundle record names (the same check test_community_installer.py
# makes for the ffprobe folder's own notice).
assert "[SOURCE ADDRESS" not in notice_text
ffprobe_definition = json.loads(
    (root / "packaging" / "ffprobe" / "bundle.json").read_text(encoding="utf-8")
)
assert ffprobe_definition["provider"]["release_url"] in notice_text
assert "fetched verbatim" not in notice_text
# StreamGaffer's own third-party components are described separately from
# the FFmpeg bundle, and the generated list says so.
assert "StreamGaffer's own third-party components" in notice_text
assert "Microsoft Visual C++ runtime" in notice_text
assert "FFPROBE-BUNDLE.json" in notice_text
assert "If a future StreamGaffer package includes" not in notice_text
assert (
    "SoundVolumeView and SoundVolumeCommandLine, which are separate "
    "freeware programs by NirSoft. They are not included with StreamGaffer."
    in notice_text
)
assert "not affiliated with or endorsed by NirSoft" in notice_text

print("✓ The licence file is the verbatim GPL-3.0 and names the copyright holder")
print("✓ The installer shows exactly the same licence words as LICENSE")
print("✓ The notice says FFprobe is bundled and NirSoft's tools are not")

pyproject = (root / "pyproject.toml").read_text(encoding="utf-8")
assert 'license = "GPL-3.0-or-later"' in pyproject

wix_builder = (root / "scripts" / "build-wix-installer.ps1").read_text(
    encoding="utf-8-sig"
)
assert 'distribution = "private-test-unsigned"' in wix_builder
assert 'license = "GPL-3.0-or-later"' in wix_builder
assert "source_dirty = $sourceDirty" in wix_builder
assert "Assert-LicensePolicyInDist" in wix_builder

release_builder = (root / "scripts" / "build-windows-release.ps1").read_text(
    encoding="utf-8-sig"
)
assert 'distribution = "internal-only"' in release_builder
assert 'license = "GPL-3.0-or-later"' in release_builder
assert "Assert-FirstPartyLicensePolicy" in release_builder

nuitka_builder = (root / "scripts" / "build-nuitka-standalone.ps1").read_text(
    encoding="utf-8-sig"
)
assert "Assert-FirstPartyLicensePolicy" in nuitka_builder
assert "GPL-3.0" in nuitka_builder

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
    assert (
        "STREAMGAFFER'S OWN THIRD-PARTY COMPONENTS (PACKAGED INVENTORY)"
        in generated_notice
    )
    # The components that come with the Python runtime get their own
    # licence file (OpenSSL, libffi, expat, libmpdec, zlib, bzip2, xz).
    assert "Components bundled with the Python runtime" in generated_notice
    bundled_licence = (
        output / "THIRD-PARTY-LICENSES" / "Python-3.12.10-bundled" / "LICENSE.txt"
    )
    assert bundled_licence.is_file()
    assert "OpenSSL" in bundled_licence.read_text(encoding="utf-8")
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

print("✓ StreamGaffer's first-party terms are GPL-3.0")
print("✓ Third-party projects are expressly kept under separate licences")
print("✓ Package builds collect dependency and CPython licence material")
print("✓ Licensing metadata and stale-payload build guards are present")
print()
print("✓ GPL-3.0 licensing test passed")
