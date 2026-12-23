"""Env-only configuration for `h_ui.surfaces.telegram_office`.

Matches the `h-mesh` `telegram_hui.py` launcher contract:
- `TELEGRAM_ALLOWED_CHAT_IDS`: exactly one positive private chat ID (falls back
  to `TELEGRAM_CHAT_ID` when `TELEGRAM_ALLOWED_CHAT_IDS` is absent). Rejects
  CSVs, group/negative IDs, zero, and blank values.
- `H_UI_OFFICE_ALERT_PUSH`: `'1'` or `'0'` (default `'1'` when unset). `'0'`
  disables proactive live alert pushes while keeping `/alerts` on demand.
- `TELEGRAM_API_BASE`: optional loopback `http://` URL only (refuses `https://`).
- `TELEGRAM_BOT_TOKEN`: `<id>:<secret>` with secret `[A-Za-z0-9_-]{8,128}`.
- `TELEGRAM_VOICE_HELPER` + `TELEGRAM_VOICE_DIR`: both or neither, absolute,
  symlink-free, helper an existing regular executable file, dir an existing dir.
- `H_UI_OFFICE_PARTICIPANT`: optional validated segment name; unset = implicit `api`.
- `BACKEND_KIND`: optional; when set must be `'mesh'`.
- `H_UI_SCOPE`: optional `<pod>/<tenant>`; validated against `/whoami` `office`
  at startup (fail-closed on mismatch).
"""
from __future__ import annotations

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import stat
from typing import Mapping
from urllib.parse import urlsplit

_LOOPBACK_HOSTS = frozenset({"127.0.0.1", "localhost", "::1"})
_BOT_TOKEN_RE = re.compile(r"^[0-9]{1,20}:[A-Za-z0-9_-]{8,128}$")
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


def _check_symlink_free(path: Path, name: str) -> os.stat_result:
    """Verify every component of `path` exists without symlinks and return `lstat` of `path`."""
    cur = Path(path.anchor)
    for part in path.parts[1:]:
        if part in ("", ".", ".."):
            raise OfficeConfigError(f"Invalid {name} path.")
        cur = cur / part
        try:
            st = os.lstat(cur)
        except OSError:
            raise OfficeConfigError(f"{name} does not exist or is not accessible.") from None
        if stat.S_ISLNK(st.st_mode):
            raise OfficeConfigError(f"{name} must be symlink-free.")
    try:
        st = os.lstat(path)
    except OSError:
        raise OfficeConfigError(f"{name} does not exist or is not accessible.") from None
    if stat.S_ISLNK(st.st_mode):
        raise OfficeConfigError(f"{name} must be symlink-free.")
    return st


def _validate_voice_paths(env: Mapping[str, str]) -> tuple[Path | None, Path | None]:
    has_helper = "TELEGRAM_VOICE_HELPER" in env
    has_dir = "TELEGRAM_VOICE_DIR" in env
    if not has_helper and not has_dir:
        return None, None
    raw_helper = env.get("TELEGRAM_VOICE_HELPER")
    raw_dir = env.get("TELEGRAM_VOICE_DIR")
    if not isinstance(raw_helper, str) or not raw_helper or not isinstance(raw_dir, str) or not raw_dir:
        raise OfficeConfigError("Set both TELEGRAM_VOICE_HELPER and TELEGRAM_VOICE_DIR to valid absolute paths.")
    for val, name in ((raw_helper, "TELEGRAM_VOICE_HELPER"), (raw_dir, "TELEGRAM_VOICE_DIR")):
        if "\n" in val or "\r" in val or "\x00" in val or not val.isprintable():
            raise OfficeConfigError(f"Invalid {name}.")
    helper = Path(raw_helper)
    directory = Path(raw_dir)
    if not helper.is_absolute() or not directory.is_absolute():
        raise OfficeConfigError("TELEGRAM_VOICE_HELPER and TELEGRAM_VOICE_DIR must be absolute paths.")
    if ".." in helper.parts or ".." in directory.parts:
        raise OfficeConfigError("TELEGRAM_VOICE_HELPER and TELEGRAM_VOICE_DIR must not contain '..'.")
    st_helper = _check_symlink_free(helper, "TELEGRAM_VOICE_HELPER")
    if not stat.S_ISREG(st_helper.st_mode) or not os.access(helper, os.X_OK):
        raise OfficeConfigError("TELEGRAM_VOICE_HELPER must be a regular executable file.")
    st_dir = _check_symlink_free(directory, "TELEGRAM_VOICE_DIR")
    if not stat.S_ISDIR(st_dir.st_mode):
        raise OfficeConfigError("TELEGRAM_VOICE_DIR must be an existing directory.")
    return helper, directory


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
    if not _PARTICIPANT_RE.fullmatch(value) or value.isdigit() or value in _RESERVED_PARTICIPANTS:
        raise OfficeConfigError("Invalid H_UI_OFFICE_PARTICIPANT.")
    return value


def _validate_backend_kind(env: Mapping[str, str]) -> None:
    if "BACKEND_KIND" not in env:
        return
    raw = env.get("BACKEND_KIND")
    if not isinstance(raw, str) or raw.strip() != "mesh":
        raise OfficeConfigError("BACKEND_KIND must be 'mesh'.")


def _validate_scope(env: Mapping[str, str]) -> str | None:
    if "H_UI_SCOPE" not in env:
        return None
    raw = env.get("H_UI_SCOPE")
    if not isinstance(raw, str) or not raw.strip():
        raise OfficeConfigError("H_UI_SCOPE must be a non-empty '<pod>/<tenant>' office scope.")
    value = raw.strip()
    if not _SCOPE_RE.fullmatch(value):
        raise OfficeConfigError("Invalid H_UI_SCOPE format (expected '<pod>/<tenant>').")
    return value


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
    if not isinstance(raw_chat, str) or not raw_chat.strip():
        raise OfficeConfigError(f"Missing required environment variable: {name}.")
    chat_str = raw_chat.strip()
    if not _POS_CHAT_ID_RE.fullmatch(chat_str):
        raise OfficeConfigError(f"{name} must contain exactly one positive private chat ID.")
    return int(chat_str)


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

    raw_api_base = env.get("TELEGRAM_API_BASE")
    telegram_api_base: str | None = None
    if isinstance(raw_api_base, str) and raw_api_base.strip():
        telegram_api_base = _validate_loopback_http(raw_api_base, "TELEGRAM_API_BASE")

    state_dir = _resolve_state_dir(env)
    participant = _validate_participant(env.get("H_UI_OFFICE_PARTICIPANT"))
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
