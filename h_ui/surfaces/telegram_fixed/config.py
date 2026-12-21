"""Environment configuration for the narrow fixed-session standalone Telegram PoC."""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from typing import Mapping
from urllib.parse import urlsplit

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_BOT_TOKEN_RE = re.compile(r"^[0-9]{1,20}:[A-Za-z0-9_-]{8,128}$")
_POS_CHAT_ID_RE = re.compile(r"^[1-9][0-9]{0,19}$")


class FixedConfigError(ValueError):
    """Raised when fixed-session environment configuration is missing or invalid."""


@dataclass(frozen=True)
class FixedConfig:
    backend_url: str
    backend_token: str = field(repr=False)
    telegram_bot_token: str = field(repr=False)
    allowed_chat_id: int
    telegram_api_base: str | None = None
    state_dir: Path | None = None


def _loopback_http_url(raw: str, name: str) -> str:
    value = raw.strip()
    if not value or any(ch.isspace() or ord(ch) < 32 for ch in value):
        raise FixedConfigError(f"{name} must be a loopback http:// URL.")
    parsed = urlsplit(value)
    if (
        parsed.scheme != "http"
        or parsed.hostname not in _LOOPBACK_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.query
        or parsed.fragment
    ):
        raise FixedConfigError(f"{name} must be a loopback http:// URL without credentials, query, or fragment.")
    try:
        port = parsed.port
    except ValueError:
        raise FixedConfigError(f"{name} has an invalid port.") from None
    if port is not None and not (1 <= port <= 65535):
        raise FixedConfigError(f"{name} has an invalid port.")
    return value.rstrip("/")


def _token(raw: str | None, name: str) -> str:
    if not isinstance(raw, str):
        raise FixedConfigError(f"Missing required environment variable: {name}.")
    value = raw.strip()
    if not value or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise FixedConfigError(f"Invalid {name}.")
    return value


def load_fixed_config(environ: Mapping[str, str] | None = None) -> FixedConfig:
    """Load and validate environment settings for `h_ui.surfaces.telegram_fixed`."""
    env = os.environ if environ is None else environ

    raw_backend = env.get("BACKEND_URL")
    if not isinstance(raw_backend, str) or not raw_backend.strip():
        raise FixedConfigError("Missing required environment variable: BACKEND_URL.")
    backend_url = _loopback_http_url(raw_backend, "BACKEND_URL")

    backend_token = _token(env.get("BACKEND_TOKEN"), "BACKEND_TOKEN")

    bot_token = _token(env.get("TELEGRAM_BOT_TOKEN"), "TELEGRAM_BOT_TOKEN")
    if not _BOT_TOKEN_RE.fullmatch(bot_token):
        raise FixedConfigError("Invalid TELEGRAM_BOT_TOKEN format.")

    raw_chats = env.get("TELEGRAM_ALLOWED_CHAT_IDS")
    if not isinstance(raw_chats, str) or not raw_chats.strip():
        raise FixedConfigError("Missing required environment variable: TELEGRAM_ALLOWED_CHAT_IDS.")
    chat_str = raw_chats.strip()
    if not _POS_CHAT_ID_RE.fullmatch(chat_str):
        raise FixedConfigError("TELEGRAM_ALLOWED_CHAT_IDS must contain exactly one positive integer chat ID.")
    allowed_chat_id = int(chat_str)

    raw_api_base = env.get("TELEGRAM_API_BASE")
    telegram_api_base: str | None = None
    if isinstance(raw_api_base, str) and raw_api_base.strip():
        telegram_api_base = _loopback_http_url(raw_api_base, "TELEGRAM_API_BASE")

    state_dir = _resolve_state_dir(env)

    return FixedConfig(
        backend_url=backend_url,
        backend_token=backend_token,
        telegram_bot_token=bot_token,
        allowed_chat_id=allowed_chat_id,
        telegram_api_base=telegram_api_base,
        state_dir=state_dir,
    )


def _resolve_state_dir(env: Mapping[str, str]) -> Path | None:
    raw_xdg = env.get("XDG_STATE_HOME")
    if isinstance(raw_xdg, str) and raw_xdg:
        if "\n" in raw_xdg or "\r" in raw_xdg or "\x00" in raw_xdg or not raw_xdg.isprintable():
            raise FixedConfigError("Invalid XDG_STATE_HOME.")
        base = Path(raw_xdg)
        if base.is_absolute():
            return base / "h-ui" / "fixed"
    raw_home = env.get("HOME")
    if isinstance(raw_home, str) and raw_home:
        home_path = Path(raw_home)
        if home_path.is_absolute():
            return home_path / ".local" / "state" / "h-ui" / "fixed"
    try:
        return Path.home() / ".local" / "state" / "h-ui" / "fixed"
    except RuntimeError:
        return None
