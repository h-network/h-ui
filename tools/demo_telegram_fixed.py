#!/usr/bin/env python3
"""Offline real-rendering QA demo for `h_ui.surfaces.telegram_fixed`.

Lives strictly under `tools/` (not in the shipped `h_ui` package).
Boots:
- A real loopback Telegram Bot API HTTP server (`LoopbackBotApiServer`, fake token,
  zero real Telegram traffic).
- A real loopback narrow h-agent HTTP/SSE server implementing `3dfc7df0`
  (or connects to an existing loopback `single-serve` instance via `--backend-url`).
- The real `FixedAgentClient` + `FixedTelegramSurface` (`TelegramApi`, `AccessGate`, `LiveBubble`).

Prints a deterministic transcript rendered strictly from the real recorded Bot API HTTP calls.
"""
from __future__ import annotations

import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import queue
import sys
import threading
import time
from typing import Any, Callable

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h_ui.surfaces.telegram.api import TelegramApi
from h_ui.surfaces.telegram_fixed import FixedAgentClient, FixedTelegramSurface

_API = "/api/v1"
DEMO_BOT_TOKEN = "424242:OFFLINE_DEMO_TOKEN_NOT_REAL"
DEMO_BACKEND_TOKEN = "offline-demo-backend-token"
DEMO_CHAT_ID = 1001
UNAUTHORIZED_CHAT_ID = 9999


class LoopbackBotApiServer:
    """Real loopback HTTP server implementing the Telegram Bot API endpoints used by h-ui."""

    def __init__(
        self,
        bot_token: str,
        *,
        fail_method: dict[str, tuple[int, str]] | None = None,
    ) -> None:
        self.bot_token = bot_token
        self.fail_method: dict[str, tuple[int, str]] = dict(fail_method or {})
        self.updates: queue.Queue[dict[str, Any]] = queue.Queue()
        self.calls: list[tuple[str, dict[str, Any]]] = []
        self.files: dict[str, tuple[str, bytes]] = {}
        self.file_sizes: dict[str, int] = {}
        self.download_lengths: dict[str, str] = {}
        self._cond = threading.Condition()
        self._msg_seq = 100
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format, *_args):
                return

            def _reply(self, code: int, payload: dict[str, Any]) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                file_prefix = f"/file/bot{outer.bot_token}/"
                if not self.path.startswith(file_prefix):
                    self.send_response(401)
                    self.send_header("Content-Length", "0")
                    self.end_headers()
                    return
                rel = self.path[len(file_prefix) :]
                for _fid, (fpath, data) in outer.files.items():
                    if fpath == rel:
                        self.send_response(200)
                        self.send_header("Content-Type", "application/octet-stream")
                        self.send_header("Content-Length", outer.download_lengths.get(_fid, str(len(data))))
                        self.send_header("Connection", "close")
                        self.end_headers()
                        self.wfile.write(data)
                        return
                self.send_response(404)
                self.send_header("Content-Length", "0")
                self.end_headers()

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b"{}"
                prefix = f"/bot{outer.bot_token}/"
                if not self.path.startswith(prefix):
                    self._reply(401, {"ok": False, "error_code": 401, "description": "Unauthorized"})
                    return
                method = self.path[len(prefix) :]
                if method == "sendDocument":
                    rec: dict[str, Any] = {
                        "raw": raw,
                        "content_type": self.headers.get("Content-Type", ""),
                    }
                    if method in outer.fail_method:
                        err_code, desc = outer.fail_method[method]
                        rec["_error_code"] = err_code
                        with outer._cond:
                            outer.calls.append((method, rec))
                            outer._cond.notify_all()
                        self._reply(err_code, {"ok": False, "error_code": err_code, "description": desc})
                        return
                    with outer._cond:
                        outer._msg_seq += 1
                        mid = outer._msg_seq
                        rec["message_id"] = mid
                        outer.calls.append((method, rec))
                        outer._cond.notify_all()
                    self._reply(200, {"ok": True, "result": {"message_id": mid}})
                    return
                body = json.loads(raw.decode("utf-8"))
                if method in outer.fail_method:
                    err_code, desc = outer.fail_method[method]
                    with outer._cond:
                        outer.calls.append((method, dict(body, _error_code=err_code)))
                        outer._cond.notify_all()
                    self._reply(err_code, {"ok": False, "error_code": err_code, "description": desc})
                    return
                if method == "getFile":
                    fid = body.get("file_id")
                    with outer._cond:
                        outer.calls.append((method, dict(body)))
                        outer._cond.notify_all()
                    if fid in outer.files:
                        fpath, data = outer.files[fid]
                        fsize = outer.file_sizes.get(fid, len(data))
                        self._reply(200, {"ok": True, "result": {"file_id": fid, "file_path": fpath, "file_size": fsize}})
                    else:
                        self._reply(400, {"ok": False, "error_code": 400, "description": "file not found"})
                    return
                if method == "getUpdates":
                    timeout = min(float(body.get("timeout", 0.05)), 0.1)
                    try:
                        batch = [outer.updates.get(timeout=timeout)]
                    except queue.Empty:
                        batch = []
                    self._reply(200, {"ok": True, "result": batch})
                    return
                if method == "sendMessage":
                    with outer._cond:
                        outer._msg_seq += 1
                        mid = outer._msg_seq
                        rec = dict(body, message_id=mid)
                        outer.calls.append((method, rec))
                        outer._cond.notify_all()
                    self._reply(200, {"ok": True, "result": {"message_id": mid}})
                    return
                with outer._cond:
                    outer.calls.append((method, dict(body)))
                    outer._cond.notify_all()
                self._reply(200, {"ok": True, "result": True})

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

    def count(self) -> int:
        with self._cond:
            return len(self.calls)

    def wait_for(
        self,
        predicate: Callable[[tuple[str, dict[str, Any]]], bool],
        *,
        since: int = 0,
        timeout: float = 15.0,
    ) -> tuple[str, dict[str, Any]]:
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                for item in self.calls[since:]:
                    if predicate(item):
                        return item
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise AssertionError(f"Timed out waiting for Bot API call; seen={self.calls[since:]!r}")
                self._cond.wait(timeout=rem)


class _LoopbackNarrowAgentServer:
    """Real loopback HTTP/SSE server matching the confirmed narrow API (3dfc7df0)."""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._run_seq = 0
        self._runs: dict[str, dict[str, Any]] = {}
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
                if self.headers.get("Authorization") != f"Bearer {DEMO_BACKEND_TOKEN}":
                    self._reply_json(401, {"error": {"code": "unauthorized"}})
                    return False
                return True

            def do_GET(self):
                if self.path == "/healthz":
                    self._reply_json(200, {"ok": True})
                    return
                if not self._authed():
                    return
                path, _sep, _query = self.path.partition("?")
                if path == f"{_API}/capabilities":
                    self._reply_json(200, {"session": "ospf", "provider": "claude"})
                    return
                runs_prefix = f"{_API}/runs/"
                if path.startswith(runs_prefix) and path.endswith("/events"):
                    run_id = path[len(runs_prefix) : -len("/events")]
                    if "/" in run_id or not run_id:
                        self._reply_json(404, {"error": {"code": "not_found"}})
                        return
                    with outer._lock:
                        run = outer._runs.get(run_id)
                    if run is None:
                        self._reply_json(404, {"error": {"code": "not_found"}})
                        return
                    if run["scenario"] in ("gap_storage_realistic", "gap_storage_synthetic"):
                        self._reply_json(410, {"error": {"code": "replay_expired"}})
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.send_header("Cache-Control", "no-store")
                    self.end_headers()

                    def emit(seq: int, payload: dict[str, Any]) -> None:
                        frame = f"id: {seq}\ndata: {json.dumps(payload)}\n\n".encode("utf-8")
                        self.wfile.write(frame)
                        self.wfile.flush()

                    scenario = run["scenario"]
                    if scenario == "plain":
                        emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": "claude"})
                        emit(2, {"type": "assistant.delta", "sequence": 2, "run_id": run_id, "provider": "claude", "text": "Hello from "})
                        time.sleep(0.06)
                        emit(3, {"type": "assistant.delta", "sequence": 3, "run_id": run_id, "provider": "claude", "text": "fixed session ospf."})
                        res = {
                            "type": "run.completed",
                            "sequence": 4,
                            "run_id": run_id,
                            "provider": "claude",
                            "duration_ms": 80,
                            "status": "completed",
                            "response": "Hello from fixed session ospf.",
                        }
                        with outer._lock:
                            run["status"] = "completed"
                            run["result"] = res
                        emit(4, res)
                    elif scenario == "tools":
                        emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": "claude"})
                        emit(2, {"type": "tool.started", "sequence": 2, "run_id": run_id, "provider": "claude", "tool": "Read", "call_id": "c1"})
                        emit(3, {"type": "tool.started", "sequence": 3, "run_id": run_id, "provider": "claude", "tool": "Bash", "call_id": "c2"})
                        time.sleep(0.08)
                        emit(4, {"type": "tool.completed", "sequence": 4, "run_id": run_id, "provider": "claude", "tool": "Read", "call_id": "c1", "outcome": "success"})
                        emit(5, {"type": "tool.completed", "sequence": 5, "run_id": run_id, "provider": "claude", "tool": "Bash", "call_id": "c2", "outcome": "failed"})
                        time.sleep(0.08)
                        emit(6, {"type": "assistant.delta", "sequence": 6, "run_id": run_id, "provider": "claude", "text": "Checked both files; config is clean."})
                        res = {
                            "type": "run.completed",
                            "sequence": 7,
                            "run_id": run_id,
                            "provider": "claude",
                            "duration_ms": 180,
                            "status": "completed",
                            "response": "Checked both files; config is clean.",
                        }
                        with outer._lock:
                            run["status"] = "completed"
                            run["result"] = res
                        emit(7, res)
                    elif scenario == "stop":
                        emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": "claude"})
                        emit(2, {"type": "assistant.delta", "sequence": 2, "run_id": run_id, "provider": "claude", "text": "Part one of the long reply..."})
                        run["cancel_ev"].wait(timeout=5.0)
                        res = {
                            "type": "run.cancelled",
                            "sequence": 3,
                            "run_id": run_id,
                            "provider": "claude",
                            "duration_ms": 210,
                            "status": "cancelled",
                        }
                        with outer._lock:
                            run["status"] = "cancelled"
                            run["result"] = res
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
                    if self.headers.get_content_type() != "application/json":
                        self._reply_json(415, {"error": {"code": "expected_json"}})
                        return
                    try:
                        body = json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError):
                        self._reply_json(400, {"error": {"code": "invalid_prompt"}})
                        return
                    if (
                        not isinstance(body, dict)
                        or set(body) != {"prompt"}
                        or not isinstance(body["prompt"], str)
                        or not body["prompt"].strip()
                        or "\0" in body["prompt"]
                    ):
                        self._reply_json(400, {"error": {"code": "invalid_prompt"}})
                        return
                    prompt = body["prompt"]
                    with outer._lock:
                        outer._run_seq += 1
                        run_id = f"run-{outer._run_seq:04d}"
                        if "tools" in prompt.lower():
                            scenario = "tools"
                        elif "long" in prompt.lower():
                            scenario = "stop"
                        elif "synthetic" in prompt.lower():
                            scenario = "gap_storage_synthetic"
                        elif "storage" in prompt.lower():
                            scenario = "gap_storage_realistic"
                        else:
                            scenario = "plain"
                        rec: dict[str, Any] = {
                            "scenario": scenario,
                            "status": "running",
                            "cancel_ev": threading.Event(),
                        }
                        if scenario == "gap_storage_realistic":
                            # Realistic narrow single-serve terminal: run.failed carries error only (never response).
                            rec["status"] = "failed"
                            rec["result"] = {
                                "type": "run.failed",
                                "sequence": 9,
                                "run_id": run_id,
                                "provider": "claude",
                                "duration_ms": 95,
                                "status": "failed",
                                "error": {
                                    "code": "storage_failed",
                                    "message": "Could not commit turn to disk.",
                                },
                            }
                        elif scenario == "gap_storage_synthetic":
                            # SYNTHETIC defensive-preservation case: real single-serve never sends response on failed.
                            rec["status"] = "failed"
                            rec["result"] = {
                                "type": "run.failed",
                                "sequence": 9,
                                "run_id": run_id,
                                "provider": "claude",
                                "duration_ms": 95,
                                "status": "failed",
                                "response": "Answer survived even though commit failed.",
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
                    if "/" in run_id or not run_id:
                        self._reply_json(404, {"error": {"code": "not_found"}})
                        return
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

                if length:
                    self._reply_json(400, {"error": {"code": "invalid_body"}})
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
        buttons = [b["text"] for row in body.get("reply_markup", {}).get("inline_keyboard", []) for b in row]
        btn_note = f" buttons={buttons}" if buttons else ""
        mode = f" ({body['parse_mode']})" if body.get("parse_mode") else " (plain)"
        text = body.get("text", "").replace("\n", " | ")
        return f"  [BOT send msg={body.get('message_id')}{mode}{btn_note}] {text}"
    if method == "editMessageText":
        buttons = [b["text"] for row in body.get("reply_markup", {}).get("inline_keyboard", []) for b in row]
        btn_note = f" buttons={buttons}" if buttons else " [buttons cleared]"
        mode = f" ({body['parse_mode']})" if body.get("parse_mode") else " (plain)"
        text = body.get("text", "").replace("\n", " | ")
        return f"  [BOT edit msg={body.get('message_id')}{mode}{btn_note}] {text}"
    if method == "editMessageReplyMarkup":
        return f"  [BOT clear markup msg={body.get('message_id')}]"
    if method == "answerCallbackQuery":
        return f"  [BOT callback ack] {body.get('text', '')!r}"
    return f"  [BOT {method}] {body}"


def run_demo(*, backend_url: str | None = None, backend_token: str | None = None) -> str:
    """Run real-rendering scenarios and return a transcript built from recorded Bot API calls."""
    bot_srv = LoopbackBotApiServer(DEMO_BOT_TOKEN)
    agent_srv = _LoopbackNarrowAgentServer() if backend_url is None else None
    url = backend_url if backend_url is not None else agent_srv.url
    token = backend_token if backend_token is not None else DEMO_BACKEND_TOKEN

    stop = threading.Event()
    api = TelegramApi(DEMO_BOT_TOKEN, stop, api_base=bot_srv.url)
    client = FixedAgentClient(url, token, poll_interval=0.05)
    caps = client.capabilities()
    surface = FixedTelegramSurface(
        api,
        client,
        caps,
        DEMO_CHAT_ID,
        stop,
        edit_interval=0.05,
        typing_interval=0.0,
    )
    poll_thread = threading.Thread(
        target=surface.run_polling,
        kwargs={"poll_timeout": 1},
        daemon=True,
    )
    poll_thread.start()

    mode_label = "Live Loopback" if backend_url else "Offline"
    lines: list[str] = [
        f"=== h_ui.surfaces.telegram_fixed {mode_label} Real-Rendering Transcript ({caps.provider} / {caps.session}) ===",
    ]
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

    def tap_stop(message: dict[str, Any]) -> None:
        nonlocal uid
        uid += 1
        btn = message["reply_markup"]["inline_keyboard"][0][0]
        bot_srv.updates.put(
            {
                "update_id": uid,
                "callback_query": {
                    "id": f"cb-{uid}",
                    "from": {"id": DEMO_CHAT_ID},
                    "data": btn["callback_data"],
                    "message": {
                        "chat": {"id": DEMO_CHAT_ID, "type": "private"},
                        "message_id": message["message_id"],
                    },
                },
            }
        )

    def dump_calls(since: int) -> None:
        for method, body in bot_srv.calls[since:]:
            lines.append(_format_bot_call(method, body))

    try:
        bot_srv.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
        lines.append("\n--- 0. Startup ---")
        dump_calls(0)

        # 1. Unauthorized chat silently ignored
        lines.append(f"\n--- 1. Unauthorized chat ({UNAUTHORIZED_CHAT_ID}) ---")
        s1 = bot_srv.count()
        lines.append(f"[USER chat={UNAUTHORIZED_CHAT_ID}] Hello?")
        send_user(UNAUTHORIZED_CHAT_ID, "Hello?")
        time.sleep(0.15)
        if bot_srv.count() == s1:
            lines.append("  (ignored silently: 0 Bot API calls)")
        else:
            dump_calls(s1)

        # 2. Plain streaming prompt
        lines.append("\n--- 2. Plain streaming prompt ---")
        s2 = bot_srv.count()
        pm2 = send_user(DEMO_CHAT_ID, "Say hello")
        lines.append(f"[USER chat={DEMO_CHAT_ID} msg={pm2}] Say hello")
        if backend_url is None:
            bot_srv.wait_for(
                lambda item: item[0] in ("editMessageText", "sendMessage")
                and "Hello from fixed session ospf." in item[1].get("text", "")
                and not item[1].get("reply_markup", {}).get("inline_keyboard"),
                since=s2,
                timeout=10.0,
            )
        else:
            bot_srv.wait_for(
                lambda item: item[0] in ("editMessageText", "sendMessage")
                and "thinking…" not in item[1].get("text", "")
                and not item[1].get("reply_markup", {}).get("inline_keyboard"),
                since=s2,
                timeout=60.0,
            )
        surface.wait_idle(timeout=15.0)
        dump_calls(s2)

        if backend_url is not None:
            return "\n".join(lines)

        # 3. Parallel tools -> M1 HTML rolling Activity (tool names only) + separate M2 plain answer
        lines.append("\n--- 3. Parallel tools Activity (M1) + separate plain answer (M2) ---")
        s3 = bot_srv.count()
        pm3 = send_user(DEMO_CHAT_ID, "Run tools check")
        lines.append(f"[USER chat={DEMO_CHAT_ID} msg={pm3}] Run tools check")
        bot_srv.wait_for(
            lambda item: item[0] in ("sendMessage", "editMessageText")
            and "Checked both files; config is clean." in item[1].get("text", "")
            and not item[1].get("reply_markup", {}).get("inline_keyboard"),
            since=s3,
            timeout=10.0,
        )
        surface.wait_idle(timeout=5.0)
        dump_calls(s3)

        # 4. Busy rejection (no 👀) + inline Stop preserving partial text
        lines.append("\n--- 4. Busy rejection + inline Stop preserving partial ---")
        s4 = bot_srv.count()
        pm4 = send_user(DEMO_CHAT_ID, "Start a long run")
        lines.append(f"[USER chat={DEMO_CHAT_ID} msg={pm4}] Start a long run")
        _, partial_msg = bot_srv.wait_for(
            lambda item: item[0] in ("sendMessage", "editMessageText")
            and "Part one of the long reply" in item[1].get("text", "")
            and bool(item[1].get("reply_markup", {}).get("inline_keyboard")),
            since=s4,
            timeout=10.0,
        )
        busy_mid = send_user(DEMO_CHAT_ID, "Second prompt while busy")
        lines.append(f"[USER chat={DEMO_CHAT_ID} msg={busy_mid}] Second prompt while busy")
        bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Still working." in item[1].get("text", ""),
            since=s4,
            timeout=10.0,
        )
        lines.append(f"[USER chat={DEMO_CHAT_ID}] <tap Stop on msg={partial_msg['message_id']}>")
        tap_stop(partial_msg)
        bot_srv.wait_for(
            lambda item: item[0] in ("editMessageText", "sendMessage")
            and "⏹ Stopped." in item[1].get("text", "")
            and not item[1].get("reply_markup", {}).get("inline_keyboard"),
            since=s4,
            timeout=10.0,
        )
        surface.wait_idle(timeout=5.0)
        dump_calls(s4)

        # 5. Realistic 410 replay_expired -> GET recovery -> storage_failed (no response field)
        lines.append("\n--- 5. 410 replay_expired -> GET recovery + realistic storage_failed (no response) ---")
        s5 = bot_srv.count()
        pm5 = send_user(DEMO_CHAT_ID, "Trigger storage failure")
        lines.append(f"[USER chat={DEMO_CHAT_ID} msg={pm5}] Trigger storage failure")
        bot_srv.wait_for(
            lambda item: item[0] in ("editMessageText", "sendMessage")
            and "Run failed · storage_failed:" in item[1].get("text", "")
            and "Could not save this exchange." in item[1].get("text", ""),
            since=s5,
            timeout=10.0,
        )
        surface.wait_idle(timeout=5.0)
        dump_calls(s5)

        # 6. SYNTHETIC defensive case: storage_failed carrying a response (real single-serve never sends response on failed)
        lines.append("\n--- 6. [SYNTHETIC] storage_failed carrying response (defensive preservation) ---")
        s6 = bot_srv.count()
        pm6 = send_user(DEMO_CHAT_ID, "Trigger synthetic storage warning")
        lines.append(f"[USER chat={DEMO_CHAT_ID} msg={pm6}] Trigger synthetic storage warning")
        bot_srv.wait_for(
            lambda item: item[0] in ("editMessageText", "sendMessage")
            and "Could not save this exchange." in item[1].get("text", "")
            and "Answer survived even though commit failed." in item[1].get("text", ""),
            since=s6,
            timeout=10.0,
        )
        surface.wait_idle(timeout=5.0)
        dump_calls(s6)
    finally:
        surface.stop(timeout_s=2.0)
        poll_thread.join(timeout=2.0)
        bot_srv.close()
        if agent_srv is not None:
            agent_srv.close()

    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Run the h_ui.surfaces.telegram_fixed real-rendering transcript demo."
    )
    parser.add_argument("--backend-url", default=None, help="Optional loopback http:// single-serve URL")
    parser.add_argument("--backend-token", default=None, help="Bearer token for --backend-url")
    parser.add_argument(
        "--backend-token-file",
        default=None,
        help="Path to a private file containing the bearer token for --backend-url",
    )
    args = parser.parse_args(argv)
    token = args.backend_token
    if args.backend_token_file:
        token = Path(args.backend_token_file).read_text(encoding="utf-8").strip()
    print(run_demo(backend_url=args.backend_url, backend_token=token))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
