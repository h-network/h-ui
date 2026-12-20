"""Read one private Telegram configuration at the application boundary."""

from dataclasses import dataclass, field
import os
from pathlib import Path
import re
import stat
from urllib.parse import urlsplit


class ConfigError(ValueError):
    """A configuration diagnostic safe to show without file contents."""


@dataclass(frozen=True)
class BackendConfig:
    kind: str
    url: str
    token: str = field(repr=False)
    ca_file: Path | None = None


@dataclass(frozen=True)
class TelegramConfig:
    bot_token: str = field(repr=False)
    allowed_chat_ids: frozenset[int]
    alert_chat_ids: frozenset[int] = frozenset()


@dataclass(frozen=True)
class Config:
    backend: BackendConfig
    telegram: TelegramConfig


_REQUIRED = {
    "BACKEND_KIND", "BACKEND_URL", "BACKEND_TOKEN",
    "TELEGRAM_BOT_TOKEN", "TELEGRAM_ALLOWED_CHAT_IDS",
}
_KEYS = _REQUIRED | {"BACKEND_CA_FILE", "TELEGRAM_ALERT_CHAT_IDS"}


def config_path() -> Path:
    base = Path(os.environ.get("XDG_CONFIG_HOME", ""))
    if not base.is_absolute():
        base = Path.home() / ".config"
    return base / "h-ui" / "telegram.env"


def _backend_url(value: str) -> str:
    error = ConfigError("Invalid BACKEND_URL. Use HTTPS or loopback HTTP.")
    if any(c.isspace() or c in "?#\\" for c in value):
        raise error
    try:
        parts = urlsplit(value)
        port = parts.port
    except ValueError:
        raise error from None
    if not parts.hostname or parts.username is not None or port == 0:
        raise error
    if parts.netloc.endswith(":") or parts.scheme not in {"http", "https"}:
        raise error
    if parts.scheme == "http" and parts.hostname not in {"localhost", "127.0.0.1", "::1"}:
        raise error
    return value.rstrip("/")


def _parse(text: str) -> Config:
    # Parse literal data. No shell, interpolation, or environment overrides.
    values = {}
    for number, line in enumerate(text.split("\n"), 1):
        line = line.removesuffix("\r")
        if not line.strip() or line.lstrip().startswith("#"):
            continue
        key, sep, value = line.partition("=")
        if (not sep or key not in _KEYS or key in values or not value
                or value != value.strip() or not value.isprintable()):
            raise ConfigError(f"Invalid or duplicate setting on line {number}.")
        values[key] = value
    missing = _REQUIRED - values.keys()
    if missing:
        raise ConfigError("Missing settings: " + ", ".join(sorted(missing)))

    kind = values["BACKEND_KIND"]
    if kind not in {"agent", "mesh"}:
        raise ConfigError("BACKEND_KIND must be agent or mesh.")
    token = values["BACKEND_TOKEN"]
    if not re.fullmatch(r"[!-~]+", token):
        raise ConfigError("Invalid BACKEND_TOKEN.")
    ca = Path(values["BACKEND_CA_FILE"]) if "BACKEND_CA_FILE" in values else None
    if ca is not None and not ca.is_absolute():
        raise ConfigError("BACKEND_CA_FILE must be an absolute path.")
    bot_token = values["TELEGRAM_BOT_TOKEN"]
    if not re.fullmatch(r"[0-9]+:[A-Za-z0-9_-]+", bot_token):
        raise ConfigError("Invalid TELEGRAM_BOT_TOKEN.")
    ids = [item.strip() for item in values["TELEGRAM_ALLOWED_CHAT_IDS"].split(",")]
    if not all(re.fullmatch(r"-?[0-9]{1,20}", item) for item in ids):
        raise ConfigError("Expected a comma-separated list of integer chat IDs.")
    allowed = frozenset(map(int, ids))
    recipients = frozenset()
    if "TELEGRAM_ALERT_CHAT_IDS" in values:
        alerts = [item.strip() for item in values["TELEGRAM_ALERT_CHAT_IDS"].split(",")]
        if kind != "mesh" or not all(re.fullmatch(r"[1-9][0-9]{0,19}", item) for item in alerts):
            raise ConfigError("Office alerts require positive private chat IDs.")
        recipients = frozenset(map(int, alerts))
        if not recipients <= allowed:
            raise ConfigError("Office alert recipients must be allowlisted.")
    return Config(
        BackendConfig(kind, _backend_url(values["BACKEND_URL"]), token, ca),
        TelegramConfig(bot_token, allowed, recipients),
    )


def load_config(path: Path | None = None) -> Config:
    """Check the opened file before reading. Never follow a final symlink or wait on a FIFO."""
    path = config_path() if path is None else path
    try:
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            meta = os.fstat(fd)
            if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid()
                    or stat.S_IMODE(meta.st_mode) != 0o600):
                raise ConfigError("Expected a user-owned regular file with mode 0600.")
            with os.fdopen(fd, "r", encoding="utf-8", newline="\n", closefd=False) as source:
                text = source.read()
        finally:
            os.close(fd)
    except (OSError, UnicodeError):
        raise ConfigError("Cannot read the private UTF-8 configuration file.") from None
    return _parse(text)


def create_config(text: str, path: Path | None = None) -> None:
    """Validate before creating a private file. Never replace an existing configuration."""
    _parse(text)
    path = config_path() if path is None else path
    path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
    fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    with os.fdopen(fd, "w", encoding="utf-8", newline="\n") as output:
        os.fchmod(fd, 0o600)
        output.write(text)
