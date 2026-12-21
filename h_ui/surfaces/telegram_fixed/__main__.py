"""Entry point: `PYTHONPATH=<h-ui> python3 -s -m h_ui.surfaces.telegram_fixed`.

Exit codes:
- 0: normal shutdown (SIGINT / SIGTERM)
- 2: invalid environment configuration or backend startup failure
- 1: Telegram API startup or fatal polling failure
"""
from __future__ import annotations

import signal
import sys
import threading

from h_ui.surfaces.telegram.api import TelegramApi, TelegramError

from .adapter import FixedAgentClient, FixedBackendError
from .config import FixedConfigError, load_fixed_config
from .state import state_file_path
from .surface import FixedTelegramSurface


def main() -> int:
    try:
        config = load_fixed_config()
    except FixedConfigError as exc:
        print(f"h-ui telegram_fixed: {exc}", file=sys.stderr)
        return 2

    client = FixedAgentClient(config.backend_url, config.backend_token)
    try:
        caps = client.capabilities()
    except FixedBackendError as exc:
        print(f"h-ui telegram_fixed: backend unavailable ({exc})", file=sys.stderr)
        return 2

    stop = threading.Event()
    try:
        api_kwargs = {"api_base": config.telegram_api_base} if config.telegram_api_base else {}
        api = TelegramApi(config.telegram_bot_token, stop, **api_kwargs)
    except (TelegramError, ValueError) as exc:
        print(f"h-ui telegram_fixed: {exc}", file=sys.stderr)
        return 1

    state_path = (
        state_file_path(
            config.state_dir,
            bot_id=api.bot_id,
            provider=caps.provider,
            session=caps.session,
            chat_id=config.allowed_chat_id,
        )
        if config.state_dir is not None
        else None
    )
    surface = FixedTelegramSurface(
        api,
        client,
        caps,
        config.allowed_chat_id,
        stop,
        state_path=state_path,
    )

    def _on_signal(_signum, _frame) -> None:
        stop.set()
        api.abort_poll()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _on_signal)
        except (ValueError, OSError):
            pass

    print(
        f"h-ui telegram_fixed · {caps.provider} ({caps.session}) · Ctrl+C to stop",
        flush=True,
    )
    try:
        surface.run_polling()
        return 0
    except KeyboardInterrupt:
        return 0
    except TelegramError as exc:
        print(f"h-ui telegram_fixed: {exc}", file=sys.stderr)
        return 1
    finally:
        surface.stop(timeout_s=2.0)


if __name__ == "__main__":
    sys.exit(main())
