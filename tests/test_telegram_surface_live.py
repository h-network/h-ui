"""End-to-end TelegramSurface checks against a real h-agent serve and real loopback Bot API."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import secrets
import tempfile
import threading
import time
import unittest

from h_ui.adapters.agent_v1 import AgentV1
from h_ui.config import BackendConfig
from h_ui.core import Controller, GetAlerts
from h_ui.core.backend import Accepted, CancelSignal
from h_ui.core.state import Index
from h_ui.surfaces.telegram.api import TelegramApi
from h_ui.surfaces.telegram.surface import TelegramSurface

FAKE_BOT_TOKEN = "987654:LOCAL_LOOPBACK_BOT_TOKEN"


class _LoopbackBotApiServer:
    """Real loopback HTTP server implementing Telegram Bot API endpoints."""

    def __init__(self) -> None:
        self.updates: queue.Queue[dict] = queue.Queue()
        self.calls: list[tuple[str, dict]] = []
        self._cond = threading.Condition()
        self._msg_seq = 100

        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format, *_args):
                return

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b"{}"
                body = json.loads(raw.decode("utf-8"))
                prefix = f"/bot{FAKE_BOT_TOKEN}/"
                assert self.path.startswith(prefix), f"unexpected path {self.path}"
                method = self.path[len(prefix) :]
                if method == "getUpdates":
                    try:
                        batch = [outer.updates.get(timeout=0.05)]
                    except queue.Empty:
                        batch = []
                    payload = {"ok": True, "result": batch}
                elif method == "sendMessage":
                    with outer._cond:
                        outer._msg_seq += 1
                        mid = outer._msg_seq
                        rec = dict(body, message_id=mid)
                        outer.calls.append((method, rec))
                        outer._cond.notify_all()
                    payload = {"ok": True, "result": rec}
                else:
                    with outer._cond:
                        outer.calls.append((method, dict(body)))
                        outer._cond.notify_all()
                    payload = {"ok": True, "result": True}

                encoded = json.dumps(payload).encode("utf-8")
                self.send_response(200)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(encoded)))
                self.end_headers()
                try:
                    self.wfile.write(encoded)
                except OSError:
                    pass

        class QuietServer(ThreadingHTTPServer):
            def handle_error(self, request, client_address):
                return

        self._server = QuietServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._server.server_address[1]}"
        self._thread = threading.Thread(target=self._server.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._server.shutdown()
        self._server.server_close()
        self._thread.join(timeout=2)

    def count(self) -> int:
        with self._cond:
            return len(self.calls)

    def wait_for(self, predicate, *, since: int = 0, timeout: float = 90.0) -> tuple[str, dict]:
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


@unittest.skipUnless(os.getenv("H_UI_TEST_AGENT_BEARER_FILE"), "requires private h-agent service")
class TelegramSurfaceAgentLiveTests(unittest.TestCase):
    """End-to-end checks: real h-agent serve + AgentV1 + Controller + TelegramSurface + loopback Bot API."""

    def setUp(self) -> None:
        self._state_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._state_dir.cleanup)
        self.bot_srv = _LoopbackBotApiServer()
        self.addCleanup(self.bot_srv.close)

        bearer = Path(os.environ["H_UI_TEST_AGENT_BEARER_FILE"]).read_text(encoding="utf-8").strip()
        self.adapter = AgentV1(BackendConfig("agent", os.environ["H_UI_TEST_AGENT_URL"], bearer), scope="tg-live")
        self.stop_event = threading.Event()
        self.events: queue.Queue = queue.Queue()
        self.api = TelegramApi(FAKE_BOT_TOKEN, self.stop_event, api_base=self.bot_srv.url)
        self.controller = Controller(
            self.adapter,
            state_dir=Path(self._state_dir.name),
            surface_id=f"telegram:{self.api.bot_id}",
            allowed_owners={"11", "22"},
            emit=self.events.put,
        )
        self.surface = TelegramSurface(
            self.api,
            self.controller,
            frozenset({11, 22, -100999}),
            self.events,
            self.stop_event,
            edit_interval=0.2,
            typing_interval=0.0,
        )
        self.poll_thread = threading.Thread(
            target=self.surface.run_polling,
            kwargs={"poll_timeout": 1},
            daemon=True,
        )
        self.poll_thread.start()
        self.addCleanup(self._shutdown_surface)
        self._uid = 0
        self._mid = 500
        # Wait for startup setMyCommands so polling is active.
        self.bot_srv.wait_for(lambda item: item[0] == "setMyCommands", timeout=10.0)

    def _shutdown_surface(self) -> None:
        self.surface.stop(timeout_s=5.0)
        self.poll_thread.join(timeout=5.0)

    def _send(self, text: str, *, chat_id: int = 11, sender_id: int | None = None,
              chat_type: str = "private", is_bot: bool = False, update_id: int | None = None) -> tuple[int, int]:
        if update_id is None:
            self._uid += 1
            uid = self._uid
        else:
            uid = update_id
        self._mid += 1
        mid = self._mid
        sender = {"id": chat_id if sender_id is None else sender_id}
        if is_bot:
            sender["is_bot"] = True
        self.bot_srv.updates.put({
            "update_id": uid,
            "message": {
                "message_id": mid,
                "chat": {"id": chat_id, "type": chat_type},
                "from": sender,
                "text": text,
            },
        })
        return uid, mid

    def _tap(self, message: dict, title: str, *, chat_id: int = 11) -> int:
        rows = message["reply_markup"]["inline_keyboard"]
        btn = next(b for row in rows for b in row if title in b["text"])
        self._uid += 1
        self.bot_srv.updates.put({
            "update_id": self._uid,
            "callback_query": {
                "id": f"cb-{self._uid}",
                "from": {"id": chat_id},
                "data": btn["callback_data"],
                "message": {"chat": {"id": chat_id, "type": "private"}, "message_id": message["message_id"]},
            },
        })
        return self._uid

    def test_e2e_access_turn_receipt_sessions_and_stop(self) -> None:
        # 1. Unauthorized chat, group chat (even listed -100999), bot sender, and edited_message produce zero replies.
        start_idx = self.bot_srv.count()
        self._send("unauth", chat_id=999)
        self._send("group", chat_id=-100999, sender_id=11, chat_type="supergroup")
        self._send("bot", chat_id=11, is_bot=True)
        self._uid += 1
        self.bot_srv.updates.put({
            "update_id": self._uid,
            "edited_message": {"message_id": 1, "chat": {"id": 11, "type": "private"}, "from": {"id": 11}, "text": "edit"},
        })
        # 2. /start attaches persistent keyboard and confirms commands work; ensures earlier invalid updates were ignored.
        self._send("/start")
        _, start_msg = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Connected to h-agent" in item[1].get("text", ""),
            since=start_idx,
            timeout=15.0,
        )
        self.assertTrue(start_msg["reply_markup"]["is_persistent"])
        self.assertEqual([c for c in self.bot_srv.calls[start_idx:] if c[0] == "setMessageReaction"], [])
        self.assertTrue(all(c[1].get("chat_id") == 11 for c in self.bot_srv.calls[start_idx:] if "chat_id" in c[1]))

        # Select claude explicitly if multiple CLIs are installed.
        idx = self.bot_srv.count()
        self._send("/cli claude")
        _, cli_status = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Claude" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        cli_labels = [b["text"] for row in cli_status["reply_markup"]["keyboard"] for b in row]
        self.assertTrue(any(lbl.startswith("🎛 Model · ") for lbl in cli_labels), cli_labels)
        self.assertTrue(any(lbl.startswith("⚡ Effort · ") for lbl in cli_labels), cli_labels)
        self.assertTrue(any(lbl.startswith("🧠 Memory · ") for lbl in cli_labels), cli_labels)
        self.assertIn("📊 Usage", cli_labels)
        self.assertIn("⚙️ Settings", cli_labels)

        # Fixed local-inference model shows info with no inline picker.
        idx = self.bot_srv.count()
        self._send("/model")
        _, model_msg = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Local model fixed" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        self.assertNotIn("inline_keyboard", model_msg.get("reply_markup", {}))

        # /effort picker and /memory picker + /recall + /settings.
        idx = self.bot_srv.count()
        self._send("/effort")
        _, effort_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose reasoning effort" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._tap(effort_picker, "Service default")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Effort · Default" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        idx = self.bot_srv.count()
        self._send("/memory")
        _, mem_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "previous exchanges" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._tap(mem_picker, "1 turn")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Memory · 1 turn" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        idx = self.bot_srv.count()
        self._send("/recall")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Memory · Off" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        idx = self.bot_srv.count()
        self._send("/settings")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Change command permissions" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        # 3. Real streaming turn: thinking bubble with Stop -> 👀 receipt on prompt -> exact marker final answer.
        marker = "HUI-TG-" + secrets.token_hex(4)
        idx = self.bot_srv.count()
        uid, prompt_mid = self._send("Reply with exactly this string: " + marker)
        self.bot_srv.wait_for(
            lambda item: item[0] == "setMessageReaction"
            and item[1]["chat_id"] == 11
            and item[1]["message_id"] == prompt_mid
            and item[1]["reaction"] == [{"type": "emoji", "emoji": "👀"}],
            since=idx,
            timeout=30.0,
        )
        _, final_call = self.bot_srv.wait_for(
            lambda item: item[0] in ("editMessageText", "sendMessage")
            and marker in item[1].get("text", "")
            and not item[1].get("reply_markup", {}).get("inline_keyboard"),
            since=idx,
            timeout=90.0,
        )
        self.assertIn(marker, final_call["text"])

        # /usage reports real numeric counters from the completed turn.
        idx = self.bot_srv.count()
        self._send("/usage")
        _, usage_msg = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Last run" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        self.assertIn("session token counts since startup", usage_msg["text"])

        # Replaying the same update_id must not resubmit or add another 👀.
        replay_idx = self.bot_srv.count()
        self._send("Reply with exactly this string: " + marker, update_id=uid)
        self._send("/status")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Session · Chat 1" in item[1].get("text", ""),
            since=replay_idx,
            timeout=15.0,
        )
        self.assertEqual([c for c in self.bot_srv.calls[replay_idx:] if c[0] == "setMessageReaction"], [])

        # 4. Private h-agent sessions: /help, /rename, /new confirm, /sessions, /delete confirm
        #    (cancel, real HTTP 409 failure preservation, confirmed delete -> No active chat), chat 22 isolation.
        idx = self.bot_srv.count()
        self._send("/help")
        _, help_msg = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "/rename Name" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        self.assertIn("/delete", help_msg["text"])

        # Rename active Chat 1 -> Research; reject invalid empty/overlong rename.
        idx = self.bot_srv.count()
        self._send("/rename Research")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Session · Research" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._send("/rename")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Use /rename Name" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        # /new requires explicit confirmation: Cancel leaves Research active, Start fresh creates Chat 2.
        idx = self.bot_srv.count()
        self._send("/new")
        _, new_cancel_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Start a fresh conversation?" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._tap(new_cancel_picker, "Cancel")
        self.bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and "Cancelled." in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._send("/status")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Session · Research" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        idx = self.bot_srv.count()
        self._send("/new")
        _, new_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Start a fresh conversation?" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._tap(new_picker, "Start fresh")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Session · Chat 2" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        # Duplicate name rejected cleanly without modifying Chat 2.
        idx = self.bot_srv.count()
        self._send("/rename Research")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "already in use" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        # /sessions shows Rename current (hint) and Delete current; Cancel delete leaves Chat 2 intact.
        idx = self.bot_srv.count()
        self._send("/sessions")
        _, sess_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Resume a conversation." in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._tap(sess_picker, "Rename current")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Type /rename followed by a name" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        idx = self.bot_srv.count()
        self._send("/sessions")
        _, sess_picker2 = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Resume a conversation." in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._tap(sess_picker2, "Delete current")
        _, del_confirm = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage"
            and "Delete the saved conversation “Chat 2”?" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._tap(del_confirm, "Cancel")
        self.bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and "Cancelled." in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        # Real server failure (HTTP 409 while a remote job runs on Chat 2's session key)
        # must preserve Chat 2 untouched on failure, then succeed once the job finishes.
        index = Index(
            Path(self._state_dir.name),
            (f"telegram:{self.api.bot_id}", self.adapter.instance_id),
            "11",
        )
        chat2_key = index.active("backend")["key"]
        target = next(t for t in self.adapter.list_targets() if t.cli == "claude")
        busy_job = self.adapter.submit(target, "job", chat2_key, "Count from 1 to 300 in prose.", {}, CancelSignal())
        self.assertIsInstance(busy_job, Accepted)
        try:
            idx = self.bot_srv.count()
            self._send("/delete")
            _, del_fail_picker = self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage"
                and "Delete the saved conversation “Chat 2”?" in item[1].get("text", ""),
                since=idx,
                timeout=15.0,
            )
            idx = self.bot_srv.count()
            self._tap(del_fail_picker, "Delete conversation")
            self.bot_srv.wait_for(
                lambda item: item[0] == "editMessageText" and "Could not delete conversation." in item[1].get("text", ""),
                since=idx,
                timeout=15.0,
            )
            self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and "HTTP 409" in item[1].get("text", ""),
                since=idx,
                timeout=15.0,
            )
            idx = self.bot_srv.count()
            self._send("/status")
            self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and "Session · Chat 2" in item[1].get("text", ""),
                since=idx,
                timeout=15.0,
            )
        finally:
            self.adapter.cancel(busy_job.handle)
            list(self.adapter.events(busy_job.handle))
            self.adapter.close(busy_job.handle)

        # Confirmed delete now succeeds -> No active chat; /delete and /usage guard against No active chat.
        idx = self.bot_srv.count()
        self._send("/delete")
        _, del_ok_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage"
            and "Delete the saved conversation “Chat 2”?" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._tap(del_ok_picker, "Delete conversation")
        self.bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and "Deleted “Chat 2”." in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Session · No active chat" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        for empty_cmd in ("/delete", "/usage"):
            idx = self.bot_srv.count()
            self._send(empty_cmd)
            self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and "No active chat." in item[1].get("text", ""),
                since=idx,
                timeout=15.0,
            )

        # Resume Research from /sessions (Chat 2 is gone), and verify stale /delete menu cannot delete another session.
        idx = self.bot_srv.count()
        self._send("/sessions")
        _, sess_after_del = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Resume a conversation." in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        self.assertNotIn("Chat 2", json.dumps(sess_after_del))
        idx = self.bot_srv.count()
        self._tap(sess_after_del, "Research")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Session · Research" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        # Open /delete on Research, then switch away via /new -> Chat 3 (monotonic numbering);
        # tapping the old Delete conversation button must expire cleanly without touching Chat 3.
        idx = self.bot_srv.count()
        self._send("/delete")
        _, stale_del_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage"
            and "Delete the saved conversation “Research”?" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._send("/new")
        _, chat3_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Start a fresh conversation?" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._tap(chat3_picker, "Start fresh")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Session · Chat 3" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._tap(stale_del_picker, "Delete conversation")
        self.bot_srv.wait_for(
            lambda item: item[0] == "answerCallbackQuery" and "Expired" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._send("/status")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Session · Chat 3" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        # Chat 22 selects claude and must never see Chat 11's sessions.
        idx = self.bot_srv.count()
        self._send("/cli claude", chat_id=22)
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and item[1]["chat_id"] == 22 and "Claude" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._send("/sessions", chat_id=22)
        _, c22_sess = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and item[1]["chat_id"] == 22,
            since=idx,
            timeout=15.0,
        )
        self.assertIn("No saved conversations.", c22_sess["text"])
        self.assertNotIn("Research", json.dumps(c22_sess))

        # 5. Real Stop cancellation + busy rejection (no 👀 on busy prompt).
        idx = self.bot_srv.count()
        self._send("Count from 1 to 300 in prose, one full sentence per number.")
        _, thinking_msg = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage"
            and item[1]["chat_id"] == 11
            and item[1].get("reply_markup", {}).get("inline_keyboard"),
            since=idx,
            timeout=15.0,
        )
        self.bot_srv.wait_for(
            lambda item: item[0] == "setMessageReaction" and item[1]["chat_id"] == 11,
            since=idx,
            timeout=30.0,
        )
        busy_idx = self.bot_srv.count()
        _, busy_mid = self._send("This busy prompt must never run.")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Still working" in item[1].get("text", ""),
            since=busy_idx,
            timeout=15.0,
        )
        self.assertEqual(
            [c for c in self.bot_srv.calls[busy_idx:] if c[0] == "setMessageReaction" and c[1].get("message_id") == busy_mid],
            [],
        )

        stop_idx = self.bot_srv.count()
        self._tap(thinking_msg, "Stop")
        self.bot_srv.wait_for(
            lambda item: item[0] == "answerCallbackQuery" and item[1].get("text") == "Stopping…",
            since=stop_idx,
            timeout=10.0,
        )
        self.bot_srv.wait_for(
            lambda item: item[0] in ("editMessageText", "sendMessage")
            and "⏹ Stopped." in item[1].get("text", "")
            and not item[1].get("reply_markup", {}).get("inline_keyboard"),
            since=stop_idx,
            timeout=60.0,
        )


@unittest.skipUnless(os.getenv("H_UI_TEST_MESH_DIR"), "requires dedicated h-mesh office")
class TelegramSurfaceMeshLiveTests(unittest.TestCase):
    """End-to-end checks: real h-mesh PoC office + MeshV2 + Controller + TelegramSurface + loopback Bot API."""

    def setUp(self) -> None:
        from h_ui.adapters.mesh_v2 import MeshV2

        self._state_dir = tempfile.TemporaryDirectory()
        self.addCleanup(self._state_dir.cleanup)
        self.bot_srv = _LoopbackBotApiServer()
        self.addCleanup(self.bot_srv.close)

        root = Path(os.environ["H_UI_TEST_MESH_DIR"])
        values = dict(
            line.split("=", 1)
            for line in (root / "poc.env").read_text(encoding="utf-8").splitlines()
            if line.startswith("H_MESH_") and "=" in line
        )
        self.headless_name = os.getenv("H_UI_TEST_MESH_HEADLESS_AGENT") or values["H_MESH_HEADLESS_AGENT"]
        self.tmux_name = os.getenv("H_UI_TEST_MESH_TMUX_AGENT") or values["H_MESH_TMUX_AGENT"]
        self.mesh = MeshV2(
            BackendConfig("mesh", values["H_MESH_API_URL"], values["H_MESH_API_TOKEN"], root / "ca.pem")
        )
        self.stop_event = threading.Event()
        self.events: queue.Queue = queue.Queue()
        self.api = TelegramApi(FAKE_BOT_TOKEN, self.stop_event, api_base=self.bot_srv.url)
        self.controller = Controller(
            self.mesh,
            state_dir=Path(self._state_dir.name),
            surface_id=f"telegram:{self.api.bot_id}",
            allowed_owners={"11", "22"},
            emit=self.events.put,
        )
        self.surface = TelegramSurface(
            self.api,
            self.controller,
            frozenset({11, 22, -100999}),
            self.events,
            self.stop_event,
            edit_interval=0.2,
            typing_interval=0.0,
        )
        self.poll_thread = threading.Thread(
            target=self.surface.run_polling,
            kwargs={"poll_timeout": 1},
            daemon=True,
        )
        self.poll_thread.start()
        self.addCleanup(self._shutdown_surface)
        self._uid = 0
        self._mid = 800
        self.bot_srv.wait_for(lambda item: item[0] == "setMyCommands", timeout=10.0)

    def _shutdown_surface(self) -> None:
        self.surface.stop(timeout_s=5.0)
        self.poll_thread.join(timeout=5.0)

    def _send(self, text: str, *, chat_id: int = 11) -> tuple[int, int]:
        self._uid += 1
        self._mid += 1
        self.bot_srv.updates.put({
            "update_id": self._uid,
            "message": {
                "message_id": self._mid,
                "chat": {"id": chat_id, "type": "private"},
                "from": {"id": chat_id},
                "text": text,
            },
        })
        return self._uid, self._mid

    def _tap(self, message: dict, title: str, *, chat_id: int = 11) -> None:
        rows = message["reply_markup"]["inline_keyboard"]
        btn = next(b for row in rows for b in row if title in b["text"])
        self._uid += 1
        self.bot_srv.updates.put({
            "update_id": self._uid,
            "callback_query": {
                "id": f"cb-{self._uid}",
                "from": {"id": chat_id},
                "data": btn["callback_data"],
                "message": {"chat": {"id": chat_id, "type": "private"}, "message_id": message["message_id"]},
            },
        })

    def test_e2e_mesh_overview_select_agui_new_stop_and_tmux(self) -> None:
        # 1. /overview shows headless + tmux agents and attaches office persistent keyboard.
        idx = self.bot_srv.count()
        self._send("/overview")
        _, ov_msg = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Office overview:" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        self.assertIn(self.headless_name, ov_msg["text"])
        self.assertIn(self.tmux_name, ov_msg["text"])
        labels = [b["text"] for row in ov_msg["reply_markup"]["keyboard"] for b in row]
        self.assertIn("📋 Overview", labels)
        self.assertIn("🔔 Alerts", labels)
        self.assertNotIn("📂 Sessions", labels)

        # 1b. Leading @agent bypasses missing-selection picker without setting sticky target.
        unselected_marker = "HUI-MENTION-" + secrets.token_hex(4)
        idx = self.bot_srv.count()
        _, mention_mid = self._send(f"@{self.headless_name} Reply with exactly this string: {unselected_marker}")
        self.bot_srv.wait_for(
            lambda item: item[0] == "setMessageReaction"
            and item[1]["message_id"] == mention_mid
            and item[1]["reaction"] == [{"type": "emoji", "emoji": "👀"}],
            since=idx,
            timeout=30.0,
        )
        self.bot_srv.wait_for(
            lambda item: item[0] in ("editMessageText", "sendMessage")
            and unselected_marker in item[1].get("text", "")
            and not item[1].get("reply_markup", {}).get("inline_keyboard"),
            since=idx,
            timeout=90.0,
        )
        idx = self.bot_srv.count()
        self._send("/status")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Active agent · (none selected)" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        # Empty body or unknown @agent mention returns a safe error.
        idx = self.bot_srv.count()
        self._send(f"@{self.headless_name}")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Include a message after the agent name." in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        idx = self.bot_srv.count()
        self._send("@missing-colleague hello")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Unknown or unavailable office target." in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        # 2. /agents picker selects hl-claude.
        idx = self.bot_srv.count()
        self._send("/agents")
        _, picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose an active office agent:" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._tap(picker, self.headless_name)
        _, hl_status = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and f"Active agent · {self.headless_name}" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        hl_labels = [b["text"] for row in hl_status["reply_markup"]["keyboard"] for b in row]
        self.assertTrue(any(lbl.startswith("🎛 Model · ") for lbl in hl_labels), hl_labels)
        self.assertIn("🔔 Alerts", hl_labels)
        self.assertIn("📊 Usage", hl_labels)
        self.assertIn("⚙️ Settings", hl_labels)
        for forbidden in ("⚡ Effort", "🧠 Memory", "📂 Sessions"):
            self.assertFalse(any(lbl.startswith(forbidden) for lbl in hl_labels), hl_labels)

        # /board (active target), /board all, and /alerts read live office state.
        idx = self.bot_srv.count()
        self._send("/board")
        _, b_one = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and self.headless_name in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        self.assertNotIn(self.tmux_name, b_one["text"])

        idx = self.bot_srv.count()
        self._send("/board all")
        _, b_all = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and self.headless_name in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        self.assertIn(self.tmux_name, b_all["text"])

        idx = self.bot_srv.count()
        self._send("/alerts")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage"
            and ("Recent office alerts:" in item[1].get("text", "") or "No recent office alerts." in item[1].get("text", "")),
            since=idx,
            timeout=20.0,
        )

        # Leading @tm-claude routes one turn to tmux without changing sticky hl-claude.
        oneoff_marker = "HUI-ONEOFF-" + secrets.token_hex(4)
        idx = self.bot_srv.count()
        self._send(f"@{self.tmux_name.upper()} Reply with exactly this string: {oneoff_marker}")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and oneoff_marker in item[1].get("text", ""),
            since=idx,
            timeout=90.0,
        )
        idx = self.bot_srv.count()
        self._send("/status")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and f"Active agent · {self.headless_name}" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )

        # /model on fixed-model mesh agent reports fixed model with no picker.
        idx = self.bot_srv.count()
        self._send("/model")
        _, mesh_model = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Local model fixed" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        self.assertNotIn("inline_keyboard", mesh_model.get("reply_markup", {}))

        # /usage on mesh returns office summary with enrolled targets.
        idx = self.bot_srv.count()
        self._send("/usage")
        _, mesh_usage = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Office usage" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        self.assertIn(self.headless_name, mesh_usage["text"])

        # 3. Live AG-UI streaming turn on hl-claude with 👀 receipt and exact marker.
        marker = "HUI-MESH-" + secrets.token_hex(4)
        idx = self.bot_srv.count()
        _, prompt_mid = self._send("Reply with exactly this string: " + marker)
        self.bot_srv.wait_for(
            lambda item: item[0] == "setMessageReaction"
            and item[1]["chat_id"] == 11
            and item[1]["message_id"] == prompt_mid
            and item[1]["reaction"] == [{"type": "emoji", "emoji": "👀"}],
            since=idx,
            timeout=30.0,
        )
        _, final_call = self.bot_srv.wait_for(
            lambda item: item[0] in ("editMessageText", "sendMessage")
            and marker in item[1].get("text", "")
            and not item[1].get("reply_markup", {}).get("inline_keyboard"),
            since=idx,
            timeout=90.0,
        )
        self.assertIn(marker, final_call["text"])

        # /usage reports office usage summary after the completed turn.
        idx = self.bot_srv.count()
        self._send("/usage")
        _, usage_msg = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Office usage" in item[1].get("text", ""),
            since=idx,
            timeout=15.0,
        )
        self.assertIn(self.headless_name, usage_msg["text"])
        self.assertIn(self.tmux_name, usage_msg["text"])

        # 4. /new rotates thread cleanly on headless agent.
        idx = self.bot_srv.count()
        self._send("/new")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Started a fresh conversation thread." in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )

        # 5. Live AG-UI Stop cancellation on hl-claude.
        idx = self.bot_srv.count()
        self._send("Count from 1 to 300 in prose, one full sentence per number.")
        _, thinking_msg = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage"
            and item[1]["chat_id"] == 11
            and item[1].get("reply_markup", {}).get("inline_keyboard"),
            since=idx,
            timeout=20.0,
        )
        self.bot_srv.wait_for(
            lambda item: item[0] == "setMessageReaction" and item[1]["chat_id"] == 11,
            since=idx,
            timeout=30.0,
        )
        stop_idx = self.bot_srv.count()
        self._tap(thinking_msg, "Stop")
        self.bot_srv.wait_for(
            lambda item: item[0] in ("editMessageText", "sendMessage")
            and "⏹ Stopped." in item[1].get("text", "")
            and not item[1].get("reply_markup", {}).get("inline_keyboard"),
            since=stop_idx,
            timeout=60.0,
        )

        # 6. Switch to tm-claude (tmux) -> capability-driven keyboard omits New chat, correlated reply arrives.
        idx = self.bot_srv.count()
        self._send("/agents")
        _, picker2 = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose an active office agent:" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._tap(picker2, self.tmux_name)
        _, tm_status = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and f"Active agent · {self.tmux_name}" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        tm_labels = [b["text"] for row in tm_status["reply_markup"]["keyboard"] for b in row]
        self.assertNotIn("✨ New chat", tm_labels)
        self.assertFalse(any(lbl.startswith("🎛 Model") for lbl in tm_labels), tm_labels)
        self.assertFalse(any(lbl.startswith("⚡ Effort") for lbl in tm_labels), tm_labels)
        self.assertFalse(any(lbl.startswith("🧠 Memory") for lbl in tm_labels), tm_labels)

        tm_marker = "HUI-TMUX-" + secrets.token_hex(4)
        idx = self.bot_srv.count()
        _, tm_mid = self._send("Reply with exactly this string: " + tm_marker)
        self.bot_srv.wait_for(
            lambda item: item[0] == "setMessageReaction"
            and item[1]["message_id"] == tm_mid
            and item[1]["reaction"] == [{"type": "emoji", "emoji": "👀"}],
            since=idx,
            timeout=30.0,
        )
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and tm_marker in item[1].get("text", ""),
            since=idx,
            timeout=90.0,
        )

    def test_live_office_alert_stream_delivers_only_to_configured_recipient(self) -> None:
        alerts = self.controller.dispatch(GetAlerts("11", 1))
        if not alerts:
            self.skipTest("requires a retained watchdog event")
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            namespace = ((f"telegram:{self.api.bot_id}-alerts", self.mesh.instance_id), "alerts")
            saved = Index(root, namespace, ("11",))
            saved.data["cursor"] = "0-0"
            saved.save()

            stop = threading.Event()
            events: queue.Queue = queue.Queue()
            api = TelegramApi(FAKE_BOT_TOKEN, stop, api_base=self.bot_srv.url)
            since = self.bot_srv.count()
            ctrl = Controller(
                self.mesh,
                state_dir=root,
                surface_id=f"telegram:{self.api.bot_id}-alerts",
                allowed_owners={"11", "22"},
                alert_recipients=("11",),
                emit=events.put,
            )
            surf = TelegramSurface(api, ctrl, frozenset({11, 22}), events, stop)
            try:
                self.bot_srv.wait_for(
                    lambda item: item[0] == "sendMessage"
                    and item[1]["chat_id"] == 11
                    and "Alert · " in item[1].get("text", ""),
                    since=since,
                    timeout=20.0,
                )
                time.sleep(0.2)
                self.assertEqual(
                    [c for c in self.bot_srv.calls[since:] if c[0] == "sendMessage" and c[1].get("chat_id") == 22],
                    [],
                )
            finally:
                surf.stop(timeout_s=5.0)

    @unittest.skipUnless(
        os.getenv("H_UI_TEST_MESH_WRITES") == "wt-tmux",
        "requires explicit disposable office opt-in",
    )
    def test_live_disposable_wt_tmux_pause_resume_and_ticket_cleanup(self) -> None:
        # Never sends a broadcast; operates strictly on disposable wt-tmux and cleans up its ticket.
        title = "h-ui tg disposable " + secrets.token_hex(8)
        board_path = "/agents/wt-tmux/board"

        def _cleanup_ticket() -> None:
            deadline = time.monotonic() + 20.0
            tickets = []
            while time.monotonic() < deadline:
                board = self.mesh.http.json("GET", board_path)
                tickets = [
                    t
                    for col in ("todo", "doing", "hold", "done")
                    for t in board[col]
                    if t["title"] == title and t["created_by"] == "api"
                ]
                if tickets:
                    break
                time.sleep(0.25)
            for ticket in tickets:
                self.mesh.http.json("DELETE", f"{board_path}/{ticket['id']}")

        # Pause -> Confirm -> Undo -> Confirm Resume (always resume in finally).
        resumed = False
        try:
            idx = self.bot_srv.count()
            self._send("/lifecycle")
            _, lc_tgt = self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and "Choose an agent to pause or resume" in item[1].get("text", ""),
                since=idx,
                timeout=20.0,
            )
            idx = self.bot_srv.count()
            self._tap(lc_tgt, "wt-tmux")
            _, lc_act = self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and "Choose a lifecycle action for wt-tmux" in item[1].get("text", ""),
                since=idx,
                timeout=20.0,
            )
            idx = self.bot_srv.count()
            self._tap(lc_act, "Pause")
            _, lc_confirm = self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and "Confirm: queue pause for wt-tmux?" in item[1].get("text", ""),
                since=idx,
                timeout=20.0,
            )
            idx = self.bot_srv.count()
            self._tap(lc_confirm, "Confirm pause")
            _, undo_msg = self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and "Pause queued for wt-tmux." in item[1].get("text", ""),
                since=idx,
                timeout=20.0,
            )
            idx = self.bot_srv.count()
            self._tap(undo_msg, "Undo (resume)")
            _, resume_confirm = self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and "Confirm: queue resume for wt-tmux?" in item[1].get("text", ""),
                since=idx,
                timeout=20.0,
            )
            idx = self.bot_srv.count()
            self._tap(resume_confirm, "Confirm resume")
            self.bot_srv.wait_for(
                lambda item: item[0] == "editMessageText" and "Resume queued for wt-tmux." in item[1].get("text", ""),
                since=idx,
                timeout=20.0,
            )
            resumed = True
        finally:
            if not resumed:
                from h_ui.core import ControlTarget

                self.controller.dispatch(
                    ControlTarget("11", next(t.id for t in self.mesh.list_targets() if t.label == "wt-tmux"), "resume", secrets.token_hex(12), confirmed=True)
                )

        # Add ticket on wt-tmux -> confirm -> verify queued -> cleanup uniquely titled ticket.
        self.addCleanup(_cleanup_ticket)
        idx = self.bot_srv.count()
        self._send("/addticket")
        _, tgt_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose an agent to receive the ticket" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._tap(tgt_picker, "wt-tmux")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Ticket title for wt-tmux?" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._send(title)
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Send - to reuse the title" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._send("-")
        _, prio_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Ticket priority for wt-tmux?" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._tap(prio_picker, "Low")
        _, confirm_ticket = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Confirm: queue ticket for wt-tmux?" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._tap(confirm_ticket, "Queue ticket")
        self.bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and f"Ticket queued for wt-tmux: {title} [low]." in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )

    @unittest.skipUnless(
        os.getenv("H_UI_TEST_HIRE_DIR"),
        "requires explicit disposable hire opt-in",
    )
    def test_live_disposable_wt_hire_and_retire_restore_exact_roster(self) -> None:
        from h_ui.adapters._http import HTTPError
        from h_ui.core import ListTargets, RetireAgent

        def _roster():
            return {
                r["agent"]: (r["port_type"], r.get("cli"), r.get("provider"), r.get("model"), r.get("paused"))
                for r in self.mesh.http.json("GET", "/agents")["agent_details"]
            }

        def _wait(agent_name: str, present: bool) -> None:
            deadline = time.monotonic() + 45.0
            while time.monotonic() < deadline:
                try:
                    status = self.mesh.http.json("GET", "/agents/" + agent_name)
                except HTTPError as exc:
                    if exc.status != 404:
                        raise
                    if not present:
                        return
                else:
                    if present and status.get("agent") == agent_name:
                        return
                time.sleep(0.25)
            self.fail(f"Timed out waiting for {agent_name} present={present}.")

        initial = _roster()
        self.assertEqual(set(initial), {"api", "host", "wt-tmux", "wt-headless", "hl-claude", "tm-claude"})
        hire_name = f"wt-hire-{secrets.randbelow(10**12)}"
        self.assertNotIn(hire_name, initial)

        # Select wt-headless so our newly hired throwaway agent is never the active selection when retiring.
        idx = self.bot_srv.count()
        self._send("/agents")
        _, ag_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose an active office agent" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._tap(ag_picker, "wt-headless")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Active agent · wt-headless" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )

        # Hire throwaway wt-hire-<n> via Telegram wizard.
        idx = self.bot_srv.count()
        self._send("/hire")
        self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Name for the new agent?" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._send(hire_name)
        _, prov_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and f"Choose a provider for {hire_name}" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._tap(prov_picker, "local")
        _, port_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and f"Choose a port type for {hire_name}" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._tap(port_picker, "headless")
        _, cli_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and f"Choose a CLI for {hire_name}" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._tap(cli_picker, "claude")
        _, model_picker = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and f"Choose a model for {hire_name}" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        first_model = model_picker["reply_markup"]["inline_keyboard"][0][0]["text"]
        idx = self.bot_srv.count()
        self._tap(model_picker, first_model)
        _, hire_confirm = self.bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Confirm: hire new office agent?" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        idx = self.bot_srv.count()
        self._tap(hire_confirm, "Confirm hire")
        self.bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and f"Hire admitted for {hire_name}" in item[1].get("text", ""),
            since=idx,
            timeout=20.0,
        )
        _wait(hire_name, True)

        retired = False
        try:
            idx = self.bot_srv.count()
            self._send("/retire")
            _, ret_picker = self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and "Choose an agent to retire" in item[1].get("text", ""),
                since=idx,
                timeout=20.0,
            )
            idx = self.bot_srv.count()
            self._tap(ret_picker, hire_name)
            self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and f"Type the exact agent name ({hire_name})" in item[1].get("text", ""),
                since=idx,
                timeout=20.0,
            )
            idx = self.bot_srv.count()
            self._send(hire_name)
            _, ret_confirm = self.bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and f"Final confirmation: retire {hire_name}?" in item[1].get("text", ""),
                since=idx,
                timeout=20.0,
            )
            idx = self.bot_srv.count()
            self._tap(ret_confirm, "Confirm retire")
            self.bot_srv.wait_for(
                lambda item: item[0] == "editMessageText" and f"Retirement admitted for {hire_name}" in item[1].get("text", ""),
                since=idx,
                timeout=20.0,
            )
            _wait(hire_name, False)
            retired = True
        finally:
            if not retired and hire_name in _roster():
                targets = self.controller.dispatch(ListTargets("11")) or ()
                match = next((t for t in targets if t.label == hire_name), None)
                if match is not None:
                    self.controller.dispatch(RetireAgent("11", match.id, hire_name, secrets.token_hex(12), confirmed=True))
                    _wait(hire_name, False)
            self.assertEqual(_roster(), initial)


if __name__ == "__main__":
    unittest.main()
