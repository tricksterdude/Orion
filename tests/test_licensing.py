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
assert "ffprobe" in first_party
assert "third-party" in notice.lower()
assert "is an open-source" not in contributing

# ---- The revisions from the legal opinion of 3 October 2026 ------------
#
# Whitespace is folded so these do not depend on where lines happen to wrap.
licence_text = " ".join(first_party.split())
notice_text = " ".join(notice.split())
installer_text = " ".join(installer.split())

# UK spelling throughout the first-party terms; "License" survives only in
# the proper name of the GNU licence.
assert first_party.startswith("StreamGaffer Private Test Licence\n")
assert licence_text.count("License") == licence_text.count(
    "GNU Lesser General Public License"
)

# Clause 3: rights the law gives a lawful user cannot be signed away.
assert (
    "Nothing in this clause limits any right you have under applicable law "
    "that cannot lawfully be excluded or restricted by agreement"
    in licence_text
)
assert (
    "sections 50A, 50B and 50BA of the Copyright, Designs and Patents Act "
    "1988" in licence_text
)

# Clause 5: FFmpeg named, not owned, and its own licence left untouched.
assert "GNU Lesser General Public License version 3 or later" in licence_text
assert "Richard Nelson does not own them" in licence_text
assert (
    "nothing in this licence restricts any right you have under them"
    in licence_text
)

# Clause 11: Scots law, with the consumer carve-out.
assert "is governed by Scots law" in licence_text
assert "the Scottish courts have exclusive jurisdiction" in licence_text
assert (
    "If you are a consumer, nothing in this clause removes any protection"
    in licence_text
)

# All fourteen clauses of the lawyer's final licence (6 October 2026), each
# a numbered heading so none can be mistaken for a drafting note.
for heading in (
    "1. Ownership",
    "2. Limited private-testing permission",
    "3. Restrictions",
    "4. No commercial entitlement or support",
    "5. Third-party components",
    "6. Confidentiality",
    "7. Feedback",
    "8. No warranty",
    "9. Limitation of liability",
    "10. End of permission",
    "11. Governing law and jurisdiction",
    "12. Entire agreement",
    "13. Severability",
    "14. Reservation of rights",
):
    assert f"\n{heading}\n" in first_party, heading

# Clause 5.1: the licence names ffprobe and the LGPL.
assert (
    "including the FFmpeg ffprobe program and its libraries, which are "
    "licensed under the GNU Lesser General Public License version 3 or later"
    in licence_text
)
# Clauses 6 to 9: confidentiality, feedback, no warranty, liability.
assert '"Confidential Information" means non-public information' in licence_text
assert (
    "This clause does not apply to the third-party components or to the "
    "information in THIRD-PARTY-NOTICES.txt" in licence_text
)
assert "You are not required to give feedback." in licence_text
assert "perpetual, irrevocable, worldwide, royalty-free, non-exclusive licence" in licence_text
assert "is limited to GBP 100" in licence_text
assert "death or personal injury caused by negligence" in licence_text
# Clause 10 keeps 6, 7, 9 and 11 alive after permission ends.
assert (
    "Clauses 6 (Confidentiality), 7 (Feedback), 9 (Limitation of liability) "
    "and 11 (Governing law and jurisdiction) continue to apply" in licence_text
)
assert "Subject to clause 5 and to any written terms" in licence_text
assert (
    "Subject to clause 5, no rights are granted except those stated "
    "expressly in this licence." in licence_text
)
assert "Note -" not in first_party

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
assert "StreamGaffer Private Test Licence" in installer_text
assert "14. Reservation of rights" in installer_text
assert "11. Governing law and jurisdiction" in installer_text
assert "11. Reservation of rights" not in installer_text
assert "GBP 100" in installer_text

# The notice: FFprobe is now really bundled, and NirSoft is not.
assert (
    "FFmpeg and FFprobe are not licensed under the StreamGaffer Private "
    "Test Licence" in notice_text
)
assert "does not load these libraries itself" in notice_text
assert "[SOURCE ADDRESS TO BE INSERTED BEFORE RELEASE" in notice_text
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

print(
    "✓ The licence carries the legal opinion's revisions: statutory rights, "
    "named FFmpeg terms, Scots law, entire agreement, severability and a "
    "numbered reservation of rights"
)
print("✓ The notice says FFprobe is bundled and NirSoft's tools are not")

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

print("✓ StreamGaffer's first-party terms are proprietary private-test terms")
print("✓ Third-party projects are expressly kept under separate licences")
print("✓ Package builds collect dependency and CPython licence material")
print("✓ Licensing metadata and stale-payload build guards are present")
print()
print("✓ Proprietary licensing test passed")
