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
from contextlib import suppress

from .api import TelegramError

MAX_VOICE_BYTES = 50 * 1024 * 1024


def _check_symlink_free(path: Path, name: str) -> os.stat_result:
    cur = Path(path.anchor)
    for part in path.parts[1:]:
        if part in ("", ".", ".."):
            raise ValueError(f"Invalid {name} path.")
        cur = cur / part
        try:
            st = os.lstat(cur)
        except OSError:
            raise ValueError(f"{name} does not exist or is not accessible.") from None
        if stat.S_ISLNK(st.st_mode):
            raise ValueError(f"{name} must be symlink-free.")
    try:
        st = os.lstat(path)
    except OSError:
        raise ValueError(f"{name} does not exist or is not accessible.") from None
    if stat.S_ISLNK(st.st_mode):
        raise ValueError(f"{name} must be symlink-free.")
    return st


def validate_voice_paths(helper_raw: str, dir_raw: str) -> tuple[Path, Path]:
    """Validate voice helper (readable regular file, no +x needed) and dir without following symlinks."""
    if not isinstance(helper_raw, str) or not helper_raw or not isinstance(dir_raw, str) or not dir_raw:
        raise ValueError("Set both TELEGRAM_VOICE_HELPER and TELEGRAM_VOICE_DIR to valid absolute paths.")
    for val, name in ((helper_raw, "TELEGRAM_VOICE_HELPER"), (dir_raw, "TELEGRAM_VOICE_DIR")):
        if "\n" in val or "\r" in val or "\x00" in val or not val.isprintable():
            raise ValueError(f"Invalid {name}.")
    helper = Path(helper_raw)
    directory = Path(dir_raw)
    if not helper.is_absolute() or not directory.is_absolute():
        raise ValueError("TELEGRAM_VOICE_HELPER and TELEGRAM_VOICE_DIR must be absolute paths.")
    if ".." in helper.parts or ".." in directory.parts:
        raise ValueError("TELEGRAM_VOICE_HELPER and TELEGRAM_VOICE_DIR must not contain '..'.")

    st_helper = _check_symlink_free(helper, "TELEGRAM_VOICE_HELPER")
    if not stat.S_ISREG(st_helper.st_mode):
        raise ValueError("TELEGRAM_VOICE_HELPER must be a readable regular file.")
    open_flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        fd = os.open(helper, open_flags)
    except OSError:
        raise ValueError("TELEGRAM_VOICE_HELPER must be a readable regular file.") from None
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise ValueError("TELEGRAM_VOICE_HELPER must be a readable regular file.")
    finally:
        os.close(fd)

    st_dir = _check_symlink_free(directory, "TELEGRAM_VOICE_DIR")
    if not stat.S_ISDIR(st_dir.st_mode):
        raise ValueError("TELEGRAM_VOICE_DIR must be an existing directory.")
    dir_flags = os.O_RDONLY | getattr(os, "O_DIRECTORY", 0) | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_CLOEXEC", 0)
    try:
        dfd = os.open(directory, dir_flags)
    except OSError:
        raise ValueError("TELEGRAM_VOICE_DIR must be an existing directory.") from None
    try:
        if not stat.S_ISDIR(os.fstat(dfd).st_mode):
            raise ValueError("TELEGRAM_VOICE_DIR must be an existing directory.")
    finally:
        os.close(dfd)

    return helper, directory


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
        # Re-validate symlink-free identity and file type right before reopening by name.
        helper, directory = validate_voice_paths(self._helper, self._directory)
        with subprocess.Popen(
            [sys.executable, "-I", "-B", "-S", str(helper)],
            env={"TELEGRAM_VOICE_DIR": str(directory), "LANG": "C.UTF-8"},
            cwd=str(directory), start_new_session=True,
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
