"""Telegram surface primitives for h-ui (transport, access gate, live bubble, keyboard)."""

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
    COMMAND_DESCRIPTIONS,
    PAGE_SIZE,
    STICKY_AGENT_PREFIX,
    build_commands,
    build_keyboard,
    build_picker,
    compact_target_callback,
    format_alert,
    format_alerts,
    format_board,
    format_help,
    format_overview,
    format_status,
    format_usage,
    memory_choices,
    nonce,
    parse_command,
)
def __getattr__(name: str):
    if name == "TelegramSurface":
        from .surface import TelegramSurface

        return TelegramSurface
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

__all__ = [
    "ALLOWED_UPDATE_TYPES",
    "AccessGate",
    "AuthorizedUpdate",
    "BUTTON_LABELS",
    "CLI_LABELS",
    "COMMAND_DESCRIPTIONS",
    "EMPTY_MARKUP",
    "LiveBubble",
    "MAX_TOOL_LINES",
    "MAX_UNITS",
    "PAGE_SIZE",
    "STICKY_AGENT_PREFIX",
    "TELEGRAM_MAX_UTF16",
    "TelegramApi",
    "TelegramError",
    "TelegramSurface",
    "build_commands",
    "build_keyboard",
    "build_picker",
    "chunks",
    "compact_target_callback",
    "fit_head",
    "fit_tail",
    "format_alert",
    "format_alerts",
    "format_board",
    "format_help",
    "format_overview",
    "format_status",
    "format_usage",
    "memory_choices",
    "nonce",
    "parse_command",
    "poll",
    "route_update",
    "sanitize_utf8",
    "scrub_bot_token",
    "utf16_len",
]
