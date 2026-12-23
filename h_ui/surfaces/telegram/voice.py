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

from .api import TelegramError

MAX_VOICE_BYTES = 50 * 1024 * 1024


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

    def __init__(self, helper: str, directory: str, api, chat_id: int, stop: threading.Event):
        self._helper = helper
        self._directory = directory
        self._api = api
        self._chat_id = chat_id
        self._stop = stop
        self._mute = threading.Event()
        self._pending = queue.Queue(maxsize=2)
        self._thread = threading.Thread(target=self._run, name="tg-voice", daemon=True)
        self._thread.start()

    @property
    def enabled(self) -> bool:
        return not self._mute.is_set()

    def enable(self, enabled: bool) -> None:
        if not enabled:
            self._mute.set()
        elif not self.enabled:
            # Previously queued work stays muted even after a quick off/on.
            self._mute = threading.Event()

    def submit(self, text: str) -> None:
        if self.enabled and not self._stop.is_set():
            try:
                self._pending.put_nowait((text, self._mute))
            except queue.Full:
                print("telegram: voice busy, sent text only.", file=sys.stderr)

    def close(self) -> None:
        self._stop.set()
        self._thread.join(timeout=1)

    def _run(self) -> None:
        while not self._stop.is_set():
            try:
                text, mute = self._pending.get(timeout=0.2)
            except queue.Empty:
                continue
            try:
                if not mute.is_set():
                    audio = self._render(text, mute)
                    if audio and not self._stop.is_set() and not mute.is_set():
                        self._api.send_voice(self._chat_id, audio)
            except (OSError, ValueError, subprocess.SubprocessError, TelegramError):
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
