"""Optional speech settings for the full Telegram client."""
from __future__ import annotations

import os
from pathlib import Path
import sys
from typing import Mapping

from h_ui.surfaces.telegram_fixed.config import FixedConfigError

DEFAULT_VOICE_MAX_CHARS = 600
MIN_VOICE_MAX_CHARS = 1
MAX_VOICE_MAX_CHARS = 3000

_warned_invalid_max_chars = False


def load_voice_config(environ: Mapping[str, str] | None = None) -> tuple[str, str] | None:
    env = os.environ if environ is None else environ
    helper = env.get("TELEGRAM_VOICE_HELPER")
    directory = env.get("TELEGRAM_VOICE_DIR")
    if helper is None and directory is None:
        return None
    if not (helper and directory and helper.isprintable() and directory.isprintable()
            and Path(helper).is_absolute() and Path(directory).is_absolute()
            and Path(helper).is_file() and Path(directory).is_dir()):
        raise FixedConfigError("Set both TELEGRAM_VOICE_HELPER and TELEGRAM_VOICE_DIR to valid absolute paths.")
    return helper, directory


def load_voice_max_chars(environ: Mapping[str, str] | None = None) -> int:
    """Read `TELEGRAM_VOICE_MAX_CHARS` (decimal 1..3000, default 600).

    Invalid values warn once to stderr without echoing the value and fall back
    to 600. Used only by the `h-agent` Telegram client; ignored by the office
    client.
    """
    global _warned_invalid_max_chars
    env = os.environ if environ is None else environ
    raw = env.get("TELEGRAM_VOICE_MAX_CHARS")
    if raw is None:
        return DEFAULT_VOICE_MAX_CHARS
    if isinstance(raw, str) and 1 <= len(raw) <= 16 and raw.isascii() and raw.isdigit():
        value = int(raw)
        if MIN_VOICE_MAX_CHARS <= value <= MAX_VOICE_MAX_CHARS:
            return value
    if not _warned_invalid_max_chars:
        _warned_invalid_max_chars = True
        print(
            f"telegram: invalid TELEGRAM_VOICE_MAX_CHARS; using default {DEFAULT_VOICE_MAX_CHARS}.",
            file=sys.stderr,
        )
    return DEFAULT_VOICE_MAX_CHARS
