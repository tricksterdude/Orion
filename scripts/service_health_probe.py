"""Quick probe: print the health of the local media services.

Moved from the repository root on 2026-12-28 - a manual check, not part
of the regression suite (tests/test_health_manager.py covers HealthManager
properly). Run it from a StreamGaffer checkout:

    python scripts/service_health_probe.py
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app.health_manager import HealthManager  # noqa: E402

health = HealthManager()

print(health.check("http://localhost:8500"))
print(health.check("http://localhost:5076"))
print(health.check("http://localhost:3600"))
print(health.check("http://localhost:3500"))