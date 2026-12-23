"""Env-only embedded launch. No launch URL, request logging or CLI overrides."""
import errno
import os
import signal
import sys
import threading

from h_ui.core import ControllerError
from .policy import Config
from .server import Server


def main():
    stop = threading.Event()
    for sig in (signal.SIGTERM, signal.SIGINT):
        signal.signal(sig, lambda *_: stop.set())
    try:
        try:
            config = Config.load(os.environ)
            for name in ("BACKEND_TOKEN", "H_UI_WEB_LAUNCH_TOKEN"):
                os.environ.pop(name, None)
            server = Server(config)
            del config
        except OSError as exc:
            if exc.errno == errno.EADDRINUSE:
                print("Web UI port in use.", file=sys.stderr)
            return 1
        except (KeyError, ValueError, ControllerError):
            return 2
        try:
            if not stop.is_set():
                server.session.ready()
                print("READY", flush=True)
            while not stop.is_set():
                server.handle_request()
                if server.connection.feed.closed:
                    return 1
        finally:
            server.close()
        return 0
    except Exception:
        return 1


if __name__ == "__main__":
    sys.exit(main())
