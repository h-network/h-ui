"""Env-only runner for `h_ui.surfaces.telegram_office` (`mesh_v2` + `core` + `TelegramSurface`).

Exit codes:
- 0: normal shutdown (`SIGINT` / `SIGTERM`)
- 2: invalid environment configuration, TLS/CA failure, auth/capability rejection, or backend timeout
- 1: Telegram API startup or fatal polling error
"""
from __future__ import annotations

import queue
import signal
import ssl
import sys
import threading
import time
from typing import Mapping

from h_ui.adapters._http import HTTPError
from h_ui.adapters.mesh_v2 import MeshV2
from h_ui.config import ConfigError
from h_ui.core import Controller, UiError
from h_ui.surfaces.telegram.api import TelegramApi, TelegramError
from h_ui.surfaces.telegram.surface import TelegramSurface

from .config import load_office_config

_TRANSIENT_HTTP_STATUSES = frozenset({502, 503, 504})
_NON_TRANSIENT_OS_ERRORS = (
    ssl.SSLError,
    FileNotFoundError,
    IsADirectoryError,
    PermissionError,
)


def _enable_line_buffering() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(line_buffering=True)
            except (OSError, ValueError):
                pass


def _is_transient_backend_error(exc: Exception) -> bool:
    if isinstance(exc, HTTPError):
        return exc.status in _TRANSIENT_HTTP_STATUSES
    if isinstance(exc, UiError):
        return str(exc) == "Backend connection interrupted."
    if isinstance(exc, _NON_TRANSIENT_OS_ERRORS):
        return False
    return isinstance(exc, OSError)


def wait_for_backend(
    adapter: MeshV2,
    stop: threading.Event,
    *,
    timeout_s: float = 30.0,
    initial_backoff: float = 0.25,
    max_backoff: float = 2.0,
) -> bool:
    """Wait for the office backend to become ready, retrying transient startup errors.

    Returns `True` once discovery succeeds, or `False` if `stop` is triggered first.
    Non-transient errors (e.g. HTTP 401/403 or invalid office capabilities) fail immediately.
    """
    deadline = time.monotonic() + max(0.0, float(timeout_s))
    delay = max(0.02, float(initial_backoff))
    cap = max(delay, float(max_backoff))
    announced = False

    while not stop.is_set():
        try:
            adapter.list_targets()
            return True
        except Exception as exc:
            if not _is_transient_backend_error(exc):
                raise
            if stop.is_set():
                return False
            remaining = deadline - time.monotonic()
            if remaining <= 0:
                raise
            if not announced:
                print("h-ui telegram_office: waiting for backend…", file=sys.stderr, flush=True)
                announced = True
            if stop.wait(min(delay, remaining)):
                return False
            delay = min(delay * 2.0, cap)
    return False


def run_office(
    environ: Mapping[str, str] | None = None,
    *,
    startup_timeout: float = 30.0,
    initial_backoff: float = 0.25,
    max_backoff: float = 2.0,
    poll_timeout: int = 25,
    install_signals: bool = True,
    stop_event: threading.Event | None = None,
) -> int:
    """Run the full h-mesh office Telegram surface from environment variables only."""
    _enable_line_buffering()

    try:
        office_cfg = load_office_config(environ)
    except ConfigError as exc:
        print(f"h-ui telegram_office: {exc}", file=sys.stderr, flush=True)
        return 2

    cfg = office_cfg.config
    try:
        adapter = MeshV2(cfg.backend, scope=office_cfg.scope)
    except (ConfigError, UiError, OSError) as exc:
        print(f"h-ui telegram_office: backend configuration failed ({type(exc).__name__}).", file=sys.stderr, flush=True)
        return 2

    stop = stop_event if stop_event is not None else threading.Event()
    api_ref: list[TelegramApi] = []

    if install_signals:
        def _on_signal(_signum, _frame) -> None:
            stop.set()
            if api_ref:
                api_ref[0].abort_poll()

        for sig in (signal.SIGINT, signal.SIGTERM):
            try:
                signal.signal(sig, _on_signal)
            except (ValueError, OSError):
                pass

    try:
        ready = wait_for_backend(
            adapter,
            stop,
            timeout_s=startup_timeout,
            initial_backoff=initial_backoff,
            max_backoff=max_backoff,
        )
    except (UiError, OSError) as exc:
        msg = str(exc) if isinstance(exc, UiError) else "Backend unreachable."
        print(f"h-ui telegram_office: backend unavailable ({msg})", file=sys.stderr, flush=True)
        return 2

    if not ready or stop.is_set():
        return 0

    try:
        api = TelegramApi(
            cfg.telegram.bot_token,
            stop,
            api_base=office_cfg.telegram_api_base,
        )
    except TelegramError as exc:
        print(f"h-ui telegram_office: {exc}", file=sys.stderr, flush=True)
        return 1
    api_ref.append(api)

    events: queue.Queue = queue.Queue()
    allowed_owners = frozenset(str(cid) for cid in cfg.telegram.allowed_chat_ids if cid > 0)
    alert_recipients = tuple(str(cid) for cid in sorted(cfg.telegram.alert_chat_ids) if cid > 0)
    try:
        controller = Controller(
            adapter,
            state_dir=office_cfg.state_dir,
            surface_id=f"telegram:{api.bot_id}",
            allowed_owners=allowed_owners,
            emit=events.put,
            alert_recipients=alert_recipients,
        )
    except (UiError, OSError) as exc:
        print(f"h-ui telegram_office: controller initialization failed ({exc})", file=sys.stderr, flush=True)
        return 2

    surface = TelegramSurface(api, controller, cfg.telegram.allowed_chat_ids, events, stop)

    print(f"h-ui telegram_office · mesh ({office_cfg.scope}) · ready", flush=True)
    try:
        surface.run_polling(poll_timeout=poll_timeout)
        return 0
    except KeyboardInterrupt:
        return 0
    except TelegramError:
        print(
            "h-ui telegram_office: Telegram error (check bot token, webhook, and competing pollers).",
            file=sys.stderr,
            flush=True,
        )
        return 1
    finally:
        surface.stop(timeout_s=3.0)


def main() -> int:
    """CLI entrypoint that ignores `sys.argv` completely and reads environment only."""
    return run_office()
