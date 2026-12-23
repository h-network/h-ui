"""Env-only configuration for `h_ui.surfaces.telegram_office` (PoC).

- Built-in participant defaults to `"api"` via an isolated config point
  (`H_UI_OFFICE_PARTICIPANT`) so a dedicated participant can replace it later.
- Pairing stays in `h-mesh`; this process receives only the single paired
  positive private chat ID via `TELEGRAM_ALLOWED_CHAT_IDS`.
"""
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
_PARTICIPANT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")

# Isolated participant default; host pairing can supply a dedicated participant later.
DEFAULT_OFFICE_PARTICIPANT = "api"


class OfficeConfigError(ValueError):
    """Raised when office Telegram environment configuration is missing or invalid."""


@dataclass(frozen=True)
class OfficeConfig:
    backend_url: str
    backend_token: str = field(repr=False)
    telegram_bot_token: str = field(repr=False)
    allowed_chat_id: int
    state_dir: Path
    backend_ca_file: Path | None = None
    telegram_api_base: str | None = None
    participant: str = DEFAULT_OFFICE_PARTICIPANT


def _validate_backend_url(raw: str | None) -> str:
    if not isinstance(raw, str) or not raw.strip():
        raise OfficeConfigError("Missing required environment variable: BACKEND_URL.")
    value = raw.strip()
    if any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise OfficeConfigError("Invalid BACKEND_URL.")
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    if (
        parts.scheme not in ("http", "https")
        or not host
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise OfficeConfigError("BACKEND_URL must be an http:// (loopback) or https:// URL without credentials, query, or fragment.")
    if parts.scheme == "http" and host not in _LOOPBACK_HOSTS:
        raise OfficeConfigError("Plaintext HTTP BACKEND_URL is allowed only on loopback; use HTTPS off loopback.")
    try:
        port = parts.port
    except ValueError:
        raise OfficeConfigError("BACKEND_URL has an invalid port.") from None
    if port is not None and not (1 <= port <= 65535):
        raise OfficeConfigError("BACKEND_URL has an invalid port.")
    return value.rstrip("/")


def _validate_loopback_http(raw: str, name: str) -> str:
    value = raw.strip()
    if not value or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise OfficeConfigError(f"Invalid {name}.")
    parts = urlsplit(value)
    host = (parts.hostname or "").lower()
    if (
        parts.scheme != "http"
        or host not in _LOOPBACK_HOSTS
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
    ):
        raise OfficeConfigError(f"{name} must be a loopback http:// URL without credentials, query, or fragment.")
    try:
        port = parts.port
    except ValueError:
        raise OfficeConfigError(f"{name} has an invalid port.") from None
    if port is not None and not (1 <= port <= 65535):
        raise OfficeConfigError(f"{name} has an invalid port.")
    return value.rstrip("/")


def _validate_token(raw: str | None, name: str) -> str:
    if not isinstance(raw, str):
        raise OfficeConfigError(f"Missing required environment variable: {name}.")
    value = raw.strip()
    if not value or not value.isascii() or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in value):
        raise OfficeConfigError(f"Invalid {name}.")
    return value


def _validate_ca_file(raw: str | None) -> Path | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    value = raw.strip()
    if "\n" in value or "\r" in value or "\x00" in value or not value.isprintable():
        raise OfficeConfigError("Invalid BACKEND_CA_FILE path.")
    path = Path(value)
    try:
        if not path.is_file() or not os.access(path, os.R_OK):
            raise OfficeConfigError("BACKEND_CA_FILE does not point to a readable file.")
    except OSError:
        raise OfficeConfigError("BACKEND_CA_FILE is not accessible.") from None
    return path


def _resolve_state_dir(env: Mapping[str, str]) -> Path:
    raw_xdg = env.get("XDG_STATE_HOME")
    if isinstance(raw_xdg, str) and raw_xdg:
        if "\n" in raw_xdg or "\r" in raw_xdg or "\x00" in raw_xdg or not raw_xdg.isprintable():
            raise OfficeConfigError("Invalid XDG_STATE_HOME.")
        base = Path(raw_xdg)
        if not base.is_absolute():
            raise OfficeConfigError("XDG_STATE_HOME must be an absolute path.")
        return base / "h-ui" / "telegram-office"
    raw_home = env.get("HOME")
    if isinstance(raw_home, str) and raw_home:
        if "\n" in raw_home or "\r" in raw_home or "\x00" in raw_home or not raw_home.isprintable():
            raise OfficeConfigError("Invalid HOME.")
        home_path = Path(raw_home)
        if home_path.is_absolute():
            return home_path / ".local" / "state" / "h-ui" / "telegram-office"
    try:
        return Path.home() / ".local" / "state" / "h-ui" / "telegram-office"
    except RuntimeError:
        raise OfficeConfigError("Cannot resolve private state directory (set XDG_STATE_HOME or HOME).") from None


def _validate_participant(raw: str | None) -> str:
    # Isolated config point defaulting to built-in "api" participant.
    if not isinstance(raw, str) or not raw.strip():
        return DEFAULT_OFFICE_PARTICIPANT
    value = raw.strip().lower()
    if not _PARTICIPANT_RE.fullmatch(value) or value.isdigit():
        raise OfficeConfigError("Invalid H_UI_OFFICE_PARTICIPANT.")
    return value


def load_office_config(environ: Mapping[str, str] | None = None) -> OfficeConfig:
    """Load and strictly validate environment settings for `h_ui.surfaces.telegram_office`."""
    env = os.environ if environ is None else environ

    backend_url = _validate_backend_url(env.get("BACKEND_URL"))
    backend_token = _validate_token(env.get("BACKEND_TOKEN"), "BACKEND_TOKEN")
    backend_ca_file = _validate_ca_file(env.get("BACKEND_CA_FILE"))

    bot_token = _validate_token(env.get("TELEGRAM_BOT_TOKEN"), "TELEGRAM_BOT_TOKEN")
    if not _BOT_TOKEN_RE.fullmatch(bot_token):
        raise OfficeConfigError("Invalid TELEGRAM_BOT_TOKEN format.")

    raw_chats = env.get("TELEGRAM_ALLOWED_CHAT_IDS")
    if not isinstance(raw_chats, str) or not raw_chats.strip():
        raise OfficeConfigError("Missing required environment variable: TELEGRAM_ALLOWED_CHAT_IDS.")
    chat_str = raw_chats.strip()
    if not _POS_CHAT_ID_RE.fullmatch(chat_str):
        raise OfficeConfigError("TELEGRAM_ALLOWED_CHAT_IDS must contain exactly one positive private chat ID.")
    allowed_chat_id = int(chat_str)

    raw_api_base = env.get("TELEGRAM_API_BASE")
    telegram_api_base: str | None = None
    if isinstance(raw_api_base, str) and raw_api_base.strip():
        telegram_api_base = _validate_loopback_http(raw_api_base, "TELEGRAM_API_BASE")

    state_dir = _resolve_state_dir(env)
    participant = _validate_participant(env.get("H_UI_OFFICE_PARTICIPANT"))

    return OfficeConfig(
        backend_url=backend_url,
        backend_token=backend_token,
        telegram_bot_token=bot_token,
        allowed_chat_id=allowed_chat_id,
        state_dir=state_dir,
        backend_ca_file=backend_ca_file,
        telegram_api_base=telegram_api_base,
        participant=participant,
    )
