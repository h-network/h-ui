"""Env-only configuration for `h_ui.surfaces.telegram_office`.

Matches the `h-mesh` `telegram_hui.py` launcher contract:
- `TELEGRAM_ALLOWED_CHAT_IDS`: exactly one positive private chat ID (falls back
  to `TELEGRAM_CHAT_ID` when `TELEGRAM_ALLOWED_CHAT_IDS` is absent). Rejects
  CSVs, padding, group/negative IDs, zero, and blank values.
- `H_UI_OFFICE_ALERT_PUSH`: exactly `'1'` or `'0'` (default `'1'` when unset).
  `'0'` disables proactive live alert pushes while keeping `/alerts` on demand.
  `TELEGRAM_ALERT_CHAT_IDS` is ignored.
- `TELEGRAM_API_BASE`: optional loopback `http://` URL only (`127.0.0.1`,
  `localhost`, `::1`, ports `1-65535`; refuses `https://`).
- `BACKEND_URL`: loopback `http://` (`127.0.0.1`, `localhost`, `::1`) or
  `https://`, ports `1-65535`, without credentials, query, or fragment.
- `BACKEND_TOKEN`: non-empty ASCII without whitespace or control characters.
- `TELEGRAM_BOT_TOKEN`: `<id>:<secret>` with secret `[A-Za-z0-9_-]{8,128}`.
- `TELEGRAM_VOICE_HELPER` + `TELEGRAM_VOICE_DIR`: both or neither, absolute,
  printable, symlink-free; helper is a readable regular file (no `+x` needed);
  dir is an existing directory; re-validated without following symlinks at use.
- `H_UI_OFFICE_PARTICIPANT`: optional validated lowercase segment name when
  set; unset = implicit `api`.
- `BACKEND_KIND`: optional; when set must be `'mesh'`.
- `H_UI_SCOPE`: optional `<pod>/<tenant>`; validated against `/whoami` `office`
  at startup (fail-closed on mismatch).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
from typing import Mapping
from urllib.parse import urlsplit

from h_ui.surfaces.telegram.voice import validate_voice_paths

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_BOT_TOKEN_RE = re.compile(r"^[1-9][0-9]{0,19}:[A-Za-z0-9_-]{8,128}$")
_POS_CHAT_ID_RE = re.compile(r"^[1-9][0-9]{0,19}$")
_PARTICIPANT_RE = re.compile(r"^[a-z0-9][a-z0-9-]{0,62}$")
_SCOPE_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}/[A-Za-z0-9._-]{1,64}$")
_RESERVED_PARTICIPANTS = frozenset({"host", "relay", "office", "watchdog", "switch", "all", "pod", "tenant", "agent"})

# Isolated participant default; host launcher can supply a pre-enrolled participant.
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
    alert_push: bool = True
    backend_ca_file: Path | None = None
    telegram_api_base: str | None = None
    participant: str = DEFAULT_OFFICE_PARTICIPANT
    scope: str | None = None
    voice_helper: Path | None = None
    voice_dir: Path | None = None


def _validate_url_common(raw: str, name: str, *, allow_https: bool) -> str:
    if not raw or not raw.isascii() or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise OfficeConfigError(f"Invalid {name}.")
    if "?" in raw or "#" in raw:
        raise OfficeConfigError(f"{name} must not contain a query or fragment.")
    try:
        parts = urlsplit(raw)
        host = (parts.hostname or "").lower()
        port = parts.port
    except ValueError:
        raise OfficeConfigError(f"Invalid {name}.") from None
    schemes = ("http", "https") if allow_https else ("http",)
    if (
        parts.scheme not in schemes
        or not host
        or parts.username is not None
        or parts.password is not None
        or parts.query
        or parts.fragment
        or parts.netloc.endswith(":")
    ):
        kind = "an http:// (loopback) or https:// URL" if allow_https else "a loopback http:// URL"
        raise OfficeConfigError(f"{name} must be {kind} without credentials, query, or fragment.")
    if parts.scheme == "http" and host not in _LOOPBACK_HOSTS:
        raise OfficeConfigError(f"Plaintext HTTP {name} is allowed only on loopback (127.0.0.1, localhost, ::1).")
    if port is not None and not (1 <= port <= 65535):
        raise OfficeConfigError(f"{name} has an invalid port.")
    return raw.rstrip("/")


def _validate_backend_url(raw: str | None) -> str:
    if not isinstance(raw, str) or not raw:
        raise OfficeConfigError("Missing required environment variable: BACKEND_URL.")
    return _validate_url_common(raw, "BACKEND_URL", allow_https=True)


def _validate_loopback_http(raw: str, name: str) -> str:
    return _validate_url_common(raw, name, allow_https=False)


def _validate_token(raw: str | None, name: str) -> str:
    if not isinstance(raw, str) or not raw:
        raise OfficeConfigError(f"Missing required environment variable: {name}.")
    if not raw.isascii() or any(ch.isspace() or ord(ch) < 32 or ord(ch) == 127 for ch in raw):
        raise OfficeConfigError(f"Invalid {name}.")
    return raw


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


def _validate_voice_paths(env: Mapping[str, str]) -> tuple[Path | None, Path | None]:
    has_helper = "TELEGRAM_VOICE_HELPER" in env
    has_dir = "TELEGRAM_VOICE_DIR" in env
    if not has_helper and not has_dir:
        return None, None
    raw_helper = env.get("TELEGRAM_VOICE_HELPER")
    raw_dir = env.get("TELEGRAM_VOICE_DIR")
    if not isinstance(raw_helper, str) or not isinstance(raw_dir, str):
        raise OfficeConfigError("Set both TELEGRAM_VOICE_HELPER and TELEGRAM_VOICE_DIR to valid absolute paths.")
    try:
        return validate_voice_paths(raw_helper, raw_dir)
    except ValueError as exc:
        raise OfficeConfigError(str(exc)) from None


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


def _validate_participant(env: Mapping[str, str]) -> str:
    # Isolated config point defaulting to built-in "api" participant when unset.
    if "H_UI_OFFICE_PARTICIPANT" not in env:
        return DEFAULT_OFFICE_PARTICIPANT
    raw = env.get("H_UI_OFFICE_PARTICIPANT")
    if (
        not isinstance(raw, str)
        or not _PARTICIPANT_RE.fullmatch(raw)
        or raw.isdigit()
        or raw in _RESERVED_PARTICIPANTS
    ):
        raise OfficeConfigError("Invalid H_UI_OFFICE_PARTICIPANT.")
    return raw


def _validate_backend_kind(env: Mapping[str, str]) -> None:
    if "BACKEND_KIND" not in env:
        return
    raw = env.get("BACKEND_KIND")
    if raw != "mesh":
        raise OfficeConfigError("BACKEND_KIND must be 'mesh'.")


def _validate_scope(env: Mapping[str, str]) -> str | None:
    if "H_UI_SCOPE" not in env:
        return None
    raw = env.get("H_UI_SCOPE")
    if not isinstance(raw, str) or not _SCOPE_RE.fullmatch(raw):
        raise OfficeConfigError("Invalid H_UI_SCOPE format (expected '<pod>/<tenant>').")
    return raw


def _validate_alert_push(env: Mapping[str, str]) -> bool:
    if "H_UI_OFFICE_ALERT_PUSH" not in env:
        return True
    raw = env.get("H_UI_OFFICE_ALERT_PUSH")
    if raw == "1":
        return True
    if raw == "0":
        return False
    raise OfficeConfigError("H_UI_OFFICE_ALERT_PUSH must be '0' or '1'.")


def _validate_single_chat_id(env: Mapping[str, str]) -> int:
    if "TELEGRAM_ALLOWED_CHAT_IDS" in env:
        raw_chat = env.get("TELEGRAM_ALLOWED_CHAT_IDS")
        name = "TELEGRAM_ALLOWED_CHAT_IDS"
    elif "TELEGRAM_CHAT_ID" in env:
        raw_chat = env.get("TELEGRAM_CHAT_ID")
        name = "TELEGRAM_CHAT_ID"
    else:
        raise OfficeConfigError("Missing required environment variable: TELEGRAM_ALLOWED_CHAT_IDS.")
    if not isinstance(raw_chat, str) or not _POS_CHAT_ID_RE.fullmatch(raw_chat):
        raise OfficeConfigError(f"{name} must contain exactly one positive private chat ID without padding.")
    return int(raw_chat)


def load_office_config(environ: Mapping[str, str] | None = None) -> OfficeConfig:
    """Load and strictly validate environment settings for `h_ui.surfaces.telegram_office`."""
    env = os.environ if environ is None else environ

    _validate_backend_kind(env)
    backend_url = _validate_backend_url(env.get("BACKEND_URL"))
    backend_token = _validate_token(env.get("BACKEND_TOKEN"), "BACKEND_TOKEN")
    backend_ca_file = _validate_ca_file(env.get("BACKEND_CA_FILE"))

    bot_token = _validate_token(env.get("TELEGRAM_BOT_TOKEN"), "TELEGRAM_BOT_TOKEN")
    if not _BOT_TOKEN_RE.fullmatch(bot_token):
        raise OfficeConfigError("Invalid TELEGRAM_BOT_TOKEN format.")

    allowed_chat_id = _validate_single_chat_id(env)
    alert_push = _validate_alert_push(env)

    telegram_api_base: str | None = None
    if "TELEGRAM_API_BASE" in env:
        raw_api_base = env.get("TELEGRAM_API_BASE")
        if isinstance(raw_api_base, str) and raw_api_base != "":
            telegram_api_base = _validate_loopback_http(raw_api_base, "TELEGRAM_API_BASE")
        elif not isinstance(raw_api_base, str):
            raise OfficeConfigError("Invalid TELEGRAM_API_BASE.")

    state_dir = _resolve_state_dir(env)
    participant = _validate_participant(env)
    scope = _validate_scope(env)
    voice_helper, voice_dir = _validate_voice_paths(env)

    return OfficeConfig(
        backend_url=backend_url,
        backend_token=backend_token,
        telegram_bot_token=bot_token,
        allowed_chat_id=allowed_chat_id,
        state_dir=state_dir,
        alert_push=alert_push,
        backend_ca_file=backend_ca_file,
        telegram_api_base=telegram_api_base,
        participant=participant,
        scope=scope,
        voice_helper=voice_helper,
        voice_dir=voice_dir,
    )
