
"""Step 8: n8n integration with the Step 7 FastAPI service."""

import sys
from pathlib import Path

__version__ = "0.8.0"

_STEP7 = str(Path(__file__).resolve().parents[2] / "step7_fastapi")

if _STEP7 not in sys.path:
    sys.path.insert(0, _STEP7)
