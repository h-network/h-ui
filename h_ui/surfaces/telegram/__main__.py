"""Run the h-ui Telegram PoC surface against a configured backend (`python -m h_ui.surfaces.telegram`)."""
from __future__ import annotations

import argparse
import os
from pathlib import Path
import queue
import signal
import sys
import threading

from h_ui.config import ConfigError, load_config
from h_ui.core import Controller, UiError
from h_ui.surfaces.telegram.api import TelegramApi, TelegramError
from h_ui.surfaces.telegram.surface import TelegramSurface


def _state_dir() -> Path:
    base = Path(os.environ.get("XDG_STATE_HOME", ""))
    if not base.is_absolute():
        base = Path.home() / ".local" / "state"
    return base / "h-ui"


def _build_adapter(backend_cfg, *, scope: str):
    if backend_cfg.kind == "agent":
        from h_ui.adapters.agent_v1 import AgentV1

        return AgentV1(backend_cfg, scope=scope)
    if backend_cfg.kind == "mesh":
        try:
            from h_ui.adapters.mesh_v2 import MeshV2
        except ImportError as exc:
            raise UiError("mesh_v2 adapter is not yet available in this checkout.") from exc
        return MeshV2(backend_cfg, scope=scope)
    raise ConfigError(f"Unsupported backend kind: {backend_cfg.kind}")


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        prog="python -m h_ui.surfaces.telegram",
        description="Run the h-ui Telegram PoC surface against a real h-agent or h-mesh service.",
    )
    parser.add_argument("--config", type=Path, default=None, help="Path to private 0600 telegram.env config file")
    parser.add_argument("--state-dir", type=Path, default=None, help="Override state directory (default: $XDG_STATE_HOME/h-ui)")
    parser.add_argument("--scope", default="default", help="Deployment scope namespace for local state isolation")
    args = parser.parse_args(argv)

    try:
        config = load_config(args.config)
        adapter = _build_adapter(config.backend, scope=args.scope)
    except (ConfigError, UiError, OSError) as exc:
        print(f"h-ui telegram: {exc}", file=sys.stderr)
        return 2

    stop = threading.Event()
    events: queue.Queue = queue.Queue()
    api = TelegramApi(config.telegram.bot_token, stop)
    allowed_owners = frozenset(str(cid) for cid in config.telegram.allowed_chat_ids if cid > 0)
    alert_recipients = tuple(str(cid) for cid in sorted(config.telegram.alert_chat_ids) if cid > 0)
    controller = Controller(
        adapter,
        state_dir=args.state_dir or _state_dir(),
        surface_id=f"telegram:{api.bot_id}",
        allowed_owners=allowed_owners,
        emit=events.put,
        alert_recipients=alert_recipients,
    )
    surface = TelegramSurface(api, controller, config.telegram.allowed_chat_ids, events, stop)

    def _on_signal(_signum, _frame) -> None:
        stop.set()
        api.abort_poll()

    for sig in (signal.SIGINT, signal.SIGTERM):
        try:
            signal.signal(sig, _on_signal)
        except (ValueError, OSError):
            pass

    print(f"h-ui telegram · {config.backend.kind} · Ctrl+C to stop", flush=True)
    try:
        surface.run_polling()
        return 0
    except KeyboardInterrupt:
        return 0
    except TelegramError:
        print("h-ui telegram: check the bot token, webhook, and competing pollers.", file=sys.stderr)
        return 1
    finally:
        surface.stop()


if __name__ == "__main__":
    sys.exit(main())
