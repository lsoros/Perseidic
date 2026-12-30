"""Render an exported episode album, as an HTML page by default.

Run after an episode writes an album JSON under the logging directory.
"""

from __future__ import annotations

import sys
from pathlib import Path

# Allow `python scripts/view_album.py` from the repo root without an editable install.
_REPO_ROOT = Path(__file__).resolve().parents[1]
_SRC = _REPO_ROOT / "src"
if str(_SRC) not in sys.path:
    sys.path.insert(0, str(_SRC))

from perseidic.viewers.cli import main

if __name__ == "__main__":
    sys.exit(main(default_repo_root=_REPO_ROOT))
