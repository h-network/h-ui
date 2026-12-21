"""Optional speech settings for the full Telegram client."""
from __future__ import annotations

import os
from pathlib import Path
from typing import Mapping

from h_ui.surfaces.telegram_fixed.config import FixedConfigError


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
