
"""Voice Assistant API (Step 7).

Reuses the implementation from earlier project steps.
"""

import sys
from pathlib import Path

__version__ = "0.7.0"

_ROOT = Path(__file__).resolve().parents[2]

for _folder in (
    "step1_tts",
    "step2_stt",
    "step5_llm_voice_agent",
    "step6_better_stt_tts",
):
    _path = str(_ROOT / _folder)
    if _path not in sys.path:
        sys.path.insert(0, _path)
