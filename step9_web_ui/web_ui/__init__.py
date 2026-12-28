"""Step 9: web page + WebSocket on top of the step 8 API (which builds on step 7).

Nothing from the earlier steps is copied or edited; they are imported.
"""

import mimetypes
import sys
from pathlib import Path

__version__ = "0.9.0"

_STEP8 = str(Path(__file__).resolve().parents[2] / "step8_n8n")
if _STEP8 not in sys.path:
    sys.path.insert(0, _STEP8)

# Windows can map .js to text/plain, and browsers refuse such scripts as ES modules.
mimetypes.add_type("text/javascript", ".js")
mimetypes.add_type("text/javascript", ".mjs")
mimetypes.add_type("text/css", ".css")