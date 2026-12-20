"""End-to-end Telegram office-write confirmation, wizard, double-tap and grant tests.

Uses the real TelegramSurface, real TelegramApi (against a loopback Bot API
server), real Controller, and real MeshV2 (against a loopback mesh REST server)
so every confirmation menu, stable dedup_key, wizard edge case, and grant check
is exercised without touching the shared live PoC office or sending broadcasts.
"""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
from pathlib import Path
import queue
import tempfile
import threading
import unittest

from h_ui.adapters.mesh_v2 import MeshV2
from h_ui.config import BackendConfig
from h_ui.core import Controller
from h_ui.surfaces.telegram.api import TelegramApi
from h_ui.surfaces.telegram.surface import TelegramSurface
from tests.test_telegram_surface_live import FAKE_BOT_TOKEN, _LoopbackBotApiServer


class _LoopbackMeshOffice:
    """Minimal real loopback HTTP h-mesh server recording write POSTs."""

    def __init__(self, *, grants: list[str]) -> None:
        self.grants = list(grants)
        self.posts: list[tuple[str, dict]] = []
        self._lock = threading.Lock()
        self._seq = 0
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format, *_args):
                return

            def _reply(self, code: int, body: dict) -> None:
                data = json.dumps(body).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(data)))
                self.end_headers()
                self.wfile.write(data)

            def do_GET(self):
                if self.path == "/capabilities":
                    self._reply(
                        200,
                        {
                            "backend": "mesh",
                            "api_version": "2.0",
                            "session_scope": "target",
                            "instance_id": "loopback/test",
                            "caller": {"role": "operator", "participant": None, "kinds": ["*"]},
                            "grants": {
                                "office_grants": outer.grants,
                                "target_grants_by_port_type": {
                                    "headless": ["submit", "cancel", "contexts", "activity_stream"],
                                    "openshell": ["submit", "cancel", "contexts", "activity_stream"],
                                    "tmux": ["submit", "activity_stream"],
                                },
                            },
                            "limits": {"prompt_bytes": 65536, "envelope_bytes": 65536},
                        },
                    )
                    return
                if self.path == "/agents":
                    self._reply(
                        200,
                        {
                            "agents": ["wt-tmux"],
                            "agent_details": [
                                {
                                    "agent": "wt-tmux",
                                    "port_type": "tmux",
                                    "presence": {"state": "idle"},
                                    "delivery_unverified": False,
                                    "capabilities": {
                                        "selected_path": "envelope",
                                        "paths": [
                                            {
                                                "path_id": "envelope",
                                                "supports_streaming": False,
                                                "text_granularity": "none",
                                                "supports_activity": False,
                                                "supports_cancel": False,
                                                "supports_reattach": False,
                                                "supports_feed_resume": True,
                                                "status_lookup": "delivery",
                                            }
                                        ],
                                        "supports_history": False,
                                        "supports_named_sessions": False,
                                        "supports_new_session": False,
                                        "supports_attachments": False,
                                        "tuning": {"model": {"mode": "none"}, "efforts": []},
                                    },
                                }
                            ],
                        },
                    )
                    return
                self._reply(404, {"error": "not_found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b"{}"
                body = json.loads(raw.decode("utf-8"))
                with outer._lock:
                    outer._seq += 1
                    sid = f"{outer._seq:032x}"
                    outer.posts.append((self.path, body))
                reply = {"stream_id": sid, "status": "queued"}
                if self.path.endswith("/board"):
                    agent = self.path.split("/")[2]
                    reply.update({"id": body["id"], "agent": agent, "title": body["title"]})
                self._reply(202, reply)

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2.0)


class TelegramOfficeWriteSurfaceTests(unittest.TestCase):
    def _boot(self, grants: list[str]):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        bot_srv = _LoopbackBotApiServer()
        self.addCleanup(bot_srv.close)
        mesh_srv = _LoopbackMeshOffice(grants=grants)
        self.addCleanup(mesh_srv.close)

        stop = threading.Event()
        events: queue.Queue = queue.Queue()
        api = TelegramApi(FAKE_BOT_TOKEN, stop, api_base=bot_srv.url)
        mesh = MeshV2(BackendConfig("mesh", mesh_srv.url, "loopback-test-token"))
        ctrl = Controller(
            mesh,
            state_dir=Path(tmp.name),
            surface_id=f"telegram:{api.bot_id}",
            allowed_owners={"11"},
            emit=events.put,
        )
        surface = TelegramSurface(api, ctrl, frozenset({11}), events, stop, edit_interval=0.1, typing_interval=0.0)
        poll_thread = threading.Thread(target=surface.run_polling, kwargs={"poll_timeout": 1}, daemon=True)
        poll_thread.start()

        def _cleanup():
            surface.stop(timeout_s=5.0)
            poll_thread.join(timeout=5.0)

        self.addCleanup(_cleanup)
        bot_srv.wait_for(lambda item: item[0] == "setMyCommands", timeout=10.0)
        return bot_srv, mesh_srv

    def _send(self, bot_srv, uid: int, text: str, *, kind: str = "message") -> None:
        bot_srv.updates.put(
            {
                "update_id": uid,
                kind: {
                    "message_id": 500 + uid,
                    "chat": {"id": 11, "type": "private"},
                    "from": {"id": 11},
                    "text": text,
                },
            }
        )

    def _tap(self, bot_srv, uid: int, message: dict, title: str) -> None:
        rows = message["reply_markup"]["inline_keyboard"]
        btn = next(b for row in rows for b in row if title in b["text"])
        self.assertLessEqual(len(btn["callback_data"].encode("utf-8")), 64)
        bot_srv.updates.put(
            {
                "update_id": uid,
                "callback_query": {
                    "id": f"cb-{uid}",
                    "from": {"id": 11},
                    "data": btn["callback_data"],
                    "message": {"chat": {"id": 11, "type": "private"}, "message_id": message["message_id"]},
                },
            }
        )

    def test_addticket_lifecycle_undo_broadcast_edits_and_cancel(self) -> None:
        bot_srv, mesh_srv = self._boot(
            grants=["overview", "agents_read", "board_read", "board_write", "agents_admin", "broadcast"]
        )
        uid = 0

        def next_id() -> int:
            nonlocal uid
            uid += 1
            return uid

        # 1. Add ticket wizard: target -> title -> edited_message declined -> "-" description -> low -> confirm -> double tap.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/addticket")
        _, tgt_picker = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose an agent to receive the ticket" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), tgt_picker, "wt-tmux")
        bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Ticket title for wt-tmux?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )

        # edited_message while wizard is open must notify and NOT advance the wizard.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "Edited title", kind="edited_message")
        bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Edits don't answer the open prompt" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )

        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "Check queue")
        bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Send - to reuse the title" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )

        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "-")
        _, prio_picker = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Ticket priority for wt-tmux?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), prio_picker, "Low")
        _, confirm_ticket = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Confirm: queue ticket for wt-tmux?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertIn("Check queue (same as title)", confirm_ticket["text"])
        self.assertIn("Priority: low", confirm_ticket["text"])
        self.assertEqual(mesh_srv.posts, [])

        # Confirm + immediate double-tap -> exactly ONE POST, second tap expired.
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), confirm_ticket, "Queue ticket")
        self._tap(bot_srv, next_id(), confirm_ticket, "Queue ticket")
        bot_srv.wait_for(
            lambda item: item[0] == "editMessageText"
            and "Ticket queued for wt-tmux: Check queue [low]." in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        bot_srv.wait_for(
            lambda item: item[0] == "answerCallbackQuery" and "Expired" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertEqual(len(mesh_srv.posts), 1)
        path, body = mesh_srv.posts[0]
        self.assertEqual(path, "/agents/wt-tmux/board")
        self.assertEqual(body["title"], "Check queue")
        self.assertEqual(body["description"], "Check queue")
        self.assertEqual(body["priority"], "low")

        # 2. Lifecycle Pause -> Confirm -> queued -> Undo opens a FRESH confirm -> Confirm Resume -> queued.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/lifecycle")
        _, lc_tgt = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose an agent to pause or resume" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), lc_tgt, "wt-tmux")
        _, lc_act = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose a lifecycle action for wt-tmux" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        act_texts = [b["text"] for row in lc_act["reply_markup"]["inline_keyboard"] for b in row]
        self.assertTrue(any("Pause" in t for t in act_texts), act_texts)
        self.assertTrue(any("Resume" in t for t in act_texts), act_texts)
        self.assertFalse(any("Hire" in t for t in act_texts), act_texts)

        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), lc_act, "Pause")
        _, lc_confirm = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Confirm: queue pause for wt-tmux?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertEqual(len(mesh_srv.posts), 1)

        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), lc_confirm, "Confirm pause")
        bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and "Pause queued for wt-tmux." in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        _, undo_msg = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Pause queued for wt-tmux." in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertEqual(len(mesh_srv.posts), 2)
        self.assertEqual(mesh_srv.posts[1][0], "/agents/host/envelopes")
        self.assertEqual(mesh_srv.posts[1][1]["kind"], "PauseAgent")

        # Tapping Undo MUST open a fresh confirmation and NOT dispatch ResumeAgent yet.
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), undo_msg, "Undo (resume)")
        _, undo_confirm = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Confirm: queue resume for wt-tmux?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertEqual(len(mesh_srv.posts), 2)

        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), undo_confirm, "Confirm resume")
        bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and "Resume queued for wt-tmux." in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertEqual(len(mesh_srv.posts), 3)
        self.assertEqual(mesh_srv.posts[2][1]["kind"], "ResumeAgent")

        # 3. Broadcast wizard: /cancel aborts cleanly; confirm displays full message + whole-office/host-copy warning.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/broadcast")
        bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Message to broadcast to the whole office?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/cancel")
        bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Cancelled." in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )

        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/broadcast Heads up team")
        _, bc_confirm = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Confirm office-wide broadcast?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertIn("whole office", bc_confirm["text"])
        self.assertIn("host copy", bc_confirm["text"])
        self.assertIn("Heads up team", bc_confirm["text"])

        # Cancel aborts with zero POSTs.
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), bc_confirm, "Cancel")
        bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and "Cancelled." in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertEqual(len(mesh_srv.posts), 3)

        # Confirmed broadcast queues exactly one POST /agents/all/envelopes.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/broadcast Heads up team")
        _, bc_confirm2 = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Confirm office-wide broadcast?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), bc_confirm2, "Queue broadcast")
        bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and "Broadcast queued for All" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertEqual(len(mesh_srv.posts), 4)
        self.assertEqual(mesh_srv.posts[3][0], "/agents/all/envelopes")
        self.assertEqual(mesh_srv.posts[3][1]["payload"]["text"], "Heads up team")

    def test_missing_office_write_grants_refuse_commands_with_zero_posts(self) -> None:
        bot_srv, mesh_srv = self._boot(grants=["overview", "agents_read"])
        uid = 0
        for cmd, expected in (
            ("/addticket", "Adding tickets is unavailable."),
            ("/lifecycle", "Agent lifecycle controls are unavailable."),
            ("/broadcast hi", "Office broadcast is unavailable."),
        ):
            uid += 1
            idx = bot_srv.count()
            self._send(bot_srv, uid, cmd)
            bot_srv.wait_for(
                lambda item, exp=expected: item[0] == "sendMessage" and exp in item[1].get("text", ""),
                since=idx,
                timeout=10.0,
            )
        self.assertEqual(mesh_srv.posts, [])


if __name__ == "__main__":
    unittest.main()
