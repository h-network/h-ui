"""Entry point: `python3 -s -m h_ui.surfaces.telegram` (env-only, ignores `sys.argv`).

Exit codes:
- 0: normal shutdown (`SIGINT` / `SIGTERM`)
- 2: invalid environment configuration or backend startup/auth/capability error
- 1: Telegram API startup or fatal polling error
"""
from __future__ import annotations

import queue
import signal
import sys
import threading

from h_ui.core import Adapter, Controller, ControllerError
from h_ui.surfaces.telegram_fixed.config import FixedConfigError, load_fixed_config

from .api import TelegramApi, TelegramError
from .config import load_voice_config, load_voice_max_chars
from .surface import TelegramSurface, TurnStartGate


def _enable_line_buffering() -> None:
    for stream in (sys.stdout, sys.stderr):
        reconfigure = getattr(stream, "reconfigure", None)
        if callable(reconfigure):
            try:
                reconfigure(line_buffering=True)
            except (OSError, ValueError):
                pass


def main() -> int:
    _enable_line_buffering()

    try:
        config = load_fixed_config()
        voice_config = load_voice_config()
    except FixedConfigError as exc:
        print(f"h-ui telegram: {exc}", file=sys.stderr, flush=True)
        return 2

    if config.state_dir is None:
        print("h-ui telegram: cannot resolve private state directory.", file=sys.stderr, flush=True)
        return 2

    stop = threading.Event()
    try:
        api_kwargs = {"api_base": config.telegram_api_base} if config.telegram_api_base else {}
        api = TelegramApi(config.telegram_bot_token, stop, **api_kwargs)
    except TelegramError as exc:
        print(f"h-ui telegram: {exc}", file=sys.stderr, flush=True)
        return 1

    events: queue.Queue = queue.Queue()
    state_dir = config.state_dir.parent / "telegram"
    gate = TurnStartGate()
    try:
        adapter = Adapter(config.backend_url, config.backend_token)
        controller = Controller(
            adapter,
            chat_id=str(config.allowed_chat_id),
            bot_id=api.bot_id,
            state_dir=state_dir,
            emit=events.put,
            before_submit=gate.wait,
        )
    except ControllerError as exc:
        print(f"h-ui telegram: {exc.message}", file=sys.stderr, flush=True)
        return 2
    except OSError:
        print("h-ui telegram: backend initialization failed.", file=sys.stderr, flush=True)
        return 2

    voice = None
    if voice_config:
        from .voice import VoiceReplies
        voice_max_chars = load_voice_max_chars()
        voice = VoiceReplies(*voice_config, api, config.allowed_chat_id, stop, max_chars=voice_max_chars)
    surface = TelegramSurface(api, controller, config.allowed_chat_id, events, stop, start_gate=gate, voice=voice)

    def _on_signal(_signum, _frame) -> None:
        stop.set()
        api.abort_poll()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _on_signal)
        except (ValueError, OSError):
            pass

    print("h-ui telegram · ready · Ctrl+C to stop", flush=True)
    try:
        surface.run_polling()
        return 0
    except KeyboardInterrupt:
        return 0
    except TelegramError as exc:
        print(f"h-ui telegram: {exc}", file=sys.stderr, flush=True)
        return 1
    finally:
        surface.stop(timeout_s=3.0)


if __name__ == "__main__":
    sys.exit(main())
