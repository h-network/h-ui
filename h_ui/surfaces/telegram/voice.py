"""Optional local renderer for Telegram voice notes. Text is always delivered first."""
from __future__ import annotations

import os
from pathlib import Path
import queue
import selectors
import signal
import stat
import subprocess
import sys
import threading
import time
from contextlib import ExitStack, contextmanager, suppress
from typing import Iterator

from .api import TelegramError
from .config import (
    DEFAULT_VOICE_MAX_CHARS,
    MAX_VOICE_MAX_CHARS,
    MIN_VOICE_MAX_CHARS,
    load_voice_max_chars,
)

MAX_VOICE_BYTES = 50 * 1024 * 1024
VOICE_MODES = ("on", "full", "off")
VOICE_PACE_SECONDS = 0.5
MAX_VOICE_RETRY_AFTER = 60

_WESTERN_SENTENCE_END = frozenset(".!?")
_STANDALONE_SENTENCE_END = frozenset("。！？۔।")
_CLOSING_PUNCT = frozenset("\"'”’)]}」』】）")


def split_voice_parts(text: str, max_chars: int = DEFAULT_VOICE_MAX_CHARS) -> Iterator[str]:
    """Lazily split `text` into ordered parts each `<= max_chars` Unicode characters.

    Preserves all non-whitespace content (including Unicode) while normalizing
    whitespace. Prefers sentence boundaries, then word boundaries, then hard
    splits unbroken text. Imposes no note-count or total-character cutoff.
    """
    if isinstance(max_chars, bool) or not isinstance(max_chars, int) or max_chars < 1:
        raise ValueError("max_chars must be a positive integer.")
    if not isinstance(text, str):
        return
    normalized = " ".join(text.split())
    if not normalized:
        return

    n = len(normalized)
    pos = 0
    while pos < n:
        while pos < n and normalized[pos] == " ":
            pos += 1
        if pos >= n:
            break
        if n - pos <= max_chars:
            yield normalized[pos:]
            break

        limit_end = pos + max_chars
        end: int | None = None

        # 1. Prefer a sentence boundary within [pos, limit_end].
        for i in range(limit_end - 1, pos - 1, -1):
            ch = normalized[i]
            if ch in _STANDALONE_SENTENCE_END:
                cand = i + 1
                while cand < limit_end and normalized[cand] in _CLOSING_PUNCT:
                    cand += 1
                if cand > pos:
                    end = cand
                    break
            elif ch in _WESTERN_SENTENCE_END:
                cand = i + 1
                while cand < limit_end and normalized[cand] in _CLOSING_PUNCT:
                    cand += 1
                if cand > pos and (cand == n or normalized[cand] == " "):
                    end = cand
                    break

        # 2. Fall back to a word boundary.
        if end is None:
            if limit_end < n and normalized[limit_end] == " ":
                end = limit_end
            else:
                ws = normalized.rfind(" ", pos, limit_end)
                if ws > pos:
                    end = ws

        # 3. Hard-split unbroken text (URLs, tokens, CJK without punctuation/spaces).
        if end is None:
            end = limit_end

        part = normalized[pos:end].strip()
        if part:
            yield part
        pos = end


def _open_voice_path(stack, raw, name, *, directory):
    if not isinstance(raw, str) or not raw or not raw.isprintable():
        raise ValueError(f"Invalid {name}.")
    path = Path(raw)
    if not path.is_absolute() or ".." in path.parts or (not directory and raw.endswith("/")):
        raise ValueError(f"Invalid {name} path.")
    # Resolve each component relative to the already-open parent. A renamed
    # parent or a replaced final component cannot redirect an existing handle.
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    try:
        walk = getattr(os, "O_PATH", os.O_RDONLY) | os.O_DIRECTORY | os.O_NOFOLLOW
        fd = os.open("/", walk)
        stack.callback(os.close, fd)
        for part in path.parent.parts[1:]:
            fd = os.open(part, walk, dir_fd=fd)
            stack.callback(os.close, fd)
        if directory:
            fd = os.open(path.name or ".", flags | os.O_DIRECTORY, dir_fd=fd)
            stack.callback(os.close, fd)
            if not os.access(".", os.X_OK, dir_fd=fd):
                raise ValueError(f"{name} must be searchable.")
        else:
            fd = os.open(path.name, flags, dir_fd=fd)
            stack.callback(os.close, fd)
            if not stat.S_ISREG(os.fstat(fd).st_mode):
                raise ValueError(f"{name} must be a readable regular file.")
    except OSError:
        raise ValueError(f"{name} must be readable and symlink-free.") from None
    return fd


@contextmanager
def _voice_handles(helper, directory):
    with ExitStack() as stack:
        script = _open_voice_path(stack, helper, "TELEGRAM_VOICE_HELPER", directory=False)
        work = _open_voice_path(stack, directory, "TELEGRAM_VOICE_DIR", directory=True)
        yield script, work


def validate_voice_paths(helper_raw: str, dir_raw: str) -> tuple[Path, Path]:
    """Check both paths at startup. Rendering obtains fresh handles at use."""
    with _voice_handles(helper_raw, dir_raw):
        return Path(helper_raw), Path(dir_raw)


class VoiceReplies:
    """One renderer at a time, independent of long polling and turn updates."""

    def __init__(
        self,
        helper: str,
        directory: str,
        api,
        chat_id: int,
        stop: threading.Event,
        *,
        max_chars: int | None = None,
        pace_s: float = VOICE_PACE_SECONDS,
    ):
        if max_chars is not None and (
            isinstance(max_chars, bool)
            or not isinstance(max_chars, int)
            or not (MIN_VOICE_MAX_CHARS <= max_chars <= MAX_VOICE_MAX_CHARS)
        ):
            raise ValueError(f"max_chars must be between {MIN_VOICE_MAX_CHARS} and {MAX_VOICE_MAX_CHARS}.")
        self._helper = helper
        self._directory = directory
        self._api = api
        self._chat_id = chat_id
        self._stop = stop
        self._max_chars: int | None = max_chars
        self._pace_s = max(0.0, float(pace_s))
        self._lock = threading.Lock()
        self._mode = "on"
        self._mute = threading.Event()
        self._pending: queue.Queue[tuple[str, str, threading.Event]] = queue.Queue(maxsize=2)
        self._thread = threading.Thread(target=self._run, name="tg-voice", daemon=True)
        self._thread.start()

    @property
    def mode(self) -> str:
        with self._lock:
            return self._mode

    @property
    def enabled(self) -> bool:
        with self._lock:
            return self._mode != "off"

    def ensure_max_chars(self) -> int:
        with self._lock:
            if self._max_chars is None:
                self._max_chars = load_voice_max_chars()
            return self._max_chars

    def set_mode(self, mode: str) -> str:
        if mode not in VOICE_MODES:
            raise ValueError(f"Unsupported voice mode: {mode!r}")
        if mode == "full":
            self.ensure_max_chars()
        with self._lock:
            if mode == "off":
                self._mute.set()
            elif self._mode == "off":
                # Previously queued work stays muted even after a quick off/on or off/full.
                self._mute = threading.Event()
            self._mode = mode
            return self._mode

    def enable(self, enabled: bool) -> None:
        self.set_mode("on" if enabled else "off")

    def submit(self, text: str) -> None:
        with self._lock:
            mode = self._mode
            mute = self._mute
        if mode != "off" and not self._stop.is_set() and not mute.is_set():
            try:
                self._pending.put_nowait((text, mode, mute))
            except queue.Full:
                print("telegram: voice busy, sent text only.", file=sys.stderr)

    def close(self) -> None:
        with self._lock:
            self._stop.set()
            self._mute.set()
        self._thread.join(timeout=1)

    def _wait_cancelable(self, seconds: float, mute: threading.Event) -> bool:
        """Sleep up to `seconds`; return True immediately if muted or stopped."""
        deadline = time.monotonic() + max(0.0, float(seconds))
        while True:
            if self._stop.is_set() or mute.is_set():
                return True
            rem = deadline - time.monotonic()
            if rem <= 0:
                return False
            if mute.wait(min(0.05, rem)):
                return True

    def _send_note(self, audio: bytes, mute: threading.Event) -> bool:
        """Upload one note; retry at most once on explicit bounded 429 (interruptible)."""
        try:
            self._api.send_voice(self._chat_id, audio)
            return True
        except TelegramError as error:
            if (
                error.code != 429
                or type(error.retry_after) is not int
                or not (0 < error.retry_after <= MAX_VOICE_RETRY_AFTER)
            ):
                raise
            if self._wait_cancelable(error.retry_after, mute):
                return False
            self._api.send_voice(self._chat_id, audio)
            return True

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                text, mode, mute = self._pending.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                if mute.is_set() or self._stop.is_set():
                    continue
                if mode == "full":
                    parts = split_voice_parts(text, self.ensure_max_chars())
                else:
                    parts = iter((text,))
                for idx, part in enumerate(parts):
                    if self._stop.is_set() or mute.is_set():
                        break
                    audio = self._render(part, mute)
                    if not audio or self._stop.is_set() or mute.is_set():
                        break
                    if idx > 0 and self._pace_s > 0:
                        if self._wait_cancelable(self._pace_s, mute):
                            break
                    if not self._send_note(audio, mute):
                        break
            except (OSError, ValueError, TimeoutError, subprocess.SubprocessError, TelegramError):
                print("telegram: voice unavailable, sent text only.", file=sys.stderr)
            finally:
                self._pending.task_done()

    def _render(self, text: str, mute: threading.Event) -> bytes | None:
        with _voice_handles(self._helper, self._directory) as (script, work), subprocess.Popen(
            [sys.executable, "-I", "-B", "-S", f"/dev/fd/{script}"],
            pass_fds=(script, work),
            env={"TELEGRAM_VOICE_DIR": self._directory, "LANG": "C.UTF-8"},
            cwd=f"/dev/fd/{work}", start_new_session=True,
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
        ) as proc, selectors.DefaultSelector() as pipes:
            deadline = time.monotonic() + 40
            data = memoryview(text.encode("utf-8"))
            audio = bytearray()
            try:
                # Read and write concurrently so a stalled helper cannot block
                # shutdown, and reject oversize output before buffering it all.
                os.set_blocking(proc.stdin.fileno(), False)
                pipes.register(proc.stdin, selectors.EVENT_WRITE)
                pipes.register(proc.stdout, selectors.EVENT_READ)
                while not self._stop.is_set() and not mute.is_set():
                    if time.monotonic() >= deadline:
                        raise TimeoutError
                    for key, _ in pipes.select(0.1):
                        if key.fileobj is proc.stdin:
                            data = data[os.write(key.fd, data):]
                            if not data:
                                pipes.unregister(proc.stdin)
                                proc.stdin.close()
                        else:
                            chunk = os.read(key.fd, min(65536, MAX_VOICE_BYTES + 1 - len(audio)))
                            if not chunk:
                                pipes.unregister(proc.stdout)
                            elif len(audio) + len(chunk) > MAX_VOICE_BYTES:
                                raise ValueError("Voice output too large")
                            else:
                                audio.extend(chunk)
                    if not pipes.get_map() and proc.poll() is not None:
                        if proc.returncode or not audio.startswith(b"OggS") or b"OpusHead" not in audio[:128]:
                            raise ValueError("Invalid voice output")
                        return bytes(audio)
                return None
            finally:
                if proc.returncode is None:
                    with suppress(ProcessLookupError):
                        os.killpg(proc.pid, signal.SIGKILL)
                    proc.wait()
