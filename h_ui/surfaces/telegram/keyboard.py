"""Command parsing and single-use Stop tokens for the fixed Telegram client."""

import re
import secrets

_SLASH_RE = re.compile(r"/(\w+)(?:@\w+)?(?:\s|$)", re.ASCII)


def nonce() -> str:
    """Short URL-safe opaque token (12 ASCII chars)."""
    return secrets.token_urlsafe(9)


def parse_command(text: str) -> tuple[str | None, str]:
    """Accept slash commands with an optional bot name, leaving Unix paths as prompts."""
    match = _SLASH_RE.match(text)
    if match:
        return match.group(1).lower(), text[match.end():].strip()
    return None, ""
