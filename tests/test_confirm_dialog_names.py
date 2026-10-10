"""A name with an apostrophe, quote or script text must reach the browser as
a safe JavaScript string in the Delete/Remove confirmation, never break the
handler or inject code."""

import re
from html import unescape
from pathlib import Path

from jinja2 import Environment

TEMPLATES = Path("app/api/templates")

# Same flask-style tojson (escapes ' < > &) the app's templates rely on.
from flask import Flask

app = Flask(__name__)


def server_name_filter(value):
    return str(value).capitalize()


env = app.jinja_env
env.filters["capitalised_name"] = server_name_filter

NAMES = [
    "Richard's Plex",
    'Say "hi"',
    "x');alert(1);//",
    "</script><b>",
    "Plain",
]

pattern = re.compile(r"onsubmit='return confirm\((.*?)\);'", re.S)

sites = {
    "operations.html": 2,
    "service.html": 1,
    "setup.html": 1,
}

for filename, expected in sites.items():
    source = (TEMPLATES / filename).read_text(encoding="utf-8")
    found = pattern.findall(source)
    assert len(found) >= expected, (filename, len(found))

    # No template may still put a name inside a hand-quoted JS string.
    assert "confirm('Delete {{" not in source, filename
    assert "confirm('Remove {{" not in source, filename

    for expression in found:
        if "tojson" not in expression:
            continue

        template = env.from_string(expression.strip())

        for name in NAMES:
            rendered = template.render(
                service={"name": name},
                optional={"name": name},
                connection={"label": name},
            )
            # The browser decodes the attribute value, then runs it.
            script = unescape(rendered)
            assert script.startswith('"') and script.endswith('"'), script
            # Only the one JS string literal: no raw quote that could end it.
            inner = script[1:-1]
            assert "'" not in inner, script
            assert '"' not in inner.replace('\\"', ""), script
            assert "<" not in inner and ">" not in inner, script

print("✓ Delete/Remove confirmations pass names through tojson, so an "
      "apostrophe, quote or script text cannot break or inject into the "
      "handler")
print()
print("✓ Confirm dialog names test passed")
