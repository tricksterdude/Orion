from pathlib import Path

from app.api.server import OrionAPIServer


print("=" * 60)
print("SHARED DESIGN TOKENS TEST")
print("=" * 60)
print()

TEMPLATES_DIR = Path("app/api/templates")
# A file starting with "_" is a fragment included inside a page (it has no
# <head> of its own), not a page.
TEMPLATE_FILES = sorted(
    path
    for path in TEMPLATES_DIR.glob("*.html")
    if not path.name.startswith("_")
)

LINK_TAG = "href=\"{{ url_for('static', filename='css/design-tokens.css') }}\""

# The three pages that already had their own slightly different palette
# before the shared stylesheet existed keep that exact palette through a
# body class, so moving to a shared file changes nothing on screen.
DIVERGENT_PAGES = {
    "operations.html": "page-operations",
    "playback_history.html": "page-playback-history",
    "service.html": "page-service",
}

assert TEMPLATE_FILES, "No page templates were found."

for template in TEMPLATE_FILES:
    text = template.read_text(encoding="utf-8")

    assert LINK_TAG in text, (
        f"{template.name} does not link the shared design-tokens stylesheet."
    )

    # A page carrying its own ":root { ... }" block again is exactly the
    # duplication this shared file exists to prevent.
    assert ":root {" not in text, (
        f"{template.name} has its own colour tokens again; move them into "
        "app/api/static/css/design-tokens.css instead."
    )

    body_class = DIVERGENT_PAGES.get(template.name)

    if body_class is not None:
        assert f'<body class="{body_class}">' in text, (
            f"{template.name} lost the body class its historical palette "
            "depends on."
        )

print("✓ Every page links the shared stylesheet and has no colour tokens of its own")

app = OrionAPIServer().app
client = app.test_client()

stylesheet = client.get("/static/css/design-tokens.css")

assert stylesheet.status_code == 200
assert stylesheet.content_type.startswith("text/css")

stylesheet_text = stylesheet.get_data(as_text=True)

assert "@font-face" in stylesheet_text
assert "InterVariable.woff2" in stylesheet_text
assert "prefers-reduced-motion: reduce" in stylesheet_text

# The three divergent pages' exact historical hex values must still be
# present (as the shared file's own body-class overrides), not merged
# away into the common defaults.
for hex_value in (
    "#050b15",  # operations background
    "#101827",  # playback history panel
    "#101b30",  # service panel
):
    assert hex_value in stylesheet_text

print("✓ The shared stylesheet is served correctly and keeps every historical colour")

font = client.get("/static/fonts/inter/InterVariable.woff2")

assert font.status_code == 200
assert font.content_type == "font/woff2"
assert len(font.data) > 100_000

print("✓ The bundled Inter font file is served with the correct type")

license_path = Path("app/api/static/fonts/inter/LICENSE.txt")

assert license_path.is_file()
assert "SIL OPEN FONT LICENSE" in license_path.read_text(encoding="utf-8").upper()

print("✓ The bundled font's licence text is present")
print()
print("✓ Shared design tokens test passed")
