"""Comprehensive offline tests for the greenfield full `h-agent` Telegram surface (`h_ui.surfaces.telegram`)."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import importlib.util
import json
import os
from pathlib import Path
import queue
import shutil
import signal
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from urllib.parse import parse_qs, quote, urlsplit

from h_ui.core import Adapter, Controller
from h_ui.surfaces.telegram.api import TELEGRAM_MAX_UTF16, TelegramApi, utf16_len
from h_ui.surfaces.telegram.surface import (
    BUSY_TEXT,
    EXTERNAL_BUSY_TEXT,
    SESSION_MGMT_REFUSAL,
    UNCERTAIN_TEXT,
    TelegramSurface,
    TurnStartGate,
)
from tools.demo_telegram import run_demo
from tools.demo_telegram_fixed import LoopbackBotApiServer

_API = "/api/v1"
REPO_ROOT = Path(__file__).resolve().parent.parent
FAKE_BOT_TOKEN = "777999:FULL_SURFACE_TEST_TOKEN"
BACKEND_TOKEN = "full-surface-backend-secret-token"
AGENT_SOURCE = os.environ.get("H_UI_AGENT_SOURCE")


class _ConfigurableExpandedServer:
    """Real loopback HTTP/SSE server covering the full `6507f4a` contract and error matrix."""

    def __init__(self, *, caps_status: int = 200, fixed_model: str | None = None) -> None:
        self.caps_status = caps_status
        self.fixed_model = fixed_model
        self.mode = "ok"
        self.recorded_posts: list[dict] = []
        self.cancel_calls: list[str] = []
        self.attachments: dict[str, tuple[str, str, bytes]] = {}
        self._lock = threading.Lock()
        self._seq = 0
        self._runs: dict[str, dict] = {}
        self.terminal_attachments: list[dict] = []
        self.terminal_attachment_error: str | None = None
        self.attachment_upload_delay_s = 0.0
        self.attachment_fail_once_filename: str | None = None
        self.history_pages: list[dict] = [
            {"run_id": f"{1:032x}", "prompt": "Old Q1", "response": "Old A1", "completed_at": "2026-12-21T09:00:00Z"},
            {"run_id": f"{2:032x}", "prompt": "Recent Q2", "response": "Recent A2", "completed_at": "2026-12-21T10:00:00Z"},
        ]
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format, *_args):
                return

            def _reply(self, code: int, payload: dict) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                parts = urlsplit(self.path)
                path = parts.path
                query = parse_qs(parts.query)
                if path == "/healthz":
                    self._reply(200, {"ok": True})
                    return
                if self.headers.get("Authorization") != f"Bearer {BACKEND_TOKEN}":
                    self._reply(401, {"error": {"code": "unauthorized"}})
                    return
                if path == f"{_API}/capabilities":
                    if outer.caps_status != 200:
                        code = "forbidden" if outer.caps_status == 403 else "unauthorized"
                        self._reply(outer.caps_status, {"error": {"code": code}})
                        return
                    claude_model = (
                        {"fixed": outer.fixed_model}
                        if outer.fixed_model
                        else {"allowed": None, "preferences": [{"model": "claude-sonnet"}]}
                    )
                    self._reply(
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
                                "attachment_bytes": 10485760,
                                "attachments": 4,
                                "attachment_pending": 16,
                                "attachment_ttl_s": 900,
                            },
                            "settings": {
                                "skip_permissions": True,
                                "mcp_injection": True,
                                "capture": False,
                                "idle_compaction": False,
                                "claude_tools": ["Bash", "Read"],
                                "local_endpoint": bool(outer.fixed_model),
                                "startup_profile": "default",
                            },
                            "providers": {
                                "claude": {
                                    "installed": True,
                                    "available": True,
                                    "streaming": "delta+message",
                                    "efforts": ["", "low", "medium", "high", "xhigh", "max"],
                                    "model": claude_model,
                                    "accounts": [{"name": "default", "state": "prepared"}],
                                    "profiles": [{"name": "default", "local": bool(outer.fixed_model), "history": {"turns": 3}}],
                                },
                                "codex": {
                                    "installed": True,
                                    "available": True,
                                    "streaming": "message",
                                    "efforts": ["", "minimal", "low", "medium", "high", "xhigh"],
                                    "model": {"allowed": ["gpt-5-codex", "o4-mini"], "preferences": []},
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
                    self._reply(200, {"accounts": [{"provider": "claude", "name": "default", "state": "prepared"}]})
                    return
                if path == f"{_API}/profiles":
                    self._reply(200, {"profiles": [{"name": "default", "local": bool(outer.fixed_model), "history": {"turns": 3}}]})
                    return
                if path == f"{_API}/sessions/research/history":
                    before = (query.get("before") or [None])[0]
                    if before == "cursor-page-2":
                        self._reply(
                            200,
                            {
                                "conversation_id": "research",
                                "exchanges": [outer.history_pages[0]],
                                "has_more": False,
                                "next_cursor": None,
                            },
                        )
                    else:
                        self._reply(
                            200,
                            {
                                "conversation_id": "research",
                                "exchanges": [outer.history_pages[1]],
                                "has_more": True,
                                "next_cursor": "cursor-page-2",
                            },
                        )
                    return

                runs_prefix = f"{_API}/runs/"
                if path.startswith(runs_prefix) and path.endswith("/events"):
                    run_id = path[len(runs_prefix) : -len("/events")]
                    with outer._lock:
                        run = outer._runs.get(run_id)
                    if run is None or run["mode"] == "evicted_404":
                        self._reply(404, {"error": {"code": "not_found"}})
                        return
                    if run["mode"] in ("gap_410_ok", "gap_410_storage"):
                        self._reply(410, {"error": {"code": "replay_expired"}})
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()

                    def emit(seq: int, payload: dict) -> None:
                        self.wfile.write(f"id: {seq}\ndata: {json.dumps(payload)}\n\n".encode("utf-8"))
                        self.wfile.flush()

                    prov = run["provider"]
                    if run["mode"] == "stop_hold":
                        emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": prov})
                        emit(2, {"type": "assistant.delta", "sequence": 2, "run_id": run_id, "provider": prov, "text": "Halfway answer..."})
                        run["cancel_ev"].wait(timeout=5.0)
                        res = {"type": "run.cancelled", "sequence": 3, "run_id": run_id, "provider": prov, "duration_ms": 80, "status": "cancelled"}
                        with outer._lock:
                            run["status"] = "cancelled"
                            run["result"] = res
                        emit(3, res)
                        return

                    if run["mode"] == "cancel_409_finished":
                        emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": prov})
                        emit(2, {"type": "assistant.delta", "sequence": 2, "run_id": run_id, "provider": prov, "text": "Finished before cancel."})
                        run["cancel_ev"].wait(timeout=5.0)
                        # Close stream early after cancel 409 so controller recovers terminal via GET.
                        return

                    if run["mode"] == "long_utf16":
                        big = ("Paragraph 😀 " * 40 + "\n\n") * 12
                        emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": prov})
                        emit(2, {"type": "assistant.message", "sequence": 2, "run_id": run_id, "provider": prov, "text": big})
                        res = {
                            "type": "run.completed",
                            "sequence": 3,
                            "run_id": run_id,
                            "provider": prov,
                            "duration_ms": 50,
                            "status": "completed",
                            "response": big,
                        }
                        with outer._lock:
                            run["status"] = "completed"
                            run["result"] = res
                        emit(3, res)
                        return

                    emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": prov})
                    emit(2, {"type": "tool.started", "sequence": 2, "run_id": run_id, "provider": prov, "tool": "Read", "call_id": "t1"})
                    time.sleep(0.05)
                    emit(3, {"type": "tool.completed", "sequence": 3, "run_id": run_id, "provider": prov, "tool": "Read", "call_id": "t1", "outcome": "denied"})
                    time.sleep(0.05)
                    ans = f"[{prov}] Echo: {run['prompt']}"
                    emit(4, {"type": "assistant.delta", "sequence": 4, "run_id": run_id, "provider": prov, "text": ans})
                    res = {
                        "type": "run.completed",
                        "sequence": 5,
                        "run_id": run_id,
                        "provider": prov,
                        "duration_ms": 42,
                        "status": "completed",
                        "response": ans,
                        "usage": {"input_tokens": 50, "output_tokens": 15},
                        "usage_is_incomplete": run["mode"] == "partial_usage",
                    }
                    if run.get("attachments"):
                        res["attachments"] = run["attachments"]
                    if run.get("attachment_error"):
                        res["attachment_error"] = run["attachment_error"]
                    with outer._lock:
                        run["status"] = "completed"
                        run["result"] = res
                    emit(5, res)
                    return

                attachment_id = path.removeprefix(f"{_API}/attachments/")
                if attachment_id != path and attachment_id in outer.attachments:
                    filename, mime_type, payload = outer.attachments[attachment_id]
                    self.send_response(200)
                    self.send_header("Content-Type", mime_type)
                    self.send_header("Content-Length", str(len(payload)))
                    self.send_header("Content-Disposition", "attachment; filename*=UTF-8''" + quote(filename, safe=""))
                    self.end_headers()
                    self.wfile.write(payload)
                    return

                if path.startswith(runs_prefix) and "/" not in path[len(runs_prefix) :]:
                    run_id = path[len(runs_prefix) :]
                    with outer._lock:
                        run = outer._runs.get(run_id)
                        if run is None:
                            self._reply(404, {"error": {"code": "not_found"}})
                            return
                        if run["mode"] == "evicted_404":
                            payload = {
                                "run_id": run_id,
                                "status": "completed",
                                "result": {
                                    "type": "run.completed",
                                    "sequence": 3,
                                    "run_id": run_id,
                                    "provider": run["provider"],
                                    "duration_ms": 30,
                                    "status": "completed",
                                    "response": "Recovered via Check status!",
                                },
                            }
                            self._reply(200, payload)
                            return
                        payload = {"run_id": run_id, "status": run["status"]}
                        if "result" in run:
                            payload["result"] = run["result"]
                    self._reply(200, payload)
                    return

                self._reply(404, {"error": {"code": "not_found"}})

            def do_POST(self):
                if self.headers.get("Authorization") != f"Bearer {BACKEND_TOKEN}":
                    self._reply(401, {"error": {"code": "unauthorized"}})
                    return
                length = int(self.headers.get("Content-Length", "0"))
                if self.path.startswith(f"{_API}/attachments?"):
                    from urllib.parse import parse_qs, urlsplit
                    filename = parse_qs(urlsplit(self.path).query).get("filename", [""])[0]
                    chunks = []
                    remaining = length
                    while remaining:
                        chunk = self.rfile.read(min(64 * 1024, remaining))
                        if not chunk:
                            break
                        chunks.append(chunk)
                        remaining -= len(chunk)
                        if outer.attachment_upload_delay_s:
                            pieces = max(1, (length + 64 * 1024 - 1) // (64 * 1024))
                            time.sleep(outer.attachment_upload_delay_s / pieces)
                    raw = b"".join(chunks)
                    if filename == outer.attachment_fail_once_filename:
                        outer.attachment_fail_once_filename = None
                        self._reply(503, {"error": {"code": "startup_timeout"}})
                        return
                    attachment_id = f"{len(outer.attachments) + 1:032x}"
                    mime_type = self.headers.get("Content-Type", "application/octet-stream").split(";", 1)[0]
                    outer.attachments[attachment_id] = (filename, mime_type, raw)
                    self._reply(201, {"attachment_id": attachment_id, "filename": filename,
                                      "mime_type": mime_type, "size_bytes": len(raw), "direction": "in"})
                    return
                raw = self.rfile.read(length) if length else b""
                if self.path == f"{_API}/runs":
                    body = json.loads(raw.decode("utf-8"))
                    with outer._lock:
                        outer.recorded_posts.append(dict(body))
                        mode = outer.mode
                        if mode == "busy_409":
                            self._reply(409, {"error": {"code": "busy"}})
                            return
                        if mode == "timeout_503":
                            self._reply(503, {"error": {"code": "startup_timeout"}})
                            return
                        if mode == "unauth_401":
                            self._reply(401, {"error": {"code": "unauthorized"}})
                            return
                        if mode == "forbidden_403":
                            self._reply(403, {"error": {"code": "management_disabled"}})
                            return
                        if mode == "too_large_413":
                            self._reply(413, {"error": {"code": "prompt_too_large"}})
                            return
                        outer._seq += 1
                        run_id = f"{outer._seq + 100:032x}"
                        prov = body.get("provider") or "claude"
                        rec = {
                            "mode": mode,
                            "provider": prov,
                            "prompt": body.get("prompt", ""),
                            "status": "running",
                            "cancel_ev": threading.Event(),
                            "attachments": list(outer.terminal_attachments) if body.get("return_attachments") else [],
                            "attachment_error": outer.terminal_attachment_error if body.get("return_attachments") else None,
                        }
                        if mode == "gap_410_ok":
                            rec["status"] = "completed"
                            rec["result"] = {
                                "type": "run.completed",
                                "sequence": 6,
                                "run_id": run_id,
                                "provider": prov,
                                "duration_ms": 35,
                                "status": "completed",
                                "response": "Recovered from 410 via GET.",
                            }
                        elif mode == "gap_410_storage":
                            rec["status"] = "failed"
                            rec["result"] = {
                                "type": "run.failed",
                                "sequence": 6,
                                "run_id": run_id,
                                "provider": prov,
                                "duration_ms": 40,
                                "status": "failed",
                                "error": {"code": "storage_failed", "message": "disk full"},
                            }
                        elif mode == "cancel_409_finished":
                            rec["status"] = "completed"
                            rec["result"] = {
                                "type": "run.completed",
                                "sequence": 4,
                                "run_id": run_id,
                                "provider": prov,
                                "duration_ms": 60,
                                "status": "completed",
                                "response": "Completed winning cancel race.",
                            }
                        outer._runs[run_id] = rec
                    self._reply(202, {"run_id": run_id, "status": "running"})
                    return

                runs_prefix = f"{_API}/runs/"
                if self.path.startswith(runs_prefix) and self.path.endswith("/cancel"):
                    if length:
                        self._reply(400, {"error": {"code": "invalid_body"}})
                        return
                    run_id = self.path[len(runs_prefix) : -len("/cancel")]
                    with outer._lock:
                        outer.cancel_calls.append(run_id)
                        run = outer._runs.get(run_id)
                        if run is None:
                            self._reply(404, {"error": {"code": "not_found"}})
                            return
                        run["cancel_ev"].set()
                        if run["status"] in ("completed", "failed", "cancelled"):
                            self._reply(409, {"error": {"code": "finished"}})
                            return
                    self._reply(202, {"run_id": run_id, "status": "running"})
                    return

                self._reply(404, {"error": {"code": "not_found"}})

            def do_DELETE(self):
                if self.headers.get("Authorization") != f"Bearer {BACKEND_TOKEN}":
                    self._reply(401, {"error": {"code": "unauthorized"}})
                    return
                attachment_id = self.path.removeprefix(f"{_API}/attachments/")
                if attachment_id in outer.attachments:
                    outer.attachments.pop(attachment_id)
                    self._reply(200, {"deleted": attachment_id})
                else:
                    self._reply(404, {"error": {"code": "attachment_not_found"}})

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


class GreenfieldTelegramSurfaceTests(unittest.TestCase):
    def _boot(
        self,
        srv: _ConfigurableExpandedServer,
        bot: LoopbackBotApiServer,
        state_dir: Path,
        *,
        before_submit=None,
    ):
        stop = threading.Event()
        events: queue.Queue = queue.Queue()
        api = TelegramApi(FAKE_BOT_TOKEN, stop, api_base=bot.url)
        adapter = Adapter(srv.url, BACKEND_TOKEN)
        gate = TurnStartGate() if before_submit is None else None
        controller = Controller(
            adapter,
            chat_id="42",
            bot_id=api.bot_id,
            state_dir=state_dir,
            emit=events.put,
            before_submit=gate.wait if gate is not None else before_submit,
        )
        surface = TelegramSurface(
            api,
            controller,
            42,
            events,
            stop,
            start_gate=gate,
            edit_interval=0.05,
            typing_interval=0.0,
        )
        th = threading.Thread(target=surface.run_polling, kwargs={"poll_timeout": 1}, daemon=True)
        th.start()
        return surface, th

    def test_all_commands_keyboard_pickers_per_request_options_and_history(self) -> None:
        srv = _ConfigurableExpandedServer()
        self.addCleanup(srv.close)
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with tempfile.TemporaryDirectory() as tmp:
            surf, th = self._boot(srv, bot, Path(tmp) / "telegram")
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout=2.0)))
            _, cmds_call = bot.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
            cmd_names = [c["command"] for c in cmds_call["commands"]]
            for expected in ("start", "menu", "status", "settings", "cli", "model", "effort", "memory", "recall", "usage", "history", "activity", "cancel", "help"):
                self.assertIn(expected, cmd_names)
            for dropped in ("sessions", "new", "rename", "fork", "delete"):
                self.assertNotIn(dropped, cmd_names)

            uid = 0

            def put_msg(text: str, *, chat_id: int = 42, chat_type: str = "private", is_bot: bool = False):
                nonlocal uid
                uid += 1
                sender = {"id": chat_id}
                if is_bot:
                    sender["is_bot"] = True
                bot.updates.put({
                    "update_id": uid,
                    "message": {
                        "message_id": 1000 + uid,
                        "chat": {"id": chat_id, "type": chat_type},
                        "from": sender,
                        "text": text,
                    },
                })
                return uid

            def tap(msg_rec: dict, label_sub: str):
                nonlocal uid
                uid += 1
                btn = next(
                    b
                    for row in msg_rec["reply_markup"]["inline_keyboard"]
                    for b in row
                    if label_sub in b["text"]
                )
                bot.updates.put({
                    "update_id": uid,
                    "callback_query": {
                        "id": f"cb-{uid}",
                        "from": {"id": 42},
                        "data": btn["callback_data"],
                        "message": {"chat": {"id": 42, "type": "private"}, "message_id": msg_rec["message_id"]},
                    },
                })
                return btn["callback_data"]

            # 1. Access gate: unauthorized, group, bot silently ignored.
            s0 = bot.count()
            put_msg("hi", chat_id=99)
            put_msg("hi", chat_id=42, chat_type="group")
            put_msg("hi", chat_id=42, is_bot=True)
            time.sleep(0.15)
            self.assertEqual(bot.count(), s0)

            # 2. /start attaches 4-row keyboard; Hide menu removes it; /menu restores it.
            s = bot.count()
            put_msg("/start")
            _, start_msg = bot.wait_for(lambda item: item[0] == "sendMessage" and "Connected to h-agent" in item[1].get("text", ""), since=s, timeout=5.0)
            self.assertEqual(len(start_msg["reply_markup"]["keyboard"]), 4)
            s = bot.count()
            put_msg("🙈 Hide menu")
            _, hide_msg = bot.wait_for(lambda item: item[0] == "sendMessage" and item[1].get("reply_markup", {}).get("remove_keyboard") is True, since=s, timeout=5.0)
            self.assertIn("/menu", hide_msg["text"])
            s = bot.count()
            put_msg("/menu")
            bot.wait_for(lambda item: item[0] == "sendMessage" and len(item[1].get("reply_markup", {}).get("keyboard", [])) == 4, since=s, timeout=5.0)

            # 3. Dropped session management commands refused without 👀 or POST.
            posts_before = len(srv.recorded_posts)
            for cmd in ("/sessions", "/new", "/rename Foo", "/fork", "/delete"):
                s = bot.count()
                put_msg(cmd)
                bot.wait_for(lambda item: item[0] == "sendMessage" and SESSION_MGMT_REFUSAL in item[1].get("text", ""), since=s, timeout=5.0)
            self.assertEqual(len(srv.recorded_posts), posts_before)

            # 4. /status and /settings show read-only host settings, profiles, accounts, unavailable CLIs.
            s = bot.count()
            put_msg("/settings")
            _, set_msg = bot.wait_for(lambda item: item[0] == "sendMessage" and "Host settings (read-only):" in item[1].get("text", ""), since=s, timeout=5.0)
            self.assertIn("agy (not installed)", set_msg["text"])
            self.assertIn("Profiles (read-only):", set_msg["text"])
            self.assertIn("Accounts (read-only):", set_msg["text"])

            # 5. Select model, effort="", memory=5, then run a tool prompt -> verify exact wire payload & M1+M2+👀.
            s = bot.count()
            put_msg("/model claude-sonnet")
            bot.wait_for(lambda item: item[0] == "sendMessage" and "Model: claude-sonnet." in item[1].get("text", ""), since=s, timeout=5.0)
            s = bot.count()
            put_msg("/effort")
            _, eff_picker = bot.wait_for(lambda item: item[0] == "sendMessage" and "Choose effort" in item[1].get("text", ""), since=s, timeout=5.0)
            s = bot.count()
            tap(eff_picker, "CLI default")
            bot.wait_for(lambda item: item[0] == "sendMessage" and "Effort: CLI default." in item[1].get("text", ""), since=s, timeout=5.0)
            s = bot.count()
            put_msg("/memory 5")
            bot.wait_for(lambda item: item[0] == "sendMessage" and "Memory: 5t." in item[1].get("text", ""), since=s, timeout=5.0)

            srv.mode = "partial_usage"
            s = bot.count()
            put_msg("check tools")
            bot.wait_for(lambda item: item[0] == "setMessageReaction", since=s, timeout=5.0)
            bot.wait_for(
                lambda item: item[0] in ("sendMessage", "editMessageText")
                and "[claude] Echo: check tools" in item[1].get("text", "")
                and not item[1].get("reply_markup", {}).get("inline_keyboard"),
                since=s,
                timeout=5.0,
            )
            self.assertTrue(surf.wait_idle(timeout=5.0))
            last_post = srv.recorded_posts[-1]
            self.assertNotIn("conversation_id", last_post)
            self.assertEqual(last_post["model"], "claude-sonnet")
            self.assertEqual(last_post["effort"], "")
            self.assertEqual(last_post["history_turns"], 5)
            html_edits = [c[1]["text"] for c in bot.calls[s:] if c[1].get("parse_mode") == "HTML"]
            self.assertTrue(any("Read" in t and "denied" not in t for t in html_edits), html_edits)

            # 6. /usage shows partial last run + session totals.
            s = bot.count()
            put_msg("/usage")
            _, u_msg = bot.wait_for(lambda item: item[0] == "sendMessage" and "Last run (partial" in item[1].get("text", ""), since=s, timeout=5.0)
            self.assertIn("input_tokens: 50", u_msg["text"])
            self.assertIn("Session totals", u_msg["text"])

            # 7. CLI switch via sticky button keeps Memory=5, resets model & effort!
            s = bot.count()
            put_msg("⚙️ Codex")
            bot.wait_for(lambda item: item[0] == "sendMessage" and "Switched CLI to codex" in item[1].get("text", ""), since=s, timeout=5.0)
            srv.mode = "ok"
            s = bot.count()
            put_msg("after cli switch")
            bot.wait_for(
                lambda item: item[0] in ("sendMessage", "editMessageText")
                and "[codex] Echo: after cli switch" in item[1].get("text", "")
                and not item[1].get("reply_markup", {}).get("inline_keyboard"),
                since=s,
                timeout=5.0,
            )
            self.assertTrue(surf.wait_idle(timeout=5.0))
            codex_post = srv.recorded_posts[-1]
            self.assertEqual(codex_post.get("provider"), "codex")
            self.assertNotIn("conversation_id", codex_post)
            self.assertNotIn("model", codex_post)
            self.assertNotIn("effort", codex_post)
            self.assertEqual(codex_post.get("history_turns"), 5)

            # 8. /recall toggles 5 -> 0 -> None (service default).
            s = bot.count()
            put_msg("/recall")
            bot.wait_for(lambda item: item[0] == "sendMessage" and "Recall: Off" in item[1].get("text", ""), since=s, timeout=5.0)
            s = bot.count()
            put_msg("/recall")
            bot.wait_for(lambda item: item[0] == "sendMessage" and "Recall: On" in item[1].get("text", ""), since=s, timeout=5.0)

            # 9. /history renders page 1 and ‹ Older navigates to page 2 in place.
            s = bot.count()
            put_msg("/history")
            _, h1 = bot.wait_for(lambda item: item[0] == "sendMessage" and "Recent Q2" in item[1].get("text", ""), since=s, timeout=5.0)
            s = bot.count()
            tap(h1, "Older")
            bot.wait_for(lambda item: item[0] == "editMessageText" and "Old Q1" in item[1].get("text", ""), since=s, timeout=5.0)

    def test_error_matrix_stop_race_storage_failed_and_utf16_splitting(self) -> None:
        srv = _ConfigurableExpandedServer()
        self.addCleanup(srv.close)
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with tempfile.TemporaryDirectory() as tmp:
            surf, th = self._boot(srv, bot, Path(tmp) / "telegram")
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout=2.0)))
            bot.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)

            uid = 0

            def send(text: str):
                nonlocal uid
                uid += 1
                bot.updates.put({
                    "update_id": uid,
                    "message": {"message_id": 2000 + uid, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": text},
                })
                return uid

            def tap_btn(msg_rec: dict):
                nonlocal uid
                uid += 1
                btn = msg_rec["reply_markup"]["inline_keyboard"][0][0]
                bot.updates.put({
                    "update_id": uid,
                    "callback_query": {
                        "id": f"cb-{uid}",
                        "from": {"id": 42},
                        "data": btn["callback_data"],
                        "message": {"chat": {"id": 42, "type": "private"}, "message_id": msg_rec["message_id"]},
                    },
                })

            # 409 busy from another client (Telegram has no active turn) -> EXTERNAL_BUSY_TEXT, no /cancel advice, no 👀, no retry.
            srv.mode = "busy_409"
            posts_409 = len(srv.recorded_posts)
            s = bot.count()
            send("busy prompt")
            _, m409 = bot.wait_for(
                lambda item: item[0] in ("sendMessage", "editMessageText") and EXTERNAL_BUSY_TEXT in item[1].get("text", ""),
                since=s,
                timeout=5.0,
            )
            self.assertTrue(surf.wait_idle(timeout=5.0))
            self.assertEqual(len(srv.recorded_posts), posts_409 + 1)
            self.assertEqual([c for c in bot.calls[s:] if c[0] == "setMessageReaction"], [])
            self.assertFalse(m409.get("reply_markup", {}).get("inline_keyboard"))
            self.assertNotIn("/cancel", m409["text"])

            # 503 startup timeout -> UNCERTAIN_TEXT, no 👀, no Check status, no auto-retry.
            srv.mode = "timeout_503"
            posts_503 = len(srv.recorded_posts)
            s = bot.count()
            send("503 prompt")
            _, m503 = bot.wait_for(lambda item: item[0] in ("sendMessage", "editMessageText") and UNCERTAIN_TEXT in item[1].get("text", ""), since=s, timeout=5.0)
            self.assertTrue(surf.wait_idle(timeout=5.0))
            self.assertEqual(len(srv.recorded_posts), posts_503 + 1)
            self.assertEqual([c for c in bot.calls[s:] if c[0] == "setMessageReaction"], [])
            self.assertFalse(m503.get("reply_markup", {}).get("inline_keyboard"))
            self.assertFalse(any("Check status" in str(c) for c in bot.calls[s:]))

            # 401, 403, 413 -> safe messages, no 👀, no token leak.
            for mode, snippet in (
                ("unauth_401", "authentication failed"),
                ("forbidden_403", "capability disabled"),
                ("too_large_413", "limit"),
            ):
                srv.mode = mode
                s = bot.count()
                send(f"test {mode}")
                _, rec = bot.wait_for(
                    lambda item, sn=snippet: item[0] in ("sendMessage", "editMessageText")
                    and sn in item[1].get("text", "").lower(),
                    since=s,
                    timeout=5.0,
                )
                self.assertTrue(surf.wait_idle(timeout=5.0))
                self.assertEqual([c for c in bot.calls[s:] if c[0] == "setMessageReaction"], [])
                self.assertNotIn(BACKEND_TOKEN, rec["text"])

            # 410 -> GET completed recovery.
            srv.mode = "gap_410_ok"
            s = bot.count()
            send("410 ok")
            bot.wait_for(lambda item: item[0] in ("sendMessage", "editMessageText") and "Recovered from 410 via GET." in item[1].get("text", ""), since=s, timeout=5.0)
            self.assertTrue(surf.wait_idle(timeout=5.0))

            # 410 -> storage_failed (no response) -> safe warning, no invented text.
            srv.mode = "gap_410_storage"
            s = bot.count()
            send("410 storage")
            bot.wait_for(
                lambda item: item[0] in ("sendMessage", "editMessageText")
                and "Could not save this exchange." in item[1].get("text", ""),
                since=s,
                timeout=5.0,
            )
            self.assertTrue(surf.wait_idle(timeout=5.0))

            # 404 evicted run -> UNCERTAIN + 🔍 Check status button recovers answer on tap.
            srv.mode = "evicted_404"
            s = bot.count()
            send("evicted run")
            _, chk_msg = bot.wait_for(
                lambda item: item[0] == "sendMessage"
                and any("Check status" in b["text"] for row in item[1].get("reply_markup", {}).get("inline_keyboard", []) for b in row),
                since=s,
                timeout=5.0,
            )
            self.assertTrue(surf.wait_idle(timeout=5.0))
            s2 = bot.count()
            tap_btn(chk_msg)
            bot.wait_for(lambda item: item[0] == "sendMessage" and "Recovered via Check status!" in item[1].get("text", ""), since=s2, timeout=5.0)
            self.assertTrue(surf.wait_idle(timeout=5.0))

            # Stop preserving partial output (+ own active turn busy keeps BUSY_TEXT with Stop / /cancel).
            srv.mode = "stop_hold"
            s = bot.count()
            send("hold to stop")
            _, partial = bot.wait_for(
                lambda item: item[0] in ("sendMessage", "editMessageText")
                and "Halfway answer" in item[1].get("text", "")
                and bool(item[1].get("reply_markup", {}).get("inline_keyboard")),
                since=s,
                timeout=5.0,
            )
            # Second prompt while Telegram's own turn is active -> BUSY_TEXT (Stop or /cancel), no extra POST, no 👀.
            posts_active = len(srv.recorded_posts)
            s_own_busy = bot.count()
            send("second prompt while own turn active")
            bot.wait_for(
                lambda item: item[0] == "sendMessage" and BUSY_TEXT in item[1].get("text", ""),
                since=s_own_busy,
                timeout=5.0,
            )
            self.assertEqual(len(srv.recorded_posts), posts_active)
            self.assertEqual([c for c in bot.calls[s_own_busy:] if c[0] == "setMessageReaction"], [])
            tap_btn(partial)
            bot.wait_for(
                lambda item: item[0] in ("sendMessage", "editMessageText")
                and "Halfway answer..." in item[1].get("text", "")
                and "⏹ Stopped." in item[1].get("text", ""),
                since=s,
                timeout=5.0,
            )
            self.assertTrue(surf.wait_idle(timeout=5.0))

            # Cancel racing completion (409 finished -> GET delivers completed answer).
            srv.mode = "cancel_409_finished"
            s = bot.count()
            send("race finish")
            _, racing = bot.wait_for(
                lambda item: item[0] in ("sendMessage", "editMessageText")
                and "Finished before cancel" in item[1].get("text", "")
                and bool(item[1].get("reply_markup", {}).get("inline_keyboard")),
                since=s,
                timeout=5.0,
            )
            tap_btn(racing)
            bot.wait_for(
                lambda item: item[0] in ("sendMessage", "editMessageText")
                and "Completed winning cancel race." in item[1].get("text", ""),
                since=s,
                timeout=5.0,
            )
            self.assertTrue(surf.wait_idle(timeout=5.0))

            # Lossless 4,000 UTF-16 splitting with astral emoji.
            srv.mode = "long_utf16"
            s = bot.count()
            send("make long reply")
            bot.wait_for(
                lambda item: item[0] == "sendMessage" and "Paragraph 😀" in item[1].get("text", ""),
                since=s,
                timeout=5.0,
            )
            self.assertTrue(surf.wait_idle(timeout=5.0))
            delivered = [c[1]["text"] for c in bot.calls[s:] if c[0] in ("sendMessage", "editMessageText") and "Paragraph 😀" in c[1].get("text", "")]
            self.assertGreaterEqual(len(delivered), 2)
            for chunk in delivered:
                self.assertLessEqual(utf16_len(chunk), TELEGRAM_MAX_UTF16)

    def test_restart_dedup_persistence_and_fixed_model_readonly(self) -> None:
        srv = _ConfigurableExpandedServer(fixed_model="qwen4-local")
        self.addCleanup(srv.close)
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "telegram"
            surf1, th1 = self._boot(srv, bot, state_dir)
            try:
                bot.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
                # Fixed model shows read-only notice, no picker.
                s = bot.count()
                bot.updates.put({"update_id": 1, "message": {"message_id": 301, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "/model"}})
                _, mrec = bot.wait_for(lambda item: item[0] == "sendMessage" and "fixed by the backend: qwen4-local" in item[1].get("text", ""), since=s, timeout=5.0)
                self.assertNotIn("inline_keyboard", mrec.get("reply_markup") or {})

                # Activity off + prompt with update_id=50 persisted.
                s = bot.count()
                bot.updates.put({"update_id": 2, "message": {"message_id": 302, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "/activity off"}})
                bot.wait_for(lambda item: item[0] == "sendMessage" and "Activity: Off." in item[1].get("text", ""), since=s, timeout=5.0)
                s = bot.count()
                bot.updates.put({"update_id": 50, "message": {"message_id": 350, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "persist me"}})
                bot.wait_for(lambda item: item[0] in ("sendMessage", "editMessageText") and "[claude] Echo: persist me" in item[1].get("text", ""), since=s, timeout=5.0)
                self.assertTrue(surf1.wait_idle(timeout=5.0))
                self.assertNotIn("model", srv.recorded_posts[-1])
                self.assertEqual([c for c in bot.calls[s:] if c[1].get("parse_mode") == "HTML"], [])
            finally:
                surf1.stop(timeout_s=2.0)
                th1.join(timeout=2.0)

            # Restart on same state_dir with a fresh Bot API server -> update_id=50 ignored, Activity stays Off.
            posts_before = len(srv.recorded_posts)
            bot2 = LoopbackBotApiServer(FAKE_BOT_TOKEN)
            self.addCleanup(bot2.close)
            surf2, th2 = self._boot(srv, bot2, state_dir)
            try:
                bot2.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
                s_rep = bot2.count()
                bot2.updates.put({"update_id": 50, "message": {"message_id": 350, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "persist me"}})
                time.sleep(0.2)
                self.assertEqual(len(srv.recorded_posts), posts_before)
                bot2.updates.put({"update_id": 51, "message": {"message_id": 351, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "/status"}})
                bot2.wait_for(lambda item: item[0] == "sendMessage" and "Activity: Off" in item[1].get("text", ""), since=s_rep, timeout=5.0)
            finally:
                surf2.stop(timeout_s=2.0)
                th2.join(timeout=2.0)

    def test_subprocess_entrypoint_exit_codes_sigterm_and_demo_tool(self) -> None:
        # 1. Zero-side-effect import under python3 -I with empty env.
        code = (
            "import importlib.util, sys, threading\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "assert importlib.util.find_spec('h_ui.surfaces.telegram') is not None\n"
            "import h_ui.surfaces.telegram\n"
            "assert threading.active_count() == 1\n"
        )
        res_imp = subprocess.run([sys.executable, "-I", "-c", code], env={}, capture_output=True, text=True, timeout=5.0, check=False)
        self.assertEqual(res_imp.returncode, 0, res_imp.stderr)

        def run_mod(extra_env: dict[str, str]):
            env = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(REPO_ROOT), **extra_env}
            return subprocess.run([sys.executable, "-s", "-m", "h_ui.surfaces.telegram"], env=env, capture_output=True, text=True, timeout=5.0, check=False)

        # 2. Invalid env -> exit 2.
        r_bad = run_mod({"BACKEND_URL": "https://127.0.0.1:8080", "BACKEND_TOKEN": BACKEND_TOKEN, "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN, "TELEGRAM_ALLOWED_CHAT_IDS": "42"})
        self.assertEqual(r_bad.returncode, 2)
        self.assertNotIn(BACKEND_TOKEN, r_bad.stderr)

        # 3. Backend 401 & 403 -> exit 2.
        for code_num in (401, 403):
            bad_srv = _ConfigurableExpandedServer(caps_status=code_num)
            self.addCleanup(bad_srv.close)
            r = run_mod({"BACKEND_URL": bad_srv.url, "BACKEND_TOKEN": BACKEND_TOKEN, "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN, "TELEGRAM_ALLOWED_CHAT_IDS": "42"})
            self.assertEqual(r.returncode, 2)
            self.assertNotIn(BACKEND_TOKEN, r.stderr)

        # 4. Telegram 401 -> exit 1 promptly.
        ok_srv = _ConfigurableExpandedServer()
        self.addCleanup(ok_srv.close)
        bad_bot = LoopbackBotApiServer(FAKE_BOT_TOKEN, fail_method={"setMyCommands": (401, "Unauthorized")})
        self.addCleanup(bad_bot.close)
        with tempfile.TemporaryDirectory() as tmp:
            r_tg = run_mod({"BACKEND_URL": ok_srv.url, "BACKEND_TOKEN": BACKEND_TOKEN, "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN, "TELEGRAM_ALLOWED_CHAT_IDS": "42", "TELEGRAM_API_BASE": bad_bot.url, "XDG_STATE_HOME": tmp})
            self.assertEqual(r_tg.returncode, 1)
            self.assertNotIn(FAKE_BOT_TOKEN, r_tg.stderr)

            # 5. Clean SIGTERM -> exit 0.
            ok_bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
            self.addCleanup(ok_bot.close)
            env_ok = {"PATH": os.environ.get("PATH", ""), "PYTHONPATH": str(REPO_ROOT), "BACKEND_URL": ok_srv.url, "BACKEND_TOKEN": BACKEND_TOKEN, "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN, "TELEGRAM_ALLOWED_CHAT_IDS": "42", "TELEGRAM_API_BASE": ok_bot.url, "XDG_STATE_HOME": tmp}
            with subprocess.Popen([sys.executable, "-s", "-m", "h_ui.surfaces.telegram", "--ignored"], env=env_ok, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True) as proc:
                try:
                    ok_bot.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
                    t0 = time.monotonic()
                    proc.send_signal(signal.SIGTERM)
                    _o, err = proc.communicate(timeout=5.0)
                    self.assertEqual(proc.returncode, 0, err)
                    self.assertLess(time.monotonic() - t0, 3.0)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate(timeout=2.0)

        # 6. Offline demo tool runs and renders full transcript.
        transcript = run_demo()
        for expected in ("kb_rows=4", "<b>Activity</b>", "Checked via claude.", "Switched CLI to codex", "Run outcome unknown.", "Could not save this exchange."):
            self.assertIn(expected, transcript)

    def test_entrypoint_without_telegram_api_base_defaults_to_https_telegram(self) -> None:
        from unittest import mock
        from h_ui.surfaces.telegram import __main__ as tg_main

        ok_srv = _ConfigurableExpandedServer()
        self.addCleanup(ok_srv.close)
        captured: list[TelegramApi] = []

        def fake_run_polling(surface_self, *, poll_timeout: int = 25) -> None:
            captured.append(surface_self._api)

        def fail_network(*_args, **_kwargs):
            raise AssertionError("Telegram network call must not occur in default api_base test")

        with tempfile.TemporaryDirectory() as tmp_state:
            env = {
                "BACKEND_URL": ok_srv.url,
                "BACKEND_TOKEN": BACKEND_TOKEN,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
                "XDG_STATE_HOME": tmp_state,
            }
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(TelegramSurface, "run_polling", fake_run_polling),
                mock.patch.object(TelegramApi, "_open_conn", fail_network),
            ):
                rc = tg_main.main()
        self.assertEqual(rc, 0)
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0].api_base, "https://api.telegram.org")
        self.assertEqual((captured[0]._scheme, captured[0]._host, captured[0]._port), ("https", "api.telegram.org", 443))

    def test_pre_dispatch_stop_suppresses_post_and_startup_recovery_check(self) -> None:
        srv = _ConfigurableExpandedServer()
        self.addCleanup(srv.close)
        bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with tempfile.TemporaryDirectory() as tmp:
            state_dir = Path(tmp) / "telegram"
            hold = threading.Event()
            entered = threading.Event()

            def slow_before_submit(_tid: str) -> None:
                entered.set()
                hold.wait(timeout=5.0)

            surf1, th1 = self._boot(srv, bot, state_dir, before_submit=slow_before_submit)
            try:
                bot.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
                s = bot.count()
                bot.updates.put({"update_id": 1, "message": {"message_id": 901, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "cancel before post"}})
                _, thinking = bot.wait_for(
                    lambda item: item[0] == "sendMessage"
                    and "thinking" in item[1].get("text", "")
                    and bool(item[1].get("reply_markup", {}).get("inline_keyboard")),
                    since=s,
                    timeout=5.0,
                )
                self.assertTrue(entered.wait(timeout=5.0))
                stop_cb = thinking["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
                bot.updates.put({
                    "update_id": 2,
                    "callback_query": {
                        "id": "cb-early-stop",
                        "from": {"id": 42},
                        "message": {"message_id": thinking["message_id"], "chat": {"id": 42, "type": "private"}},
                        "data": stop_cb,
                    },
                })
                bot.wait_for(
                    lambda item: item[0] in ("sendMessage", "editMessageText") and "⏹ Stopped." in item[1].get("text", ""),
                    since=s,
                    timeout=5.0,
                )
                hold.set()
                self.assertTrue(surf1.wait_idle(timeout=5.0))
                self.assertEqual(srv.recorded_posts, [])
                self.assertEqual([c for c in bot.calls[s:] if c[0] == "setMessageReaction"], [])
            finally:
                hold.set()
                surf1.stop(timeout_s=2.0)
                th1.join(timeout=2.0)

            # Persist an uncertain run checkpoint via evicted_404 without tapping Check status, then restart.
            srv.mode = "evicted_404"
            bot2 = LoopbackBotApiServer(FAKE_BOT_TOKEN)
            self.addCleanup(bot2.close)
            surf2, th2 = self._boot(srv, bot2, state_dir)
            try:
                bot2.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
                s_ev = bot2.count()
                bot2.updates.put({"update_id": 10, "message": {"message_id": 910, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "crash mid run"}})
                bot2.wait_for(
                    lambda item: item[0] == "sendMessage"
                    and any("Check status" in b["text"] for row in item[1].get("reply_markup", {}).get("inline_keyboard", []) for b in row),
                    since=s_ev,
                    timeout=5.0,
                )
                self.assertTrue(surf2.wait_idle(timeout=5.0))
            finally:
                surf2.stop(timeout_s=2.0)
                th2.join(timeout=2.0)

            # Restart on same state_dir -> startup emits recovery notice with single-use 🔍 Check status button.
            bot3 = LoopbackBotApiServer(FAKE_BOT_TOKEN)
            self.addCleanup(bot3.close)
            surf3, th3 = self._boot(srv, bot3, state_dir)
            try:
                _, rec_msg = bot3.wait_for(
                    lambda item: item[0] == "sendMessage"
                    and "previous run was interrupted" in item[1].get("text", "").lower()
                    and any("Check status" in b["text"] for row in item[1].get("reply_markup", {}).get("inline_keyboard", []) for b in row),
                    timeout=5.0,
                )
                chk_cb = rec_msg["reply_markup"]["inline_keyboard"][0][0]["callback_data"]
                s_tap = bot3.count()
                bot3.updates.put({
                    "update_id": 11,
                    "callback_query": {
                        "id": "cb-rec-chk",
                        "from": {"id": 42},
                        "message": {"message_id": rec_msg["message_id"], "chat": {"id": 42, "type": "private"}},
                        "data": chk_cb,
                    },
                })
                bot3.wait_for(
                    lambda item: item[0] == "sendMessage" and "Recovered via Check status!" in item[1].get("text", ""),
                    since=s_tap,
                    timeout=5.0,
                )
                self.assertTrue(surf3.wait_idle(timeout=5.0))
            finally:
                surf3.stop(timeout_s=2.0)
                th3.join(timeout=2.0)

    @unittest.skipUnless(AGENT_SOURCE, "set H_UI_AGENT_SOURCE to h-agent single-serve 6507f4a")
    def test_optional_scripted_6507f4a_live_contract(self) -> None:
        root = Path(AGENT_SOURCE).resolve()
        spec = importlib.util.spec_from_file_location("serve_fixture_tg", root / "tests/ci/serve_contract_test.py")
        fixture = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(fixture)
        with tempfile.TemporaryDirectory() as tmp:
            server = fixture.Contract()
            server.root = Path(tmp) / "srv"
            server.bin = server.root / "install/bin"
            server.bin.mkdir(parents=True)
            for item in (root / "h-app").iterdir():
                if item.is_file():
                    dest = server.bin / item.name
                    shutil.copyfile(item, dest)
                    dest.chmod(0o644 if item.suffix == ".py" else 0o755)
            for provider in fixture.PROVIDERS:
                exe = server.bin / provider
                exe.write_text(fixture.RECORDER)
                exe.chmod(0o700)
            (server.bin / "python3").symlink_to(sys.executable)
            self.addCleanup(server.doCleanups)
            server.setUp()

            bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
            self.addCleanup(bot.close)
            stop = threading.Event()
            events: queue.Queue = queue.Queue()
            api = TelegramApi(FAKE_BOT_TOKEN, stop, api_base=bot.url)
            gate = TurnStartGate()
            adapter = Adapter(f"http://127.0.0.1:{server.port}", server.token)
            controller = Controller(
                adapter,
                chat_id="42",
                bot_id=api.bot_id,
                state_dir=Path(tmp) / "state",
                emit=events.put,
                before_submit=gate.wait,
            )
            surf = TelegramSurface(api, controller, 42, events, stop, start_gate=gate, edit_interval=0.05, typing_interval=0.0)
            th = threading.Thread(target=surf.run_polling, kwargs={"poll_timeout": 1}, daemon=True)
            th.start()
            self.addCleanup(lambda: (surf.stop(timeout_s=2.0), th.join(timeout=2.0)))

            bot.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
            uid = 0

            def send(text: str):
                nonlocal uid
                uid += 1
                bot.updates.put({"update_id": uid, "message": {"message_id": 4000 + uid, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": text}})

            s = bot.count()
            send("hello from claude")
            bot.wait_for(lambda item: item[0] == "setMessageReaction", since=s, timeout=5.0)
            bot.wait_for(lambda item: item[0] in ("sendMessage", "editMessageText") and "answer-claude" in item[1].get("text", ""), since=s, timeout=10.0)
            self.assertTrue(surf.wait_idle(timeout=5.0))

            s = bot.count()
            send("⚙️ Codex")
            bot.wait_for(lambda item: item[0] == "sendMessage" and "Switched CLI to codex" in item[1].get("text", ""), since=s, timeout=5.0)
            send("/effort low")
            bot.wait_for(lambda item: item[0] == "sendMessage" and "Effort: low." in item[1].get("text", ""), since=s, timeout=5.0)
            send("/memory 1")
            bot.wait_for(lambda item: item[0] == "sendMessage" and "Memory: 1t." in item[1].get("text", ""), since=s, timeout=5.0)

            s = bot.count()
            send("follow up on codex")
            bot.wait_for(lambda item: item[0] in ("sendMessage", "editMessageText") and "answer-codex" in item[1].get("text", ""), since=s, timeout=10.0)
            self.assertTrue(surf.wait_idle(timeout=5.0))

            s = bot.count()
            send("/history")
            _, hmsg = bot.wait_for(lambda item: item[0] == "sendMessage" and "hello from claude" in item[1].get("text", ""), since=s, timeout=5.0)
            self.assertIn("follow up on codex", hmsg["text"])


if __name__ == "__main__":
    unittest.main()
