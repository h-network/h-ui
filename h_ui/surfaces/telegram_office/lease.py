"""Exclusive local single-poller lease keyed by non-secret bot ID."""
from __future__ import annotations

import fcntl
import hashlib
import os
from pathlib import Path
import stat


class PollerLeaseError(RuntimeError):
    """Raised when the single-poller lease cannot be safely acquired."""


class PollerLease:
    """Holds an exclusive non-blocking file lock for one Telegram bot poller."""

    def __init__(self, state_dir: Path, bot_id: str) -> None:
        digest = hashlib.sha256(f"poller:{bot_id}".encode("utf-8")).hexdigest()[:32]
        self.path = Path(state_dir) / f"poller-{digest}.lock"
        self._fd: int | None = None
        try:
            self.path.parent.mkdir(mode=0o700, parents=True, exist_ok=True)
            dmeta = self.path.parent.lstat()
            if (
                not stat.S_ISDIR(dmeta.st_mode)
                or dmeta.st_uid != os.geteuid()
                or (dmeta.st_mode & 0o077) != 0
            ):
                raise PollerLeaseError("Unsafe private state directory for poller lease.")
            flags = os.O_RDWR | os.O_CREAT | os.O_NOFOLLOW
            fd = os.open(self.path, flags, 0o600)
        except PollerLeaseError:
            raise
        except OSError as exc:
            raise PollerLeaseError("Cannot open single-poller lease file.") from exc

        try:
            fmeta = os.fstat(fd)
            if (
                not stat.S_ISREG(fmeta.st_mode)
                or fmeta.st_uid != os.geteuid()
                or (fmeta.st_mode & 0o077) != 0
            ):
                raise PollerLeaseError("Unsafe poller lease file permissions.")
            try:
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
            except BlockingIOError:
                raise PollerLeaseError("Another poller is already running for this bot.") from None
            self._fd = fd
        except Exception:
            try:
                os.close(fd)
            except OSError:
                pass
            raise

    def release(self) -> None:
        fd = self._fd
        if fd is None:
            return
        self._fd = None
        try:
            fcntl.flock(fd, fcntl.LOCK_UN)
        except OSError:
            pass
        try:
            os.close(fd)
        except OSError:
            pass
