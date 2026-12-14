import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
for sub in ("detector", "notifier", "agent", "offline"):
    sys.path.insert(0, str(ROOT / sub))
