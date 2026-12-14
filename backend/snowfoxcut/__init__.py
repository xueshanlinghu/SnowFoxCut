"""SnowFoxCut application metadata."""

import re
from pathlib import Path

PACKAGE_DIR = Path(__file__).resolve().parent
PROJECT_ROOT = PACKAGE_DIR.parents[1]
__version__ = (PROJECT_ROOT / "VERSION").read_text(encoding="ascii").strip()
if not re.fullmatch(r"(?:0|[1-9][0-9]*)(?:\.(?:0|[1-9][0-9]*)){2}", __version__):
    raise ValueError("VERSION must contain a three-part version (major.minor.patch)")
