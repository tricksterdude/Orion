import re
from pathlib import Path


print("=" * 60)
print("STATIC FILES AND PAGE SCRIPT TEST")
print("=" * 60)
print()

root = Path(__file__).resolve().parents[1]
templates = root / "app" / "api" / "templates"
static = root / "app" / "api" / "static"

# Every file a page asks Flask's static route for must exist, because the
# installer ships whatever is in that folder and nothing else.
static_reference = re.compile(
    r"url_for\(\s*['\"]static['\"]\s*,\s*filename\s*=\s*['\"]([^'\"]+)['\"]"
)
referenced = set()

for page in templates.glob("*.html"):
    for name in static_reference.findall(page.read_text(encoding="utf-8")):
        referenced.add(name)
        assert (static / name).is_file(), f"{page.name} needs static/{name}"

assert "css/design-tokens.css" in referenced
assert "js/collapsible-toggle.js" in referenced

# Files a stylesheet pulls in (the fonts) must exist too.
css_reference = re.compile(r"url\(\s*['\"]?([^'\")]+)['\"]?\s*\)")

for sheet in static.rglob("*.css"):
    for target in css_reference.findall(sheet.read_text(encoding="utf-8")):
        if target.startswith(("data:", "http:", "https:", "#")):
            continue

        resolved = (sheet.parent / target.split("?")[0].split("#")[0]).resolve()
        assert resolved.is_file(), f"{sheet.name} needs {target}"

# The build script must ship the whole folder and check that it did.
nuitka = (root / "scripts" / "build-nuitka-standalone.ps1").read_text(
    encoding="utf-8-sig"
)
assert "--include-data-dir=app/api/static=app/api/static" in nuitka
assert "Assert-DataFoldersShipped" in nuitka

# Diagnostics page: the Restart button is a plain button, not in a form. The
# script that adds the "Fixing..." wording to the form buttons used to call
# button.closest('form') on every .fix-button, which is null for Restart and
# stopped the whole script before the Restart handler was attached.
diagnostics = (templates / "diagnostics.html").read_text(encoding="utf-8")

assert "querySelectorAll('.fix-button')" not in diagnostics
assert "querySelectorAll('form .fix-button')" in diagnostics
assert "querySelectorAll('.restart-button')" in diagnostics
assert diagnostics.index("form .fix-button") < diagnostics.index(".restart-button')")

restart_button = re.search(
    r'<button[^>]*restart-button[^>]*>', diagnostics
)
assert restart_button is not None

form_blocks = re.findall(r"<form\b.*?</form>", diagnostics, flags=re.S)
assert all("restart-button" not in block for block in form_blocks)

print("PASS")
