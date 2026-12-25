#!/usr/bin/env python3
"""Run a temporary scripted Web demo on loopback or the approved demo LAN."""
from __future__ import annotations

import argparse
import math
import select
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
from tools.web_demo_server import DEMO_LAUNCH_WINDOW_S, TLSRequired, demo_address
from h_ui.surfaces.web.policy import address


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
        tok = secrets.token_urlsafe(32)
        if tok != backend_token:
            return tok


def _wait_ready(proc: subprocess.Popen[str], timeout_s: float) -> None:
    assert proc.stdout is not None
    if not select.select([proc.stdout], [], [], timeout_s)[0] or proc.stdout.readline() != "READY\n":
        raise RuntimeError("Demo listener failed to start.")


@contextmanager
def launch_web_demo(*, bind=None, demo_bind=None, tls=False, ready_timeout_s=20.0,
                    attachment_demo=False, office_demo=False, swap_demo=False):
    """Keep the one-time launch link private until the scripted child is ready."""
    if bind is not None:
        address(bind)
        if demo_bind is not None:
            raise ValueError("Choose one bind")
    if demo_bind is not None:
        demo_address(demo_bind, tls=tls)
    chosen_bind = demo_bind or bind or f"127.0.0.1:{_pick_loopback_port()}"
    if office_demo:
        from tools.web_office_fixture import FakeOffice
        backend_context = FakeOffice(attachment_demo=attachment_demo, swap_demo=swap_demo)
    else:
        backend_context = scripted_agent(attachment_demo=attachment_demo)
    with backend_context as backend, tempfile.TemporaryDirectory() as state_root:
        launch_token = _new_launch_token(backend.token)
        boot = (
            "import sys\n"
            f"sys.path.insert(0, {str(ROOT)!r})\n"
            "from tools.web_demo_server import serve\n"
            "sys.exit(serve(sys.argv[1], sys.argv[2] == 'tls'))\n"
        )
        env = {
            "PATH": os.environ.get("PATH", ""),
            "LANG": os.environ.get("LANG", "C.UTF-8"),
            "XDG_STATE_HOME": state_root,
            "BACKEND_URL": backend.url,
            "BACKEND_TOKEN": backend.token,
            "H_UI_WEB_LAUNCH_TOKEN": launch_token,
        }
        proc = subprocess.Popen(
            [sys.executable, "-I", "-c", boot, chosen_bind, "tls" if tls else "http"],
            env=env,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            text=True,
        )
        try:
            _wait_ready(proc, ready_timeout_s)
            origin = ("https://" if tls else "http://") + chosen_bind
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
    parser = argparse.ArgumentParser(description="Run the offline embedded Web UI PoC against scripted services.")
    addresses = parser.add_mutually_exclusive_group()
    addresses.add_argument("--bind", help="Explicit loopback bind.")
    addresses.add_argument("--demo-bind", help="Literal LAN address and port (requires --tls), or loopback for local checks.")
    parser.add_argument("--tls", action="store_true", help="Generate an ephemeral self-signed certificate with openssl.")
    parser.add_argument("--attachments", action="store_true", help="Enable the scripted attachment states and responses.")
    parser.add_argument("--office", action="store_true", help="Run the scripted office mode.")
    parser.add_argument("--swap", action="store_true", help="Seed the office port-switch states.")
    parser.add_argument("--max-minutes", type=float, default=120, help="Lifetime in minutes (default 120).")
    args = parser.parse_args(argv)

    if not math.isfinite(args.max_minutes * 60) or args.max_minutes <= 0:
        parser.error("--max-minutes must be positive and finite")
    stop = False

    def _handle_sig(_signum, _frame) -> None:
        nonlocal stop
        stop = True

    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, _handle_sig)

    try:
        with launch_web_demo(bind=args.bind, demo_bind=args.demo_bind, tls=args.tls,
                             attachment_demo=args.attachments, office_demo=args.office or args.swap,
                             swap_demo=args.swap) as session:
            if stop:
                return 0
            deadline = time.monotonic() + 60 * args.max_minutes
            mode = "HTTPS (self-signed certificate)" if args.tls else "plain HTTP (unencrypted)"
            print(f"DEMO / {mode} / scripted replies only / no inference or tools.", flush=True)
            window = min(args.max_minutes, DEMO_LAUNCH_WINDOW_S / 60)
            print(f"Open privately within {window:g} minutes: {session.launch_url}", flush=True)
            print(f"Stops in {args.max_minutes:g} minutes or on Ctrl-C.", flush=True)
            while not stop and time.monotonic() < deadline:
                if session.process.poll() is not None:
                    return 1
                time.sleep(.2)
    except TLSRequired as exc:
        parser.error(str(exc))
    except KeyboardInterrupt:
        return 0
    except Exception:
        print("Demo startup failed. Check bind, fixture, port and TLS prerequisites.", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
