"""Narrow standalone fixed-session Telegram surface (`python3 -s -m h_ui.surfaces.telegram_fixed`).

Importing this package has zero side effects (no env reads, no sockets, no threads).
"""

from .adapter import (
    CancelSignal,
    FixedAgentClient,
    FixedBackendError,
    FixedCapabilities,
    StreamItem,
    SubmitOutcome,
    TerminalOutcome,
)
from .config import FixedConfig, FixedConfigError, load_fixed_config
from .state import FixedStateStore, state_file_path
from .surface import (
    BUSY_TEXT,
    FIXED_COMMANDS,
    START_FAILED_TEXT,
    UNCERTAIN_TEXT,
    UNSUPPORTED_CMD_TEXT,
    FixedTelegramSurface,
)

__all__ = [
    "BUSY_TEXT",
    "CancelSignal",
    "FIXED_COMMANDS",
    "FixedAgentClient",
    "FixedBackendError",
    "FixedCapabilities",
    "FixedConfig",
    "FixedConfigError",
    "FixedStateStore",
    "FixedTelegramSurface",
    "START_FAILED_TEXT",
    "StreamItem",
    "SubmitOutcome",
    "TerminalOutcome",
    "UNCERTAIN_TEXT",
    "UNSUPPORTED_CMD_TEXT",
    "load_fixed_config",
    "state_file_path",
]
