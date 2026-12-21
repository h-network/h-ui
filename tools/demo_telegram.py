#!/usr/bin/env python3
"""Offline real-rendering QA demo for the full `h-agent` Telegram client (`h_ui.surfaces.telegram`).

Lives strictly under `tools/` (never in the shipped `h_ui` package).
Boots:
- Real loopback Bot API server (`LoopbackBotApiServer`, fake token, zero real Telegram traffic)
- Real loopback expanded `h-agent` (`6507f4a`) HTTP/SSE server (or connects via `--backend-url`)
- Real `h_ui.core.Adapter` + `Controller` + `h_ui.surfaces.telegram.TelegramSurface`

Prints a deterministic transcript rendered from the real recorded Bot API HTTP calls.
"""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
from typing import Any
from urllib.parse import parse_qs, urlsplit

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h_ui.core import Adapter, Controller
from h_ui.surfaces.telegram.api import TelegramApi
from h_ui.surfaces.telegram.surface import TelegramSurface, TurnStartGate
from tools.demo_telegram_fixed import LoopbackBotApiServer

_API = "/api/v1"
DEMO_BOT_TOKEN = "424242:OFFLINE_FULL_DEMO_TOKEN_NOT_REAL"
DEMO_BACKEND_TOKEN = "offline-full-demo-backend-token"
DEMO_CHAT_ID = 1001
UNAUTHORIZED_CHAT_ID = 9999


class LoopbackExpandedAgentServer:
    """Real loopback HTTP/SSE server implementing the `6507f4a` expanded single-serve contract."""

    def __init__(self, *, token: str = DEMO_BACKEND_TOKEN) -> None:
        self.token = token
        self._lock = threading.Lock()
        self._run_seq = 0
        self._runs: dict[str, dict[str, Any]] = {}
        self.history_rows: list[dict[str, str]] = [
            {
                "run_id": f"{1:032x}",
                "prompt": "CLI turn: check OSPF area 0",
                "response": "Area 0 neighbors are FULL.",
                "completed_at": "2026-12-21T10:00:00Z",
            }
        ]
        self.recorded_posts: list[dict[str, Any]] = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format, *_args):
                return

            def _reply_json(self, code: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def _authed(self) -> bool:
                if self.headers.get("Authorization") != f"Bearer {outer.token}":
                    self._reply_json(401, {"error": {"code": "unauthorized"}})
                    return False
                return True

            def do_GET(self):
                parts = urlsplit(self.path)
                path = parts.path
                query = parse_qs(parts.query)
                if path == "/healthz":
                    self._reply_json(200, {"ok": True})
                    return
                if not self._authed():
                    return
                if path == f"{_API}/capabilities":
                    self._reply_json(
                        200,
                        {
                            "mode": "standalone",
                            "session": "research",
                            "provider": "claude",
                            "limits": {
                                "prompt_bytes": 65536,
                                "body_bytes": 131072,
                                "history": {
                                    "turns": {"default": 3, "max": 64},
                                    "budget_bytes": {"default": 30720, "max": 1048576},
                                    "age_seconds": {"default": None, "max": 86399999913600},
                                },
                            },
                            "settings": {
                                "skip_permissions": True,
                                "mcp_injection": True,
                                "capture": False,
                                "idle_compaction": False,
                                "claude_tools": ["Bash", "Read", "Write"],
                                "local_endpoint": False,
                                "startup_profile": "default",
                            },
                            "providers": {
                                "claude": {
                                    "installed": True,
                                    "available": True,
                                    "streaming": "delta+message",
                                    "efforts": ["", "low", "medium", "high", "xhigh", "max"],
                                    "model": {
                                        "allowed": None,
                                        "preferences": [{"model": "claude-sonnet"}],
                                    },
                                    "accounts": [{"name": "default", "state": "prepared"}],
                                    "profiles": [{"name": "default", "local": False, "history": {"turns": 3}}],
                                },
                                "codex": {
                                    "installed": True,
                                    "available": True,
                                    "streaming": "message",
                                    "efforts": ["", "minimal", "low", "medium", "high", "xhigh"],
                                    "model": {
                                        "allowed": ["gpt-5-codex", "o4-mini"],
                                        "preferences": [],
                                    },
                                    "accounts": [{"name": "default", "state": "prepared"}],
                                    "profiles": [{"name": "default", "local": False, "history": {"turns": 3}}],
                                },
                                "agy": {
                                    "installed": False,
                                    "available": False,
                                    "reason": "not_installed",
                                    "streaming": "delta",
                                    "efforts": ["", "low", "medium", "high"],
                                    "model": {"allowed": None, "preferences": []},
                                    "accounts": [],
                                    "profiles": [],
                                },
                            },
                            "management": {
                                "enabled": [],
                                "operations": [
                                    {"id": "profiles.list", "method": "GET", "path": "/api/v1/profiles", "group": None, "state": "enabled"},
                                    {"id": "accounts.list", "method": "GET", "path": "/api/v1/accounts", "group": None, "state": "enabled"},
                                ],
                                "host_only": [],
                            },
                        },
                    )
                    return
                if path == f"{_API}/accounts":
                    self._reply_json(
                        200,
                        {
                            "accounts": [
                                {"provider": "claude", "name": "default", "state": "prepared"},
                                {"provider": "codex", "name": "default", "state": "prepared"},
                            ]
                        },
                    )
                    return
                if path == f"{_API}/profiles":
                    self._reply_json(
                        200,
                        {
                            "profiles": [
                                {"name": "default", "local": False, "history": {"turns": 3}},
                            ]
                        },
                    )
                    return
                if path == f"{_API}/sessions/research/history":
                    limit = int((query.get("limit") or ["5"])[0])
                    with outer._lock:
                        rows = list(outer.history_rows[-limit:])
                    self._reply_json(
                        200,
                        {
                            "conversation_id": "research",
                            "exchanges": rows,
                            "has_more": False,
                            "next_cursor": None,
                        },
                    )
                    return
                runs_prefix = f"{_API}/runs/"
                if path.startswith(runs_prefix) and path.endswith("/events"):
                    run_id = path[len(runs_prefix) : -len("/events")]
                    with outer._lock:
                        run = outer._runs.get(run_id)
                    if run is None:
                        self._reply_json(404, {"error": {"code": "not_found"}})
                        return
                    if run["scenario"] == "gap_410":
                        self._reply_json(410, {"error": {"code": "replay_expired"}})
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()

                    def emit(seq: int, payload: dict[str, Any]) -> None:
                        self.wfile.write(f"id: {seq}\ndata: {json.dumps(payload)}\n\n".encode("utf-8"))
                        self.wfile.flush()

                    prov = run["provider"]
                    scenario = run["scenario"]
                    if scenario == "tools":
                        emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": prov})
                        emit(2, {"type": "tool.started", "sequence": 2, "run_id": run_id, "provider": prov, "tool": "Read", "call_id": "c1"})
                        time.sleep(0.06)
                        emit(3, {"type": "tool.completed", "sequence": 3, "run_id": run_id, "provider": prov, "tool": "Read", "call_id": "c1", "outcome": "success"})
                        time.sleep(0.06)
                        emit(4, {"type": "assistant.delta", "sequence": 4, "run_id": run_id, "provider": prov, "text": f"Checked via {prov}."})
                        res = {
                            "type": "run.completed",
                            "sequence": 5,
                            "run_id": run_id,
                            "provider": prov,
                            "duration_ms": 140,
                            "status": "completed",
                            "response": f"Checked via {prov}.",
                            "usage": {"input_tokens": 90, "output_tokens": 25},
                        }
                        with outer._lock:
                            run["status"] = "completed"
                            run["result"] = res
                            outer.history_rows.append(
                                {
                                    "run_id": run_id,
                                    "prompt": run["prompt"],
                                    "response": res["response"],
                                    "completed_at": "2026-12-21T16:00:00Z",
                                }
                            )
                        emit(5, res)
                    elif scenario == "stop":
                        emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": prov})
                        emit(2, {"type": "assistant.delta", "sequence": 2, "run_id": run_id, "provider": prov, "text": "Streaming partial answer..."})
                        run["cancel_ev"].wait(timeout=5.0)
                        res = {
                            "type": "run.cancelled",
                            "sequence": 3,
                            "run_id": run_id,
                            "provider": prov,
                            "duration_ms": 190,
                            "status": "cancelled",
                        }
                        with outer._lock:
                            run["status"] = "cancelled"
                            run["result"] = res
                        emit(3, res)
                    else:
                        emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": prov})
                        text = f"[{prov}] Reply to: {run['prompt']}"
                        emit(2, {"type": "assistant.message", "sequence": 2, "run_id": run_id, "provider": prov, "text": text})
                        res = {
                            "type": "run.completed",
                            "sequence": 3,
                            "run_id": run_id,
                            "provider": prov,
                            "duration_ms": 95,
                            "status": "completed",
                            "response": text,
                            "usage": {"input_tokens": 40, "output_tokens": 12},
                        }
                        with outer._lock:
                            run["status"] = "completed"
                            run["result"] = res
                            outer.history_rows.append(
                                {
                                    "run_id": run_id,
                                    "prompt": run["prompt"],
                                    "response": text,
                                    "completed_at": "2026-12-21T16:01:00Z",
                                }
                            )
                        emit(3, res)
                    return

                if path.startswith(runs_prefix) and "/" not in path[len(runs_prefix) :]:
                    run_id = path[len(runs_prefix) :]
                    with outer._lock:
                        run = outer._runs.get(run_id)
                        if run is None:
                            self._reply_json(404, {"error": {"code": "not_found"}})
                            return
                        payload = {"run_id": run_id, "status": run["status"]}
                        if "result" in run:
                            payload["result"] = run["result"]
                    self._reply_json(200, payload)
                    return

                self._reply_json(404, {"error": {"code": "not_found"}})

            def do_POST(self):
                if not self._authed():
                    return
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b""
                if self.path == f"{_API}/runs":
                    body = json.loads(raw.decode("utf-8"))
                    prompt = body["prompt"]
                    prov = body.get("provider") or "claude"
                    with outer._lock:
                        outer.recorded_posts.append(dict(body))
                        if "timeout503" in prompt.lower():
                            self._reply_json(503, {"error": {"code": "startup_timeout"}})
                            return
                        outer._run_seq += 1
                        run_id = f"{outer._run_seq + 10:032x}"
                        if "tools" in prompt.lower():
                            scenario = "tools"
                        elif "long" in prompt.lower():
                            scenario = "stop"
                        elif "storage" in prompt.lower():
                            scenario = "gap_410"
                        else:
                            scenario = "plain"
                        rec: dict[str, Any] = {
                            "scenario": scenario,
                            "provider": prov,
                            "prompt": prompt,
                            "status": "running",
                            "cancel_ev": threading.Event(),
                        }
                        if scenario == "gap_410":
                            rec["status"] = "failed"
                            rec["result"] = {
                                "type": "run.failed",
                                "sequence": 4,
                                "run_id": run_id,
                                "provider": prov,
                                "duration_ms": 75,
                                "status": "failed",
                                "error": {
                                    "code": "storage_failed",
                                    "message": "Could not commit turn to disk.",
                                },
                            }
                        outer._runs[run_id] = rec
                    self._reply_json(202, {"run_id": run_id, "status": "running"})
                    return

                runs_prefix = f"{_API}/runs/"
                if self.path.startswith(runs_prefix) and self.path.endswith("/cancel"):
                    if length:
                        self._reply_json(400, {"error": {"code": "invalid_body"}})
                        return
                    run_id = self.path[len(runs_prefix) : -len("/cancel")]
                    with outer._lock:
                        run = outer._runs.get(run_id)
                        if run is None:
                            self._reply_json(404, {"error": {"code": "not_found"}})
                            return
                        if run["status"] in ("completed", "failed", "cancelled"):
                            self._reply_json(409, {"error": {"code": "finished"}})
                            return
                        run["cancel_ev"].set()
                    self._reply_json(202, {"run_id": run_id, "status": "running"})
                    return

                self._reply_json(404, {"error": {"code": "not_found"}})

        class QuietServer(ThreadingHTTPServer):
            allow_reuse_address = True

            def handle_error(self, request, client_address) -> None:
                return

        self._httpd = QuietServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2.0)


def _format_bot_call(method: str, body: dict[str, Any]) -> str:
    if method == "setMyCommands":
        cmds = ", ".join(f"/{c['command']}" for c in body.get("commands", []))
        return f"  [BOT setMyCommands] {cmds}"
    if method == "sendChatAction":
        return f"  [BOT typing] chat={body.get('chat_id')}"
    if method == "setMessageReaction":
        emoji = (body.get("reaction") or [{}])[0].get("emoji", "")
        return f"  [BOT react {emoji}] chat={body.get('chat_id')} on msg={body.get('message_id')}"
    if method == "sendMessage":
        markup = body.get("reply_markup") or {}
        if markup.get("keyboard"):
            note = f" kb_rows={len(markup['keyboard'])}"
        elif markup.get("remove_keyboard"):
            note = " [kb removed]"
        elif markup.get("inline_keyboard"):
            btns = [b["text"] for row in markup["inline_keyboard"] for b in row]
            note = f" buttons={btns}"
        else:
            note = ""
        mode = f" ({body['parse_mode']})" if body.get("parse_mode") else " (plain)"
        text = body.get("text", "").replace("\n", " | ")
        return f"  [BOT send msg={body.get('message_id')}{mode}{note}] {text}"
    if method == "editMessageText":
        btns = [b["text"] for row in (body.get("reply_markup") or {}).get("inline_keyboard", []) for b in row]
        note = f" buttons={btns}" if btns else " [buttons cleared]"
        mode = f" ({body['parse_mode']})" if body.get("parse_mode") else " (plain)"
        text = body.get("text", "").replace("\n", " | ")
        return f"  [BOT edit msg={body.get('message_id')}{mode}{note}] {text}"
    if method == "editMessageReplyMarkup":
        return f"  [BOT clear markup msg={body.get('message_id')}]"
    if method == "answerCallbackQuery":
        return f"  [BOT callback ack] {body.get('text', '')!r}"
    return f"  [BOT {method}] {body}"


def run_demo(*, backend_url: str | None = None, backend_token: str | None = None) -> str:
    bot_srv = LoopbackBotApiServer(DEMO_BOT_TOKEN)
    agent_srv = LoopbackExpandedAgentServer() if backend_url is None else None
    url = backend_url if backend_url is not None else agent_srv.url
    token = backend_token if backend_token is not None else DEMO_BACKEND_TOKEN

    with tempfile.TemporaryDirectory() as tmp:
        stop = threading.Event()
        events: queue.Queue[Any] = queue.Queue()
        api = TelegramApi(DEMO_BOT_TOKEN, stop, api_base=bot_srv.url)
        gate = TurnStartGate()
        adapter = Adapter(url, token)
        controller = Controller(
            adapter,
            chat_id=str(DEMO_CHAT_ID),
            bot_id=api.bot_id,
            state_dir=Path(tmp) / "telegram",
            emit=events.put,
            before_submit=gate.wait,
        )
        surface = TelegramSurface(
            api,
            controller,
            DEMO_CHAT_ID,
            events,
            stop,
            start_gate=gate,
            edit_interval=0.05,
            typing_interval=0.0,
        )
        poll_thread = threading.Thread(target=surface.run_polling, kwargs={"poll_timeout": 1}, daemon=True)
        poll_thread.start()

        lines: list[str] = ["=== h_ui.surfaces.telegram Real-Rendering Transcript ==="]
        uid = 0
        mid = 500

        def send_user(chat_id: int, text: str) -> int:
            nonlocal uid, mid
            uid += 1
            mid += 1
            bot_srv.updates.put(
                {
                    "update_id": uid,
                    "message": {
                        "message_id": mid,
                        "chat": {"id": chat_id, "type": "private"},
                        "from": {"id": chat_id},
                        "text": text,
                    },
                }
            )
            return mid

        def dump_calls(since: int) -> None:
            for method, body in bot_srv.calls[since:]:
                lines.append(_format_bot_call(method, body))

        try:
            bot_srv.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
            lines.append("\n--- 0. Startup ---")
            dump_calls(0)

            lines.append(f"\n--- 1. Unauthorized chat ({UNAUTHORIZED_CHAT_ID}) ---")
            s1 = bot_srv.count()
            send_user(UNAUTHORIZED_CHAT_ID, "Hello?")
            time.sleep(0.15)
            lines.append("  (ignored silently: 0 Bot API calls)" if bot_srv.count() == s1 else "")

            lines.append("\n--- 2. /start (4-row keyboard) + /settings ---")
            s2 = bot_srv.count()
            send_user(DEMO_CHAT_ID, "/start")
            bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Connected to h-agent" in item[1].get("text", ""), since=s2, timeout=5.0)
            send_user(DEMO_CHAT_ID, "/settings")
            bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Host settings" in item[1].get("text", ""), since=s2, timeout=5.0)
            surface.wait_idle(timeout=5.0)
            dump_calls(s2)

            if backend_url is None:
                lines.append("\n--- 3. Tool run (Activity M1 + Answer M2) + /usage + /history ---")
                s3 = bot_srv.count()
                send_user(DEMO_CHAT_ID, "Run tools check")
                bot_srv.wait_for(
                    lambda item: item[0] in ("sendMessage", "editMessageText")
                    and "Checked via claude." in item[1].get("text", "")
                    and not item[1].get("reply_markup", {}).get("inline_keyboard"),
                    since=s3,
                    timeout=10.0,
                )
                surface.wait_idle(timeout=5.0)
                send_user(DEMO_CHAT_ID, "/usage")
                bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Session totals" in item[1].get("text", ""), since=s3, timeout=5.0)
                send_user(DEMO_CHAT_ID, "/history")
                bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "History · research" in item[1].get("text", ""), since=s3, timeout=5.0)
                surface.wait_idle(timeout=5.0)
                dump_calls(s3)

                lines.append("\n--- 4. Switch CLI to codex + set effort + prompt ---")
                s4 = bot_srv.count()
                send_user(DEMO_CHAT_ID, "⚙️ Codex")
                bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Switched CLI to codex" in item[1].get("text", ""), since=s4, timeout=5.0)
                send_user(DEMO_CHAT_ID, "/effort low")
                bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Effort: low." in item[1].get("text", ""), since=s4, timeout=5.0)
                send_user(DEMO_CHAT_ID, "Explain OSPF")
                bot_srv.wait_for(
                    lambda item: item[0] in ("sendMessage", "editMessageText")
                    and "[codex] Reply to: Explain OSPF" in item[1].get("text", "")
                    and not item[1].get("reply_markup", {}).get("inline_keyboard"),
                    since=s4,
                    timeout=10.0,
                )
                surface.wait_idle(timeout=5.0)
                dump_calls(s4)

                lines.append("\n--- 5. 503 uncertain (no 👀, no retry) + 410 storage_failed ---")
                s5 = bot_srv.count()
                send_user(DEMO_CHAT_ID, "trigger timeout503")
                bot_srv.wait_for(
                    lambda item: item[0] in ("sendMessage", "editMessageText")
                    and "Run outcome unknown." in item[1].get("text", ""),
                    since=s5,
                    timeout=10.0,
                )
                surface.wait_idle(timeout=5.0)
                send_user(DEMO_CHAT_ID, "trigger storage failure")
                bot_srv.wait_for(
                    lambda item: item[0] in ("sendMessage", "editMessageText")
                    and "Could not save this exchange." in item[1].get("text", ""),
                    since=s5,
                    timeout=10.0,
                )
                surface.wait_idle(timeout=5.0)
                dump_calls(s5)
        finally:
            surface.stop(timeout_s=2.0)
            poll_thread.join(timeout=2.0)
            bot_srv.close()
            if agent_srv is not None:
                agent_srv.close()

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Run the h_ui.surfaces.telegram offline transcript demo.")
    parser.add_argument("--backend-url", default=None, help="Optional loopback http:// single-serve URL")
    parser.add_argument("--backend-token", default=None, help="Bearer token for --backend-url")
    parser.add_argument("--backend-token-file", default=None, help="Private file containing bearer token")
    args = parser.parse_args(argv)
    token = args.backend_token
    if args.backend_token_file:
        token = Path(args.backend_token_file).read_text(encoding="utf-8").strip()
    print(run_demo(backend_url=args.backend_url, backend_token=token))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
