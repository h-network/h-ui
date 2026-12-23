"""Env-only entry point: `python3 -I -m h_ui.surfaces.telegram_office` (ignores `sys.argv`).

Exit codes:
- 0: normal shutdown (`SIGINT` / `SIGTERM`)
- 2: invalid environment, auth/role/incompatible office, TLS error, or unsafe state (immediate)
- 1: exhausted 30 s transient startup retry budget, duplicate poller lease, or fatal Telegram/runtime error
"""
from __future__ import annotations

import queue
import random
import signal
import sys
import threading
import time

from h_ui.office import Adapter, Controller, OfficeError
from h_ui.surfaces.telegram.api import TelegramApi, TelegramError

from .config import OfficeConfigError, load_office_config
from .lease import PollerLease, PollerLeaseError
from .surface import OfficeStartGate, OfficeTelegramSurface

STARTUP_RETRY_BUDGET_S = 30.0


def _enable_line_buffering() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(line_buffering=True)
            except (OSError, ValueError):
                pass


def _connect_with_retry(
    adapter: Adapter,
    *,
    chat_id: str,
    bot_id: str,
    state_dir,
    emit,
    before_submit,
    stop: threading.Event,
    budget_s: float = STARTUP_RETRY_BUDGET_S,
) -> Controller:
    deadline = time.monotonic() + max(0.0, float(budget_s))
    delay = 0.25
    while True:
        try:
            return Controller(
                adapter,
                chat_id=chat_id,
                bot_id=bot_id,
                state_dir=state_dir,
                emit=emit,
                before_submit=before_submit,
            )
        except OfficeError as exc:
            if not exc.retryable:
                raise
            rem = deadline - time.monotonic()
            if stop.is_set() or rem <= 0:
                raise OfficeError("startup_timeout", "Office backend remained unavailable after startup retries.") from None
            sleep_for = min(rem, delay * (0.8 + 0.4 * random.random()))
            stop.wait(sleep_for)
            if stop.is_set():
                raise OfficeError("interrupted", "Interrupted during startup.") from None
            delay = min(delay * 2.0, 4.0)


def main(*, startup_budget_s: float = STARTUP_RETRY_BUDGET_S) -> int:
    _enable_line_buffering()

    try:
        config = load_office_config()
    except OfficeConfigError as exc:
        print(f"h-ui telegram_office: {exc}", file=sys.stderr, flush=True)
        return 2

    stop = threading.Event()
    try:
        api_kwargs = {"api_base": config.telegram_api_base} if config.telegram_api_base else {}
        api = TelegramApi(config.telegram_bot_token, stop, **api_kwargs)
    except (TelegramError, ValueError) as exc:
        print(f"h-ui telegram_office: {exc}", file=sys.stderr, flush=True)
        return 1

    def _on_signal(_signum, _frame) -> None:
        stop.set()
        api.abort_poll()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _on_signal)
        except (ValueError, OSError):
            pass

    try:
        lease = PollerLease(config.state_dir, api.bot_id)
    except PollerLeaseError as exc:
        print(f"h-ui telegram_office: {exc}", file=sys.stderr, flush=True)
        return 1

    surface: OfficeTelegramSurface | None = None
    try:
        events: queue.Queue = queue.Queue()
        gate = OfficeStartGate()
        try:
            adapter = Adapter(
                config.backend_url,
                config.backend_token,
                ca_file=config.backend_ca_file,
                participant=config.participant,
                expected_office=config.scope,
            )
            controller = _connect_with_retry(
                adapter,
                chat_id=str(config.allowed_chat_id),
                bot_id=api.bot_id,
                state_dir=config.state_dir,
                emit=events.put,
                before_submit=gate.wait,
                stop=stop,
                budget_s=startup_budget_s,
            )
        except OfficeError as exc:
            if exc.code == "interrupted":
                return 0
            print(f"h-ui telegram_office: {exc.message}", file=sys.stderr, flush=True)
            return 1 if exc.code == "startup_timeout" else 2

        voice = None
        if config.voice_helper is not None and config.voice_dir is not None:
            from h_ui.surfaces.telegram.voice import VoiceReplies

            voice = VoiceReplies(str(config.voice_helper), str(config.voice_dir), api, config.allowed_chat_id, stop)
        surface = OfficeTelegramSurface(
            api,
            controller,
            config.allowed_chat_id,
            events,
            stop,
            alert_push=config.alert_push,
            start_gate=gate,
            voice=voice,
        )
        print("h-ui telegram_office · ready · Ctrl+C to stop", flush=True)
        try:
            surface.run_polling()
        except KeyboardInterrupt:
            return 0
        except TelegramError as exc:
            print(f"h-ui telegram_office: {exc}", file=sys.stderr, flush=True)
            return 1
        if surface.fatal_error:
            print(f"h-ui telegram_office: {surface.fatal_error}", file=sys.stderr, flush=True)
            return 1
        return 0
    finally:
        if surface is not None:
            surface.stop(timeout_s=3.0)
        lease.release()


if __name__ == "__main__":
    sys.exit(main())
