import json
import tomllib
from pathlib import Path

from app.jellyfin_controller import JellyfinController
from config.version import APP_NAME


print("=" * 60)
print("STREAMGAFFER PRODUCT BRANDING TEST")
print("=" * 60)
print()

root = Path(__file__).resolve().parents[1]

assert APP_NAME == "StreamGaffer"

settings = json.loads(
    (root / "config" / "settings.json").read_text(encoding="utf-8")
)
assert settings["application"] == "StreamGaffer"

with (root / "pyproject.toml").open("rb") as project_file:
    project = tomllib.load(project_file)

assert project["project"]["name"] == "streamgaffer"
scripts = project["project"]["scripts"]
assert scripts["streamgaffer"] == "main:main"
assert scripts["orion"] == "main:main"

assert JellyfinController.CLIENT_NAME == "StreamGaffer"
assert JellyfinController.DEVICE_NAME == "StreamGaffer"

for template in (root / "app" / "api" / "templates").glob("*.html"):
    for line in template.read_text(encoding="utf-8").splitlines():
        if "Orion" in line:
            assert "%LOCALAPPDATA%\\Orion\\tools\\" in line, (
                f"stale public branding in {template.name}: {line.strip()}"
            )

readme = (root / "README.md").read_text(encoding="utf-8")
assert readme.startswith("# StreamGaffer\n")
assert "Orion" not in readme

runtime_source = (root / "app" / "runtime.py").read_text(encoding="utf-8")
identity_source = (root / "app" / "product_identity.py").read_text(
    encoding="utf-8"
)
assert "class OrionRuntime" in runtime_source
assert "STREAMGAFFER_DOCKER_CLI" in identity_source
assert "ORION_DOCKER_CLI" in identity_source
assert "retain_legacy_appdata" in identity_source

print("✓ Dashboard and package metadata use StreamGaffer")
print("✓ Connected-player identity uses StreamGaffer")
print("✓ Legacy command and internal identifiers remain compatible")
print()
print("✓ StreamGaffer product branding test passed")
