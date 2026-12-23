"""Proof-of-concept Telegram surface for an `h-mesh` office (`h_ui.surfaces.telegram_office`).

Importing this package has zero side effects (`python3 -I` safe).
"""
from __future__ import annotations

__all__ = [
    "OfficeConfig",
    "OfficeConfigError",
    "OfficeTelegramSurface",
    "PollerLease",
    "PollerLeaseError",
    "load_office_config",
]


def __getattr__(name: str):
    if name in ("OfficeConfig", "OfficeConfigError", "load_office_config"):
        from . import config

        return getattr(config, name)
    if name in ("PollerLease", "PollerLeaseError"):
        from . import lease

        return getattr(lease, name)
    if name == "OfficeTelegramSurface":
        from .surface import OfficeTelegramSurface

        return OfficeTelegramSurface
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
