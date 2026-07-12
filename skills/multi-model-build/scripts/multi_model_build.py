#!/usr/bin/env python3
"""Entry point for the multi-model-build support CLI."""

import sys
from pathlib import Path

SCRIPT_DIR = Path(__file__).resolve().parent
if str(SCRIPT_DIR) not in sys.path:
    sys.path.insert(0, str(SCRIPT_DIR))

from mmb.cli import main  # noqa: E402


if __name__ == "__main__":
    sys.exit(main())
