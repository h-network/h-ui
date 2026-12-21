"""A single atomic checkpoint. No transcript, credential or message text."""
from __future__ import annotations

from dataclasses import asdict, dataclass, replace
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile

from .models import ControllerError, Tuning


@dataclass(frozen=True)
class Pending:
    turn_id: str
    provider: str
    run_id: str | None = None


@dataclass(frozen=True)
class State:
    selected: str | None
    revision: int = 0
    activity: bool = True
    tuning: Tuning = Tuning()
    recent: tuple[str, ...] = ()
    pending: Pending | None = None

    def claim(self, key):
        if not isinstance(key, str) or not re.fullmatch(r"[a-zA-Z0-9._:-]{1,128}", key):
            raise ControllerError("invalid_key", "Invalid update identifier.")
        return replace(self, recent=(*self.recent[-511:], key))


def _failure():
    return ControllerError("state_failed", "Cannot safely access private client state.")


class Store:
    def __init__(self, directory, bot, chat, session):
        scope = json.dumps([str(bot), str(chat), session]).encode()
        self.path = Path(directory) / (hashlib.sha256(scope).hexdigest() + ".json")
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            meta = self.path.parent.lstat()
            if (not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid()
                    or meta.st_mode & 0o077):
                raise _failure()
        except OSError:
            raise _failure() from None

    def load(self, default):
        try:
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as src:
                meta = os.fstat(fd)
                if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid()
                        or meta.st_mode & 0o077 or meta.st_size > 256 * 1024):
                    raise _failure()
                raw = json.load(src)
            if raw.pop("version") != 1 or set(raw) != set(State.__dataclass_fields__):
                raise _failure()
            raw["tuning"] = Tuning(**raw["tuning"])
            if raw["pending"] is not None:
                saved = Pending(**raw["pending"])
                if (not re.fullmatch("[0-9a-f]{32}", saved.turn_id)
                        or not isinstance(saved.provider, str)
                        or saved.run_id is not None and not re.fullmatch("[0-9a-f]{32}", saved.run_id)):
                    raise _failure()
                raw["pending"] = saved
            if (not isinstance(raw["recent"], list) or len(raw["recent"]) > 512
                    or any(not isinstance(k, str) for k in raw["recent"])
                    or type(raw["activity"]) is not bool or type(raw["revision"]) is not int
                    or raw["selected"] is not None and not isinstance(raw["selected"], str)):
                raise _failure()
            raw["recent"] = tuple(raw["recent"])
            return State(**raw)
        except FileNotFoundError:
            return State(default)
        except (OSError, KeyError, TypeError, ValueError, AttributeError, RecursionError):
            raise _failure() from None

    def save(self, state):
        temp = None
        try:
            if self.path.is_symlink():
                raise _failure()
            with tempfile.NamedTemporaryFile(dir=self.path.parent, mode="w", delete=False) as out:
                temp = out.name
                json.dump({"version": 1, **asdict(state)}, out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(temp, self.path)
            temp = None
            fd = os.open(self.path.parent, os.O_DIRECTORY | os.O_RDONLY | os.O_NOFOLLOW)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            raise _failure() from None
        finally:
            if temp is not None:
                Path(temp).unlink(missing_ok=True)
