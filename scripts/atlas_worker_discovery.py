"""Compatibility wrapper for packaged repomind.worker_discovery."""
from __future__ import annotations

import sys
from pathlib import Path

_ROOT = str(Path(__file__).resolve().parents[1])
if _ROOT not in sys.path:
    sys.path.insert(0, _ROOT)

from repomind.worker_discovery import *  # noqa: E402, F403
from repomind.worker_discovery import main  # noqa: E402

if __name__ == "__main__":
    raise SystemExit(main())
