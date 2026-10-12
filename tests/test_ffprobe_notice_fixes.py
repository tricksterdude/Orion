"""Corrections from the lawyer's supplemental opinion of 10 October 2026
(section 5) to the ffprobe notice, licence folders and build record."""

import json
import re
from pathlib import Path

ROOT = Path("packaging/ffprobe")
NOTICE = (ROOT / "THIRD-PARTY-NOTICES.txt").read_text(encoding="utf-8")
LICENCES = ROOT / "third-party-licenses"
BUNDLE = json.loads((ROOT / "bundle.json").read_text(encoding="utf-8"))


def licence(name):
    return (LICENCES / name / "LICENSE.txt").read_text(encoding="utf-8")


# (a) xz / liblzma is 0BSD, as xz's own licence file says.
assert "liblzma is under the BSD Zero Clause License (0BSD)" in licence("xz")
xz_line = next(
    line for line in NOTICE.splitlines() if line.strip().startswith("xz / liblzma")
)
assert "0BSD" in xz_line
assert "LGPL" not in xz_line and "Public domain" not in xz_line

print("✓ xz / liblzma is labelled 0BSD")

# (b) Only external encoder libraries are switched off.
flat = " ".join(NOTICE.split())
assert "all encoders" not in flat
assert "every external encoder library" in flat
assert "built-in encoders are still compiled in" in flat

configuration = BUNDLE["build_recipe"]["configuration"]
assert "--disable-encoders" not in configuration

print("✓ The notice no longer claims all encoders are switched off")

# (c) libgomp is not linked, so it is not named.
assert "libgomp" not in licence("gcc-runtime")
assert "libgomp" not in NOTICE
assert "gomp" not in configuration
assert "(libgcc)" in NOTICE

print("✓ The GCC runtime licence file and the notice agree: libgcc only")

# (d) The libiconv folder has a header like the others.
iconv = licence("libiconv")
head = iconv[:1200]
assert head.startswith("GNU libiconv 1.19")
assert "5e517e5bf0e1b4575ad431e81d7a4750fa2b284e" in head
assert "https://git.savannah.gnu.org/git/libiconv.git" in head
assert "Free Software Foundation" in head
assert "GNU LESSER GENERAL PUBLIC LICENSE" in iconv
assert iconv.count("GNU LESSER GENERAL PUBLIC LICENSE") >= 1

print("✓ The libiconv licence file has a version, holder and source header")

# (e) The build record's "configuration" is the single configure line.
assert "\n" not in configuration
assert configuration.startswith("--prefix=")
assert configuration.endswith("--extra-version=20261006")
assert "libavutil" not in configuration
assert "configuration:" not in configuration
assert "--enable-version3" in configuration
assert "--enable-gpl" not in configuration
assert "--enable-nonfree" not in configuration

print("✓ bundle.json holds one configure line, nothing pasted around it")

# The notice names the build record file the installer really carries.
assert "FFPROBE-BUNDLE.json" in NOTICE
fetch = Path("scripts/fetch-ffprobe.ps1").read_text(encoding="utf-8")
installer = Path("scripts/build-wix-installer.ps1").read_text(encoding="utf-8")
assert "FFPROBE-BUNDLE.json" in fetch and "FFPROBE-BUNDLE.json" in installer

print("✓ The build record is installed under the name the notice gives")

# (f) Each label in the notice table has a licence folder whose file agrees.
checks = {
    "dav1d": ("BSD 2-Clause", "Redistributions of source code must retain"),
    "libxml2": ("MIT", "Permission is hereby granted"),
    "zlib": ("Zlib", "This software is provided 'as-is'"),
    "winpthreads": ("MIT-style and BSD-style", "Permission is hereby granted"),
}
for folder, (label, marker) in checks.items():
    assert label in NOTICE, folder
    assert marker in licence(folder), folder

assert "ZPL" not in NOTICE
assert "Zope" not in licence("mingw-w64")

print("✓ Licence labels agree with each project's own licence file")

print()
print("✓ ffprobe notice fixes test passed")
