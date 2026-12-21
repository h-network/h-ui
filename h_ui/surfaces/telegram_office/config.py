"""Environment-only configuration for `h_ui.surfaces.telegram_office`.

Reuses `h_ui.config` validation and adds office-launcher constraints:
- `BACKEND_KIND=mesh` only
- `TELEGRAM_ALLOWED_CHAT_IDS` positive private chat IDs only (rejects negative/zero IDs)
- `H_UI_SCOPE`, `XDG_STATE_HOME`, and optional loopback-only `TELEGRAM_API_BASE`
"""
from __future__ import annotations

from dataclasses import dataclass
import os
from pathlib import Path
import re
from typing import Mapping
from urllib.parse import urlsplit

from h_ui.config import Config, ConfigError, _parse

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_POS_CHAT_ID_RE = re.compile(r"^[1-9][0-9]{0,19}$")
_SCOPE_RE = re.compile(r"^[^\s\x00-\x1f\x7f]{1,128}$")
_REQUIRED_ENV = (
    "BACKEND_KIND",
    "BACKEND_URL",
    "BACKEND_TOKEN",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_ALLOWED_CHAT_IDS",
)
_OPTIONAL_FILE_ENV = (
    "BACKEND_CA_FILE",
    "TELEGRAM_ALERT_CHAT_IDS",
)


@dataclass(frozen=True)
class OfficeConfig:
    config: Config
    scope: str
    state_dir: Path
    telegram_api_base: str | None = None


def _clean_line_value(name: str, raw: str) -> str:
    if (
        not raw
        or raw != raw.strip()
        or not raw.isprintable()
        or "\n" in raw
        or "\r" in raw
    ):
        raise ConfigError(f"Invalid {name}.")
    return raw


def _loopback_http_url(raw: str, name: str) -> str:
    value = _clean_line_value(name, raw)
    if any(ch.isspace() or ch in "?#\\" for ch in value):
        raise ConfigError(f"{name} must be a loopback http:// URL.")
    try:
        parsed = urlsplit(value)
        port = parsed.port
    except ValueError:
        raise ConfigError(f"{name} must be a loopback http:// URL.") from None
    if (
        parsed.scheme != "http"
        or parsed.hostname not in _LOOPBACK_HOSTS
        or parsed.username is not None
        or parsed.password is not None
        or parsed.netloc.endswith(":")
        or port == 0
    ):
        raise ConfigError(f"{name} must be a loopback http:// URL.")
    return value.rstrip("/")


def _state_dir(env: Mapping[str, str]) -> Path:
    raw = env.get("XDG_STATE_HOME", "")
    if isinstance(raw, str) and raw:
        if "\n" in raw or "\r" in raw or "\x00" in raw or not raw.isprintable():
            raise ConfigError("Invalid XDG_STATE_HOME.")
        base = Path(raw)
        if base.is_absolute():
            return base / "h-ui"
    try:
        home = Path.home()
    except RuntimeError:
        raise ConfigError("Cannot resolve state directory; set XDG_STATE_HOME.") from None
    return home / ".local" / "state" / "h-ui"


def load_office_config(environ: Mapping[str, str] | None = None) -> OfficeConfig:
    """Validate office Telegram settings strictly from environment variables."""
    env = os.environ if environ is None else environ

    lines: list[str] = []
    missing: list[str] = []
    for key in _REQUIRED_ENV:
        raw = env.get(key)
        if not isinstance(raw, str) or not raw:
            missing.append(key)
            continue
        lines.append(f"{key}={_clean_line_value(key, raw)}")
    if missing:
        raise ConfigError("Missing settings: " + ", ".join(sorted(missing)))

    for key in _OPTIONAL_FILE_ENV:
        raw = env.get(key)
        if isinstance(raw, str) and raw != "":
            lines.append(f"{key}={_clean_line_value(key, raw)}")

    cfg = _parse("\n".join(lines))

    if cfg.backend.kind != "mesh":
        raise ConfigError("BACKEND_KIND must be mesh.")

    raw_ids = [item.strip() for item in env["TELEGRAM_ALLOWED_CHAT_IDS"].split(",")]
    if not raw_ids or not all(_POS_CHAT_ID_RE.fullmatch(item) for item in raw_ids):
        raise ConfigError("TELEGRAM_ALLOWED_CHAT_IDS must contain positive private chat IDs only.")

    raw_scope = env.get("H_UI_SCOPE")
    if isinstance(raw_scope, str) and raw_scope != "":
        if not _SCOPE_RE.fullmatch(raw_scope):
            raise ConfigError("Invalid H_UI_SCOPE.")
        scope = raw_scope
    else:
        scope = "default"

    raw_api_base = env.get("TELEGRAM_API_BASE")
    telegram_api_base: str | None = None
    if isinstance(raw_api_base, str) and raw_api_base != "":
        telegram_api_base = _loopback_http_url(raw_api_base, "TELEGRAM_API_BASE")

    return OfficeConfig(
        config=cfg,
        scope=scope,
        state_dir=_state_dir(env),
        telegram_api_base=telegram_api_base,
    )
