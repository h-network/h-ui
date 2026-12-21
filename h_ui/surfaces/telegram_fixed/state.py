"""Atomic 0600 local state store for `h_ui.surfaces.telegram_fixed`.

Persists only:
- `recent_updates`: last 512 claimed Telegram `update_id`s (restart dedup)
- `activity`: per-chat Activity timeline preference (default True)

Intentionally self-contained with zero `h_ui.core` imports and zero side effects on import.
"""
from __future__ import annotations

from collections import deque
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import sys
import tempfile
from typing import Iterable

MAX_RECENT_UPDATES = 512


def state_file_path(
    state_dir: Path,
    *,
    bot_id: str,
    provider: str,
    session: str,
    chat_id: int,
) -> Path:
    """Return a deterministic, secret-free state path stable across ephemeral port restarts."""
    safe_bot = re.sub(r"[^0-9]", "", str(bot_id)) or "bot"
    digest = hashlib.sha256(
        json.dumps([provider, session, int(chat_id)]).encode("utf-8")
    ).hexdigest()[:16]
    return state_dir / f"{safe_bot}-{digest}.json"


class FixedStateStore:
    """Crash-safe 0600 JSON store for fixed-session dedup IDs and Activity toggle."""

    def __init__(self, path: Path) -> None:
        self.path = Path(path)

    def load(self) -> tuple[deque[int], bool]:
        """Load `(recent_updates, activity)` fail-safely without following symlinks."""
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        except FileNotFoundError:
            return deque(), True
        except OSError:
            print("telegram_fixed: ignoring unreadable state file.", file=sys.stderr, flush=True)
            return deque(), True

        try:
            meta = os.fstat(fd)
            if not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid():
                print("telegram_fixed: ignoring unsafe state file.", file=sys.stderr, flush=True)
                return deque(), True
            with os.fdopen(fd, "r", encoding="utf-8", closefd=False) as src:
                raw = src.read(256 * 1024)
        except (OSError, UnicodeError):
            print("telegram_fixed: ignoring unreadable state file.", file=sys.stderr, flush=True)
            return deque(), True
        finally:
            os.close(fd)

        try:
            data = json.loads(raw)
        except ValueError:
            print("telegram_fixed: ignoring corrupt state file.", file=sys.stderr, flush=True)
            return deque(), True
        if not isinstance(data, dict):
            return deque(), True

        activity = data.get("activity")
        if type(activity) is not bool:
            activity = True

        recent: deque[int] = deque()
        seen: set[int] = set()
        raw_recent = data.get("recent_updates")
        if isinstance(raw_recent, list):
            for item in raw_recent[-MAX_RECENT_UPDATES:]:
                if type(item) is int and item not in seen:
                    seen.add(item)
                    recent.append(item)
        return recent, activity

    def save(self, recent_updates: Iterable[int], activity: bool) -> bool:
        """Atomically persist state with mode 0600 inside a 0700 parent directory."""
        if self.path.is_symlink():
            print("telegram_fixed: refusing to overwrite symlink state file.", file=sys.stderr, flush=True)
            return False

        payload = json.dumps(
            {
                "version": 1,
                "activity": bool(activity),
                "recent_updates": [x for x in recent_updates if type(x) is int][-MAX_RECENT_UPDATES:],
            },
            separators=(",", ":"),
        ).encode("utf-8")

        tmp_name: str | None = None
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            fd, tmp_name = tempfile.mkstemp(
                prefix=".state-",
                suffix=".tmp",
                dir=str(self.path.parent),
            )
            try:
                os.fchmod(fd, 0o600)
                with os.fdopen(fd, "wb", closefd=False) as out:
                    out.write(payload)
                    out.flush()
                    os.fsync(fd)
            finally:
                os.close(fd)
            os.replace(tmp_name, self.path)
            tmp_name = None
            return True
        except OSError:
            print("telegram_fixed: could not persist state.", file=sys.stderr, flush=True)
            return False
        finally:
            if tmp_name is not None:
                try:
                    os.unlink(tmp_name)
                except OSError:
                    pass
