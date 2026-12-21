"""Env-only Telegram office surface (`python3 -I -u -m h_ui.surfaces.telegram_office`).

Importing this package has zero side effects (no env reads, no sockets, no threads).
"""

from .config import OfficeConfig, load_office_config
from .runner import main, run_office, wait_for_backend

__all__ = [
    "OfficeConfig",
    "load_office_config",
    "main",
    "run_office",
    "wait_for_backend",
]
