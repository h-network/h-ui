"""Entry point: `python3 -I -u -m h_ui.surfaces.telegram_office`."""
from __future__ import annotations

import sys

from .runner import main

if __name__ == "__main__":
    sys.exit(main())
