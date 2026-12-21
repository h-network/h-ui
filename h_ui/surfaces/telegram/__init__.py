"""Telegram surface primitives and lazy `TelegramSurface` export for `h-ui`.

Lazy PEP 562 `__getattr__` keeps `h_ui.core` out of `sys.modules` when
`h_ui.surfaces.telegram_fixed` imports transport/access/bubble/keyboard helpers.
"""
from __future__ import annotations

from .access import AccessGate, AuthorizedUpdate, route_update
from .api import (
    ALLOWED_UPDATE_TYPES,
    TELEGRAM_MAX_UTF16,
    TelegramApi,
    TelegramError,
    chunks,
    fit_head,
    fit_tail,
    poll,
    sanitize_utf8,
    scrub_bot_token,
    utf16_len,
)
from .bubble import EMPTY_MARKUP, MAX_TOOL_LINES, MAX_UNITS, LiveBubble
from .keyboard import (
    BUTTON_LABELS,
    CLI_LABELS,
    PAGE_SIZE,
    build_commands,
    build_keyboard,
    build_picker,
    format_help,
    format_history,
    format_settings,
    format_status,
    format_usage,
    memory_choices,
    nonce,
    parse_command,
    parse_input,
)

__all__ = [
    "ALLOWED_UPDATE_TYPES",
    "AccessGate",
    "AuthorizedUpdate",
    "BUTTON_LABELS",
    "CLI_LABELS",
    "EMPTY_MARKUP",
    "LiveBubble",
    "MAX_TOOL_LINES",
    "MAX_UNITS",
    "PAGE_SIZE",
    "TELEGRAM_MAX_UTF16",
    "TelegramApi",
    "TelegramError",
    "TelegramSurface",
    "build_commands",
    "build_keyboard",
    "build_picker",
    "chunks",
    "fit_head",
    "fit_tail",
    "format_help",
    "format_history",
    "format_settings",
    "format_status",
    "format_usage",
    "memory_choices",
    "nonce",
    "parse_command",
    "parse_input",
    "poll",
    "route_update",
    "sanitize_utf8",
    "scrub_bot_token",
    "utf16_len",
]


def __getattr__(name: str):
    if name == "TelegramSurface":
        from .surface import TelegramSurface

        return TelegramSurface
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")
