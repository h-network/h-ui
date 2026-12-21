#!/usr/bin/env python3
"""Offline interactive Web UI PoC demo against the scripted `h-agent` `6507f4a` fixture.

Usage:
    H_UI_AGENT_SOURCE=/path/to/h-agent-6507f4a python3 -s tools/demo_web.py [--bind 127.0.0.1:8787]

Starts the scripted single-serve backend (no real vendors), launches `h_ui.surfaces.web`
in isolated mode (`python3 -I`) with a fresh 32-byte base64url `H_UI_WEB_LAUNCH_TOKEN`,
waits for `READY` on stdout, prints the local launch URL once, and runs until Ctrl-C.
"""
from __future__ import annotations

import argparse
import base64
from contextlib import contextmanager
from dataclasses import dataclass, field
import os
from pathlib import Path
import secrets
import signal
import socket
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from tools.web_fixture import scripted_agent


@dataclass(frozen=True)
class DemoSession:
    bind: str
    origin: str
    launch_token: str = field(repr=False)
    launch_url: str = field(repr=False)
    process: subprocess.Popen[str] = field(repr=False)

    def __repr__(self) -> str:
        return f"DemoSession(bind={self.bind!r}, origin={self.origin!r})"

    def __str__(self) -> str:
        return self.__repr__()


def _pick_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return int(sock.getsockname()[1])


def _new_launch_token(backend_token: str) -> str:
    while True:
        tok = base64.urlsafe_b64encode(secrets.token_bytes(32)).decode("ascii").rstrip("=")
        if tok != backend_token:
            return tok


def _wait_ready(proc: subprocess.Popen[str], timeout_s: float) -> None:
    deadline = time.monotonic() + max(0.5, float(timeout_s))
    assert proc.stdout is not None
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            err = proc.stderr.read() if proc.stderr is not None else ""
            raise RuntimeError(f"h_ui.surfaces.web exited early ({proc.returncode}): {err.strip()}")
        line = proc.stdout.readline()
        if not line:
            continue
        if line.strip() == "READY":
            return
    raise TimeoutError("Timed out waiting for READY from h_ui.surfaces.web.")


@contextmanager
def launch_web_demo(*, bind: str | None = None, ready_timeout_s: float = 10.0):
    """Start scripted single-serve + `h_ui.surfaces.web` and yield `DemoSession` after `READY`."""
    chosen_bind = bind if bind else f"127.0.0.1:{_pick_loopback_port()}"
    with scripted_agent() as backend, tempfile.TemporaryDirectory() as state_root:
        launch_token = _new_launch_token(backend.token)
        boot = (
            "import runpy, sys\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "runpy.run_module('h_ui.surfaces.web', run_name='__main__')\n"
        )
        env = {
            "PATH": os.environ.get("PATH", ""),
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            "XDG_STATE_HOME": state_root,
            "H_UI_WEB_BIND": chosen_bind,
            "BACKEND_URL": backend.url,
            "BACKEND_TOKEN": backend.token,
            "H_UI_WEB_LAUNCH_TOKEN": launch_token,
        }
        proc = subprocess.Popen(
            [sys.executable, "-I", "-c", boot],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            _wait_ready(proc, ready_timeout_s)
            origin = f"http://{chosen_bind}"
            yield DemoSession(
                bind=chosen_bind,
                origin=origin,
                launch_token=launch_token,
                launch_url=f"{origin}/#launch={launch_token}",
                process=proc,
            )
        finally:
            try:
                if proc.poll() is None:
                    proc.send_signal(signal.SIGTERM)
                    try:
                        proc.wait(timeout=5.0)
                    except subprocess.TimeoutExpired:
                        proc.kill()
                        proc.wait(timeout=2.0)
            finally:
                for pipe in (proc.stdin, proc.stdout, proc.stderr):
                    if pipe is not None:
                        try:
                            pipe.close()
                        except OSError:
                            pass


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the offline embedded Web UI PoC against scripted single-serve.")
    parser.add_argument("--bind", default=None, help="Explicit loopback bind (e.g. 127.0.0.1:8787).")
    args = parser.parse_args(argv)

    stop = False

    def _handle_sig(_signum, _frame) -> None:
        nonlocal stop
        stop = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, _handle_sig)

    try:
        with launch_web_demo(bind=args.bind) as session:
            print("h-ui Web UI PoC ready (scripted backend; no real inference).", flush=True)
            print(f"Open locally within 120s: {session.launch_url}", flush=True)
            print("Press Ctrl-C to stop.", flush=True)
            while not stop and session.process.poll() is None:
                time.sleep(0.2)
    except KeyboardInterrupt:
        return 0
    except Exception as exc:
        print(f"demo_web: {exc}", file=sys.stderr, flush=True)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
