"""Tests for the narrow fixed-session standalone Telegram PoC (`h_ui.surfaces.telegram_fixed`)."""
from __future__ import annotations

import http.client
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from h_ui.surfaces.telegram.api import TelegramApi
from h_ui.surfaces.telegram_fixed import (
    BUSY_TEXT,
    FIXED_COMMANDS,
    START_FAILED_TEXT,
    UNCERTAIN_TEXT,
    UNSUPPORTED_CMD_TEXT,
    CancelSignal,
    FixedAgentClient,
    FixedConfigError,
    FixedStateStore,
    FixedTelegramSurface,
    load_fixed_config,
    state_file_path,
)
from tools.demo_telegram_fixed import (
    DEMO_BACKEND_TOKEN,
    LoopbackBotApiServer,
    _LoopbackNarrowAgentServer,
    run_demo,
)

_API = "/api/v1"
REPO_ROOT = Path(__file__).resolve().parent.parent
FAKE_BOT_TOKEN = "777888:FIXED_POC_LOOPBACK_TOKEN"
BACKEND_TOKEN = "fixed-poc-backend-token"


class _ConfigurableNarrowServer:
    """Real loopback narrow h-agent HTTP/SSE server for edge-case tests."""

    def __init__(self, *, caps_status: int = 200) -> None:
        self.caps_status = caps_status
        self.post_runs_count = 0
        self.cancel_calls: list[str] = []
        self.seen_requests: list[tuple[str, str]] = []
        self.last_post_body: dict | None = None
        self.last_cancel_body_len: int | None = None
        self.mode = "ok"  # "ok" | "busy_409" | "start_503" | "drop_post" | "not_found_404" | "gap_410" | "cancel_409"
        self._lock = threading.Lock()
        self._seq = 0
        self._runs: dict[str, dict] = {}
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format, *_args):
                return

            def _reply(self, code: int, body: dict) -> None:
                raw = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                path, _sep, _query = self.path.partition("?")
                with outer._lock:
                    outer.seen_requests.append(("GET", path))
                if path == "/healthz":
                    self._reply(200, {"ok": True})
                    return
                if self.headers.get("Authorization") != f"Bearer {BACKEND_TOKEN}":
                    self._reply(401, {"error": {"code": "unauthorized"}})
                    return
                if path == f"{_API}/capabilities":
                    if outer.caps_status != 200:
                        self._reply(outer.caps_status, {"error": {"code": "unauthorized"}})
                        return
                    self._reply(200, {"session": "ospf", "provider": "claude"})
                    return
                runs_prefix = f"{_API}/runs/"
                if path.startswith(runs_prefix) and path.endswith("/events"):
                    run_id = path[len(runs_prefix) : -len("/events")]
                    if "/" in run_id or not run_id:
                        self._reply(404, {"error": {"code": "not_found"}})
                        return
                    with outer._lock:
                        run = outer._runs.get(run_id)
                    if run is None or run["mode"] == "not_found_404":
                        self._reply(404, {"error": {"code": "not_found"}})
                        return
                    if run["mode"] in ("gap_410_realistic", "gap_410_synthetic", "gap_410_poll_complete"):
                        self._reply(410, {"error": {"code": "replay_expired"}})
                        return
                    self.send_response(200)
                    self.send_header("Content-Type", "text/event-stream")
                    self.end_headers()

                    def emit(seq: int, payload: dict) -> None:
                        self.wfile.write(f"id: {seq}\ndata: {json.dumps(payload)}\n\n".encode("utf-8"))
                        self.wfile.flush()

                    if run["mode"] == "cancel_409":
                        emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": "claude"})
                        emit(2, {"type": "assistant.message", "sequence": 2, "run_id": run_id, "provider": "claude", "text": "Already finished!"})
                        return

                    emit(1, {"type": "run.started", "sequence": 1, "run_id": run_id, "provider": "claude"})
                    emit(2, {"type": "tool.started", "sequence": 2, "run_id": run_id, "provider": "claude", "tool": "Read", "call_id": "t1"})
                    time.sleep(0.06)
                    emit(3, {"type": "tool.completed", "sequence": 3, "run_id": run_id, "provider": "claude", "tool": "Read", "call_id": "t1", "outcome": "denied"})
                    time.sleep(0.06)
                    emit(4, {"type": "assistant.delta", "sequence": 4, "run_id": run_id, "provider": "claude", "text": "Echo: " + run["prompt"]})
                    res = {
                        "type": "run.completed",
                        "sequence": 5,
                        "run_id": run_id,
                        "provider": "claude",
                        "duration_ms": 20,
                        "status": "completed",
                        "response": "Echo: " + run["prompt"],
                    }
                    with outer._lock:
                        run["status"] = "completed"
                        run["result"] = res
                    emit(5, res)
                    return

                if path.startswith(runs_prefix) and "/" not in path[len(runs_prefix) :]:
                    run_id = path[len(runs_prefix) :]
                    with outer._lock:
                        run = outer._runs.get(run_id)
                        if run is None or run["mode"] == "not_found_404":
                            self._reply(404, {"error": {"code": "not_found"}})
                            return
                        if run["mode"] == "gap_410_poll_complete":
                            run["polls"] = run.get("polls", 0) + 1
                            if run["polls"] >= 2 and "result" not in run:
                                run["status"] = "completed"
                                run["result"] = {
                                    "type": "run.completed",
                                    "sequence": 6,
                                    "run_id": run_id,
                                    "provider": "claude",
                                    "duration_ms": 40,
                                    "status": "completed",
                                    "response": "Recovered via GET after 410.",
                                }
                        payload = {"run_id": run_id, "status": run["status"]}
                        if "result" in run:
                            payload["result"] = run["result"]
                    self._reply(200, payload)
                    return

                self._reply(404, {"error": {"code": "not_found"}})

            def do_POST(self):
                path, _sep, _query = self.path.partition("?")
                with outer._lock:
                    outer.seen_requests.append(("POST", path))
                if self.headers.get("Authorization") != f"Bearer {BACKEND_TOKEN}":
                    self._reply(401, {"error": {"code": "unauthorized"}})
                    return
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b""
                if path == f"{_API}/runs":
                    if self.headers.get_content_type() != "application/json":
                        self._reply(415, {"error": {"code": "expected_json"}})
                        return
                    try:
                        body = json.loads(raw.decode("utf-8"))
                    except (UnicodeDecodeError, ValueError):
                        self._reply(400, {"error": {"code": "invalid_prompt"}})
                        return
                    if (
                        not isinstance(body, dict)
                        or set(body) != {"prompt"}
                        or not isinstance(body["prompt"], str)
                        or not body["prompt"].strip()
                        or "\0" in body["prompt"]
                    ):
                        self._reply(400, {"error": {"code": "invalid_prompt"}})
                        return
                    with outer._lock:
                        outer.post_runs_count += 1
                        outer.last_post_body = dict(body)
                        mode = outer.mode
                        if mode == "drop_post":
                            self.connection.shutdown(socket.SHUT_RDWR)
                            self.connection.close()
                            return
                        if mode == "busy_409":
                            self._reply(409, {"error": {"code": "busy"}})
                            return
                        if mode == "start_503":
                            self._reply(503, {"error": {"code": "startup_timeout"}})
                            return
                        outer._seq += 1
                        run_id = f"run-{outer._seq}"
                        rec = {"mode": mode, "prompt": body["prompt"], "status": "running"}
                        if mode == "gap_410_realistic":
                            # Realistic single-serve run.failed: error only, never carries response.
                            rec["status"] = "failed"
                            rec["result"] = {
                                "type": "run.failed",
                                "sequence": 8,
                                "run_id": run_id,
                                "provider": "claude",
                                "duration_ms": 50,
                                "status": "failed",
                                "error": {"code": "storage_failed", "message": "commit failed"},
                            }
                        elif mode == "gap_410_synthetic":
                            # SYNTHETIC defensive case: keeps response only if a terminal ever carries one.
                            rec["status"] = "failed"
                            rec["result"] = {
                                "type": "run.failed",
                                "sequence": 8,
                                "run_id": run_id,
                                "provider": "claude",
                                "duration_ms": 50,
                                "status": "failed",
                                "response": "Kept answer text.",
                                "error": {"code": "storage_failed", "message": "commit failed"},
                            }
                        elif mode == "cancel_409":
                            rec["status"] = "completed"
                            rec["result"] = {
                                "type": "run.completed",
                                "sequence": 3,
                                "run_id": run_id,
                                "provider": "claude",
                                "duration_ms": 15,
                                "status": "completed",
                                "response": "Already finished!",
                            }
                        outer._runs[run_id] = rec
                    self._reply(202, {"run_id": run_id, "status": "running"})
                    return

                runs_prefix = f"{_API}/runs/"
                if path.startswith(runs_prefix) and path.endswith("/cancel"):
                    if length:
                        self._reply(400, {"error": {"code": "invalid_body"}})
                        return
                    run_id = path[len(runs_prefix) : -len("/cancel")]
                    if "/" in run_id or not run_id:
                        self._reply(404, {"error": {"code": "not_found"}})
                        return
                    with outer._lock:
                        outer.last_cancel_body_len = length
                        outer.cancel_calls.append(run_id)
                        run = outer._runs.get(run_id)
                        if run is None:
                            self._reply(404, {"error": {"code": "not_found"}})
                            return
                        if run["status"] in ("completed", "failed", "cancelled"):
                            self._reply(409, {"error": {"code": "finished"}})
                            return
                    self._reply(202, {"run_id": run_id, "status": "running"})
                    return

                if length:
                    self._reply(400, {"error": {"code": "invalid_body"}})
                    return
                self._reply(404, {"error": {"code": "not_found"}})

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


class FixedConfigTests(unittest.TestCase):
    def _base_env(self) -> dict[str, str]:
        return {
            "BACKEND_URL": "http://127.0.0.1:8080",
            "BACKEND_TOKEN": BACKEND_TOKEN,
            "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
            "TELEGRAM_ALLOWED_CHAT_IDS": "42",
        }

    def test_valid_config_and_secret_redaction_in_repr(self) -> None:
        cfg = load_fixed_config(self._base_env())
        self.assertEqual(cfg.backend_url, "http://127.0.0.1:8080")
        self.assertEqual(cfg.allowed_chat_id, 42)
        self.assertIsNone(cfg.telegram_api_base)
        self.assertNotIn(BACKEND_TOKEN, repr(cfg))
        self.assertNotIn(FAKE_BOT_TOKEN, repr(cfg))

        env = dict(self._base_env(), TELEGRAM_API_BASE="http://localhost:9000/", XDG_STATE_HOME="/tmp/fixed-state")
        cfg2 = load_fixed_config(env)
        self.assertEqual(cfg2.telegram_api_base, "http://localhost:9000")
        self.assertEqual(cfg2.state_dir, Path("/tmp/fixed-state/h-ui/fixed"))

    def test_rejects_non_loopback_https_and_bad_chat_ids(self) -> None:
        bad_cases = [
            {"BACKEND_URL": "https://127.0.0.1:8080"},
            {"BACKEND_URL": "http://172.16.1.34:8080"},
            {"BACKEND_URL": "http://user:pass@127.0.0.1:8080"},
            {"BACKEND_URL": "http://127.0.0.1:8080?x=1"},
            {"TELEGRAM_ALLOWED_CHAT_IDS": "11,22"},
            {"TELEGRAM_ALLOWED_CHAT_IDS": "-100123"},
            {"TELEGRAM_ALLOWED_CHAT_IDS": "0"},
            {"TELEGRAM_ALLOWED_CHAT_IDS": ""},
            {"TELEGRAM_API_BASE": "https://api.telegram.org"},
            {"TELEGRAM_API_BASE": "http://10.0.0.5:8081"},
            {"BACKEND_TOKEN": "   "},
            {"TELEGRAM_BOT_TOKEN": "not-a-token"},
        ]
        for override in bad_cases:
            env = dict(self._base_env(), **override)
            with self.assertRaises(FixedConfigError, msg=f"expected failure for {override}"):
                load_fixed_config(env)


class FixedAdapterAndSurfaceTests(unittest.TestCase):
    def test_api_v1_prefix_enforced_and_bare_paths_rejected(self) -> None:
        # Both fixture servers must reject bare routes (matching real single-serve)
        # so bare-path regressions always fail tests.
        def raw_req(url: str, token: str, method: str, path: str, body: dict | None = None) -> int:
            host_port = url.removeprefix("http://")
            host, port_s = host_port.split(":")
            conn = http.client.HTTPConnection(host, int(port_s), timeout=5.0)
            try:
                headers = {"Authorization": f"Bearer {token}"}
                payload = None
                if body is not None:
                    payload = json.dumps(body).encode("utf-8")
                    headers["Content-Type"] = "application/json"
                conn.request(method, path, payload, headers)
                resp = conn.getresponse()
                resp.read()
                return resp.status
            finally:
                conn.close()

        test_srv = _ConfigurableNarrowServer()
        self.addCleanup(test_srv.close)
        demo_srv = _LoopbackNarrowAgentServer()
        self.addCleanup(demo_srv.close)

        for srv_url, tok in ((test_srv.url, BACKEND_TOKEN), (demo_srv.url, DEMO_BACKEND_TOKEN)):
            self.assertEqual(raw_req(srv_url, tok, "GET", "/capabilities"), 404)
            self.assertIn(raw_req(srv_url, tok, "POST", "/runs", {"prompt": "hi"}), (400, 404))
            self.assertEqual(raw_req(srv_url, tok, "GET", "/runs/run-1"), 404)
            self.assertEqual(raw_req(srv_url, tok, "GET", "/runs/run-1/events?after=0"), 404)
            self.assertEqual(raw_req(srv_url, tok, "POST", "/runs/run-1/cancel"), 404)
            # Strict POST /api/v1/runs schema and empty-body cancel check.
            self.assertEqual(raw_req(srv_url, tok, "POST", f"{_API}/runs", {"prompt": "hi", "extra": 1}), 400)
            self.assertEqual(raw_req(srv_url, tok, "POST", f"{_API}/runs/run-1/cancel", {"x": 1}), 400)

        # Every route FixedAgentClient constructs (except /healthz) must carry the /api/v1 prefix.
        test_srv.seen_requests.clear()
        client = FixedAgentClient(test_srv.url, BACKEND_TOKEN, poll_interval=0.02)
        self.assertTrue(client.healthz())
        self.assertEqual(client.capabilities().session, "ospf")
        sub = client.submit("exact body check", CancelSignal())
        self.assertEqual(sub.kind, "accepted")
        self.assertEqual(test_srv.last_post_body, {"prompt": "exact body check"})
        self.assertIsNotNone(sub.run_id)
        _ = client.get_run(sub.run_id)
        items = list(client.stream_events(sub.run_id, threading.Event()))
        self.assertEqual(items[-1].terminal.status, "completed")
        self.assertEqual(client.cancel(sub.run_id), "finished")
        self.assertEqual(test_srv.last_cancel_body_len, 0)

        for method, path in test_srv.seen_requests:
            if path == "/healthz":
                self.assertEqual(method, "GET")
            else:
                self.assertTrue(path.startswith(f"{_API}/"), f"non-/api/v1 request: {method} {path}")

    def test_narrow_api_edge_cases_and_surface_controls(self) -> None:
        bot_srv = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot_srv.close)
        agent_srv = _ConfigurableNarrowServer()
        self.addCleanup(agent_srv.close)

        client = FixedAgentClient(agent_srv.url, BACKEND_TOKEN, poll_interval=0.02)
        self.assertTrue(client.healthz())
        caps = client.capabilities()
        self.assertEqual((caps.session, caps.provider), ("ospf", "claude"))

        # Cancel 409 returns "finished" cleanly (not an exception).
        agent_srv.mode = "cancel_409"
        sub = client.submit("check", CancelSignal())
        self.assertEqual(sub.kind, "accepted")
        self.assertEqual(client.cancel(sub.run_id), "finished")
        items = list(client.stream_events(sub.run_id, threading.Event()))
        self.assertEqual(items[-1].terminal.status, "completed")
        self.assertEqual(items[-1].terminal.response, "Already finished!")

        # Boot real FixedTelegramSurface.
        agent_srv.mode = "ok"
        stop = threading.Event()
        api = TelegramApi(FAKE_BOT_TOKEN, stop, api_base=bot_srv.url)
        surface = FixedTelegramSurface(api, client, caps, 42, stop, edit_interval=0.05, typing_interval=0.0)
        poll_thread = threading.Thread(target=surface.run_polling, kwargs={"poll_timeout": 1}, daemon=True)
        poll_thread.start()
        self.addCleanup(lambda: (surface.stop(timeout_s=2.0), poll_thread.join(timeout=2.0)))
        bot_srv.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)

        uid = 0

        def send(text: str, *, chat_id: int = 42, chat_type: str = "private", is_bot: bool = False, update_id: int | None = None) -> int:
            nonlocal uid
            if update_id is None:
                uid += 1
                u = uid
            else:
                u = update_id
            sender = {"id": chat_id}
            if is_bot:
                sender["is_bot"] = True
            bot_srv.updates.put({
                "update_id": u,
                "message": {
                    "message_id": 800 + u,
                    "chat": {"id": chat_id, "type": chat_type},
                    "from": sender,
                    "text": text,
                },
            })
            return u

        # Unauthorized chat, group chat, and bot sender ignored silently.
        s0 = bot_srv.count()
        send("intruder", chat_id=99)
        send("group", chat_id=42, chat_type="group")
        send("bot", chat_id=42, is_bot=True)
        time.sleep(0.15)
        self.assertEqual(bot_srv.count(), s0)

        # Unsupported switching commands (/sessions, /cli, /model, /settings) refused without 👀 or backend POST.
        posts_before = agent_srv.post_runs_count
        for cmd in ("/sessions", "/cli codex", "/model", "/settings"):
            idx = bot_srv.count()
            send(cmd)
            bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and UNSUPPORTED_CMD_TEXT in item[1].get("text", ""),
                since=idx,
                timeout=5.0,
            )
        self.assertEqual(agent_srv.post_runs_count, posts_before)

        # Unix path prompt (/var/log/messages) is treated as a normal prompt, NOT an unknown command,
        # and tool.completed outcome="denied" is ignored (tool name only in M1 HTML Activity, answer in M2).
        idx = bot_srv.count()
        path_uid = send("/var/log/messages check")
        bot_srv.wait_for(
            lambda item: item[0] == "setMessageReaction" and item[1]["reaction"] == [{"type": "emoji", "emoji": "👀"}],
            since=idx,
            timeout=5.0,
        )
        bot_srv.wait_for(
            lambda item: item[0] in ("sendMessage", "editMessageText")
            and "Echo: /var/log/messages check" in item[1].get("text", "")
            and not item[1].get("reply_markup", {}).get("inline_keyboard"),
            since=idx,
            timeout=5.0,
        )
        self.assertTrue(surface.wait_idle(timeout=5.0))
        m1_edits = [c[1]["text"] for c in bot_srv.calls[idx:] if c[0] == "editMessageText" and c[1].get("parse_mode") == "HTML"]
        self.assertTrue(any("Read" in t and "denied" not in t for t in m1_edits), m1_edits)

        # Replayed update_id never resubmits.
        count_after_path = agent_srv.post_runs_count
        send("/var/log/messages check", update_id=path_uid)
        time.sleep(0.15)
        self.assertEqual(agent_srv.post_runs_count, count_after_path)

        # 409 busy on POST /api/v1/runs -> busy notice, no 👀.
        agent_srv.mode = "busy_409"
        idx = bot_srv.count()
        send("prompt while backend busy")
        bot_srv.wait_for(
            lambda item: item[0] in ("sendMessage", "editMessageText") and BUSY_TEXT in item[1].get("text", ""),
            since=idx,
            timeout=5.0,
        )
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual([c for c in bot_srv.calls[idx:] if c[0] == "setMessageReaction"], [])

        # 503 runner failed to start -> rejected submit (safe message, no 👀, never auto-retried, user can retry).
        agent_srv.mode = "start_503"
        before_503 = agent_srv.post_runs_count
        idx = bot_srv.count()
        send("start timeout prompt")
        bot_srv.wait_for(
            lambda item: item[0] in ("sendMessage", "editMessageText") and START_FAILED_TEXT in item[1].get("text", ""),
            since=idx,
            timeout=5.0,
        )
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(agent_srv.post_runs_count, before_503 + 1)
        self.assertEqual([c for c in bot_srv.calls[idx:] if c[0] == "setMessageReaction"], [])

        # Lost POST -> uncertain, NEVER resubmits (exactly 1 POST).
        agent_srv.mode = "drop_post"
        before_drop = agent_srv.post_runs_count
        idx = bot_srv.count()
        send("lost post prompt")
        bot_srv.wait_for(
            lambda item: item[0] in ("sendMessage", "editMessageText") and UNCERTAIN_TEXT in item[1].get("text", ""),
            since=idx,
            timeout=5.0,
        )
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(agent_srv.post_runs_count, before_drop + 1)

        # 404 on SSE/GET -> uncertain, never resubmits.
        agent_srv.mode = "not_found_404"
        before_404 = agent_srv.post_runs_count
        idx = bot_srv.count()
        send("vanished run")
        bot_srv.wait_for(
            lambda item: item[0] in ("sendMessage", "editMessageText") and UNCERTAIN_TEXT in item[1].get("text", ""),
            since=idx,
            timeout=5.0,
        )
        self.assertTrue(surface.wait_idle(timeout=5.0))
        self.assertEqual(agent_srv.post_runs_count, before_404 + 1)

        # Realistic 410 replay_expired -> GET polls while running then recovers completed response.
        agent_srv.mode = "gap_410_poll_complete"
        idx = bot_srv.count()
        send("410 poll then complete")
        bot_srv.wait_for(
            lambda item: item[0] in ("sendMessage", "editMessageText")
            and "Recovered via GET after 410." in item[1].get("text", ""),
            since=idx,
            timeout=5.0,
        )
        self.assertTrue(surface.wait_idle(timeout=5.0))

        # Realistic 410 replay_expired -> GET recovery with storage_failed and NO response field:
        # shows safe failure + persistence warning without inventing text.
        agent_srv.mode = "gap_410_realistic"
        idx = bot_srv.count()
        send("realistic storage failed run")
        _, realistic_msg = bot_srv.wait_for(
            lambda item: item[0] in ("sendMessage", "editMessageText")
            and "Run failed · storage_failed: commit failed" in item[1].get("text", "")
            and "Could not save this exchange." in item[1].get("text", ""),
            since=idx,
            timeout=5.0,
        )
        self.assertNotIn("Completed without text", realistic_msg.get("text", ""))
        self.assertTrue(surface.wait_idle(timeout=5.0))

        # SYNTHETIC defensive case: if a storage_failed terminal ever carries a response, keep it with warning.
        agent_srv.mode = "gap_410_synthetic"
        idx = bot_srv.count()
        send("synthetic storage failed run")
        bot_srv.wait_for(
            lambda item: item[0] in ("sendMessage", "editMessageText")
            and "Could not save this exchange." in item[1].get("text", "")
            and "Kept answer text." in item[1].get("text", ""),
            since=idx,
            timeout=5.0,
        )
        self.assertTrue(surface.wait_idle(timeout=5.0))

    def test_restart_persistent_dedup_activity_toggle_commands_and_pre_dispatch_stop(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            bot_srv = LoopbackBotApiServer(FAKE_BOT_TOKEN)
            self.addCleanup(bot_srv.close)
            agent_srv = _ConfigurableNarrowServer()
            self.addCleanup(agent_srv.close)

            client = FixedAgentClient(agent_srv.url, BACKEND_TOKEN, poll_interval=0.02)
            caps = client.capabilities()
            spath = state_file_path(
                Path(tmp) / "h-ui" / "fixed",
                bot_id="777888",
                provider=caps.provider,
                session=caps.session,
                chat_id=42,
            )

            def start_surface():
                st = threading.Event()
                api = TelegramApi(FAKE_BOT_TOKEN, st, api_base=bot_srv.url)
                surf = FixedTelegramSurface(
                    api,
                    client,
                    caps,
                    42,
                    st,
                    edit_interval=0.05,
                    typing_interval=0.0,
                    state_path=spath,
                )
                th = threading.Thread(target=surf.run_polling, kwargs={"poll_timeout": 1}, daemon=True)
                th.start()
                return surf, th

            def put_msg(update_id: int, text: str | None = None, *, extra: dict | None = None) -> None:
                msg: dict = {
                    "message_id": 900 + update_id,
                    "chat": {"id": 42, "type": "private"},
                    "from": {"id": 42},
                }
                if text is not None:
                    msg["text"] = text
                if extra:
                    msg.update(extra)
                bot_srv.updates.put({"update_id": update_id, "message": msg})

            # --- Instance 1 ---
            surf1, th1 = start_surface()
            try:
                _, cmd_call = bot_srv.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
                self.assertEqual([c["command"] for c in cmd_call["commands"]], [c["command"] for c in FIXED_COMMANDS])
                self.assertEqual(
                    [c["command"] for c in cmd_call["commands"]],
                    ["start", "status", "activity", "cancel", "help"],
                )

                posts_before = agent_srv.post_runs_count

                # /start, /help, /status work without 👀 or backend POST.
                idx = bot_srv.count()
                put_msg(1, "/start")
                bot_srv.wait_for(
                    lambda item: item[0] == "sendMessage"
                    and "Fixed session · claude (ospf)" in item[1].get("text", "")
                    and "/activity [on|off]" in item[1].get("text", ""),
                    since=idx,
                    timeout=5.0,
                )
                idx = bot_srv.count()
                put_msg(2, "/help")
                bot_srv.wait_for(
                    lambda item: item[0] == "sendMessage" and "/status" in item[1].get("text", ""),
                    since=idx,
                    timeout=5.0,
                )
                idx = bot_srv.count()
                put_msg(3, "/status")
                bot_srv.wait_for(
                    lambda item: item[0] == "sendMessage"
                    and "Provider: claude" in item[1].get("text", "")
                    and "Session: ospf" in item[1].get("text", "")
                    and "Run: Idle" in item[1].get("text", "")
                    and "Activity: On" in item[1].get("text", ""),
                    since=idx,
                    timeout=5.0,
                )
                # Non-text message refused cleanly without 👀 or backend POST.
                idx = bot_srv.count()
                put_msg(4, None, extra={"photo": [{"file_id": "p1"}]})
                bot_srv.wait_for(
                    lambda item: item[0] == "sendMessage" and "Send a text message." in item[1].get("text", ""),
                    since=idx,
                    timeout=5.0,
                )
                self.assertEqual(agent_srv.post_runs_count, posts_before)
                self.assertEqual([c for c in bot_srv.calls if c[0] == "setMessageReaction"], [])

                # Normal prompt persists update_id=50 atomically with mode 0600 before submit.
                idx = bot_srv.count()
                put_msg(50, "first persistent turn")
                bot_srv.wait_for(
                    lambda item: item[0] in ("sendMessage", "editMessageText")
                    and "Echo: first persistent turn" in item[1].get("text", "")
                    and not item[1].get("reply_markup", {}).get("inline_keyboard"),
                    since=idx,
                    timeout=5.0,
                )
                self.assertTrue(surf1.wait_idle(timeout=5.0))
                self.assertTrue(spath.is_file())
                self.assertEqual(stat.S_IMODE(spath.stat().st_mode), 0o600)

                # /activity off persists; invalid arg shows usage.
                idx = bot_srv.count()
                put_msg(51, "/activity off")
                bot_srv.wait_for(
                    lambda item: item[0] == "sendMessage" and item[1].get("text") == "Activity: Off.",
                    since=idx,
                    timeout=5.0,
                )
                idx = bot_srv.count()
                put_msg(52, "/activity maybe")
                bot_srv.wait_for(
                    lambda item: item[0] == "sendMessage" and "Usage: /activity [on|off]" in item[1].get("text", ""),
                    since=idx,
                    timeout=5.0,
                )
                self.assertFalse(surf1.activity_enabled)
            finally:
                surf1.stop(timeout_s=2.0)
                th1.join(timeout=2.0)

            # --- Instance 2 (simulated restart with same state_path) ---
            posts_at_restart = agent_srv.post_runs_count
            s_restart = bot_srv.count()
            surf2, th2 = start_surface()
            try:
                bot_srv.wait_for(lambda item: item[0] == "setMyCommands", since=s_restart, timeout=5.0)
                self.assertFalse(surf2.activity_enabled)

                # Replayed prompt update_id=50 and replayed /activity update_id=51 are ignored after restart.
                s_replay = bot_srv.count()
                put_msg(50, "first persistent turn")
                put_msg(51, "/activity")
                time.sleep(0.2)
                self.assertEqual(agent_srv.post_runs_count, posts_at_restart)
                self.assertEqual(bot_srv.count(), s_replay)
                self.assertFalse(surf2.activity_enabled)

                # New prompt with Activity Off keeps single plain bubble (no HTML Activity) + still adds 👀.
                idx = bot_srv.count()
                put_msg(60, "tool run while activity off")
                bot_srv.wait_for(
                    lambda item: item[0] == "setMessageReaction"
                    and item[1]["reaction"] == [{"type": "emoji", "emoji": "👀"}],
                    since=idx,
                    timeout=5.0,
                )
                bot_srv.wait_for(
                    lambda item: item[0] in ("sendMessage", "editMessageText")
                    and "Echo: tool run while activity off" in item[1].get("text", "")
                    and not item[1].get("reply_markup", {}).get("inline_keyboard"),
                    since=idx,
                    timeout=5.0,
                )
                self.assertTrue(surf2.wait_idle(timeout=5.0))
                html_edits = [c for c in bot_srv.calls[idx:] if c[1].get("parse_mode") == "HTML"]
                self.assertEqual(html_edits, [])

                # /activity with no arg toggles back to On.
                idx = bot_srv.count()
                put_msg(61, "/activity")
                bot_srv.wait_for(
                    lambda item: item[0] == "sendMessage" and item[1].get("text") == "Activity: On.",
                    since=idx,
                    timeout=5.0,
                )
                self.assertTrue(surf2.activity_enabled)

                # Pre-dispatch Stop (cancel_signal stopped before submit) produces cancelled without POST.
                cancel_sig = CancelSignal()
                cancel_sig.stop()
                posts_pre = agent_srv.post_runs_count
                self.assertEqual(client.submit("never sent", cancel_sig).kind, "cancelled")
                self.assertEqual(agent_srv.post_runs_count, posts_pre)
            finally:
                surf2.stop(timeout_s=2.0)
                th2.join(timeout=2.0)

    def test_state_store_symlink_refusal_and_corrupt_recovery(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            target = root / "real.json"
            target.write_text('{"activity":false,"recent_updates":[1,2]}', encoding="utf-8")
            link = root / "link.json"
            link.symlink_to(target)

            store = FixedStateStore(link)
            recent, act = store.load()
            self.assertEqual(list(recent), [])
            self.assertTrue(act)
            self.assertFalse(store.save([9], False))

            corrupt = root / "corrupt.json"
            corrupt.write_text("{broken json", encoding="utf-8")
            recent2, act2 = FixedStateStore(corrupt).load()
            self.assertEqual(list(recent2), [])
            self.assertTrue(act2)


class FixedSubprocessAndDemoTests(unittest.TestCase):
    def _run_module(self, extra_env: dict[str, str], *, timeout: float = 5.0) -> subprocess.CompletedProcess[str]:
        env = {
            "PATH": os.environ.get("PATH", ""),
            "PYTHONPATH": str(REPO_ROOT),
            **extra_env,
        }
        return subprocess.run(
            [sys.executable, "-s", "-m", "h_ui.surfaces.telegram_fixed"],
            env=env,
            capture_output=True,
            text=True,
            timeout=timeout,
            check=False,
        )

    def test_isolated_import_check_has_zero_side_effects_and_no_core_dependency(self) -> None:
        # Matches h-agent-cli's `check` mode under `python3 -I` with a completely clean environment.
        code = (
            "import importlib.util, sys, threading\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "spec = importlib.util.find_spec('h_ui.surfaces.telegram_fixed')\n"
            "assert spec is not None\n"
            "import h_ui.surfaces.telegram_fixed as mod\n"
            "assert 'h_ui.core' not in sys.modules\n"
            "assert threading.active_count() == 1\n"
            "assert not hasattr(mod, 'LoopbackBotApiServer')\n"
            "assert not hasattr(mod, 'run_demo')\n"
        )
        res = subprocess.run(
            [sys.executable, "-I", "-c", code],
            env={},
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_prompt_exit_codes_launcher_runpy_and_sigterm(self) -> None:
        # 1. Invalid config -> prompt exit 2.
        res1 = self._run_module(
            {
                "BACKEND_URL": "https://127.0.0.1:8080",
                "BACKEND_TOKEN": BACKEND_TOKEN,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
            }
        )
        self.assertEqual(res1.returncode, 2)

        # 2. Backend 401 -> prompt exit 2.
        bad_backend = _ConfigurableNarrowServer(caps_status=401)
        self.addCleanup(bad_backend.close)
        res2 = self._run_module(
            {
                "BACKEND_URL": bad_backend.url,
                "BACKEND_TOKEN": BACKEND_TOKEN,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
            }
        )
        self.assertEqual(res2.returncode, 2)

        # 3. TelegramError on startup (HTTP 401 from loopback Bot API) -> prompt exit 1 (never hangs!).
        ok_backend = _ConfigurableNarrowServer(caps_status=200)
        self.addCleanup(ok_backend.close)
        bad_bot = LoopbackBotApiServer(FAKE_BOT_TOKEN, fail_method={"setMyCommands": (401, "Unauthorized")})
        self.addCleanup(bad_bot.close)
        t0 = time.monotonic()
        res3 = self._run_module(
            {
                "BACKEND_URL": ok_backend.url,
                "BACKEND_TOKEN": BACKEND_TOKEN,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
                "TELEGRAM_API_BASE": bad_bot.url,
            }
        )
        self.assertEqual(res3.returncode, 1)
        self.assertLess(time.monotonic() - t0, 4.0)

        # 4. Launcher-style boot (`python3 -I -c <boot> <root> run` via runpy.run_module)
        #    ignores extra sys.argv args completely and exits 0 promptly on SIGTERM.
        ok_bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(ok_bot.close)
        boot = (
            "import runpy, sys\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "runpy.run_module('h_ui.surfaces.telegram_fixed', run_name='__main__')\n"
        )
        with tempfile.TemporaryDirectory() as tmp_state:
            env4 = {
                "PATH": os.environ.get("PATH", ""),
                "XDG_STATE_HOME": tmp_state,
                "BACKEND_URL": ok_backend.url,
                "BACKEND_TOKEN": BACKEND_TOKEN,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
                "TELEGRAM_API_BASE": ok_bot.url,
            }
            with subprocess.Popen(
                [sys.executable, "-I", "-c", boot, "/tmp/fake-launcher-root", "run"],
                env=env4,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as proc4:
                try:
                    ok_bot.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
                    t1 = time.monotonic()
                    proc4.send_signal(signal.SIGTERM)
                    _out, _err = proc4.communicate(timeout=5.0)
                    self.assertEqual(proc4.returncode, 0)
                    self.assertLess(time.monotonic() - t1, 3.0)
                finally:
                    if proc4.poll() is None:
                        proc4.kill()
                        proc4.communicate(timeout=2.0)

    def test_entrypoint_without_telegram_api_base_defaults_to_https_telegram(self) -> None:
        from unittest import mock
        from h_ui.surfaces.telegram_fixed import __main__ as fixed_main

        ok_backend = _ConfigurableNarrowServer()
        self.addCleanup(ok_backend.close)
        captured: list[TelegramApi] = []

        def fake_run_polling(surface_self, *, poll_timeout: int = 25) -> None:
            captured.append(surface_self._api)

        def fail_network(*_args, **_kwargs):
            raise AssertionError("Telegram network call must not occur in default api_base test")

        with tempfile.TemporaryDirectory() as tmp_state:
            env = {
                "BACKEND_URL": ok_backend.url,
                "BACKEND_TOKEN": BACKEND_TOKEN,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
                "XDG_STATE_HOME": tmp_state,
            }
            with (
                mock.patch.dict(os.environ, env, clear=True),
                mock.patch.object(FixedTelegramSurface, "run_polling", fake_run_polling),
                mock.patch.object(TelegramApi, "_open_conn", fail_network),
            ):
                rc = fixed_main.main()
        self.assertEqual(rc, 0)
        self.assertEqual(len(captured), 1)
        self.assertEqual(captured[0].api_base, "https://api.telegram.org")
        self.assertEqual((captured[0]._scheme, captured[0]._host, captured[0]._port), ("https", "api.telegram.org", 443))

    def test_offline_demo_script_runs_and_prints_real_transcript(self) -> None:
        transcript = run_demo()
        for expected in (
            "ignored silently: 0 Bot API calls",
            "[BOT react 👀]",
            "Hello from fixed session ospf.",
            "<b>Activity</b>",
            "Read",
            "Bash",
            "Checked both files; config is clean.",
            "Still working.",
            "⏹ Stopped.",
            "Run failed · storage_failed: Could not commit turn to disk.",
            "Could not save this exchange.",
            "[SYNTHETIC] storage_failed carrying response",
            "Answer survived even though commit failed.",
        ):
            self.assertIn(expected, transcript)

        res = subprocess.run(
            [sys.executable, "-s", str(REPO_ROOT / "tools" / "demo_telegram_fixed.py")],
            capture_output=True,
            text=True,
            timeout=15.0,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)
        self.assertIn("<b>Activity</b>", res.stdout)
        self.assertIn("Hello from fixed session ospf.", res.stdout)

    @unittest.skipUnless(
        os.getenv("H_UI_TEST_SINGLE_SERVE_URL") and os.getenv("H_UI_TEST_SINGLE_SERVE_TOKEN"),
        "requires running loopback h-agent-core/single-serve",
    )
    def test_optional_live_single_serve_roundtrip(self) -> None:
        transcript = run_demo(
            backend_url=os.environ["H_UI_TEST_SINGLE_SERVE_URL"],
            backend_token=os.environ["H_UI_TEST_SINGLE_SERVE_TOKEN"],
        )
        self.assertIn("[BOT react 👀]", transcript)
        self.assertIn("ignored silently: 0 Bot API calls", transcript)


if __name__ == "__main__":
    unittest.main()
