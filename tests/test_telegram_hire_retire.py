"""End-to-end Telegram Hire & Retire confirmation, wizard, eligibility, and failure tests.

Exercises the real TelegramSurface, real TelegramApi (loopback Bot API server),
real Controller, and real MeshV2 (loopback REST v2 office server) without touching
the shared PoC office.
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


def _agent_row(name: str, port_type: str, cli: str = "claude") -> dict:
    return {
        "agent": name,
        "port_type": port_type,
        "cli": cli,
        "presence": {"state": "idle"},
        "delivery_unverified": False,
        "capabilities": {
            "selected_path": "ag_ui" if port_type == "headless" else "envelope",
            "paths": [
                {
                    "path_id": "ag_ui" if port_type == "headless" else "envelope",
                    "supports_streaming": port_type == "headless",
                    "text_granularity": "delta" if port_type == "headless" else "none",
                    "supports_activity": port_type == "headless",
                    "supports_cancel": port_type == "headless",
                    "supports_reattach": False,
                    "supports_feed_resume": port_type != "headless",
                    "status_lookup": "delivery",
                }
            ],
            "supports_history": port_type == "headless",
            "supports_named_sessions": False,
            "supports_new_session": port_type == "headless",
            "supports_attachments": False,
            "tuning": {"model": {"mode": "none"}, "efforts": []},
        },
    }


class _LoopbackMembershipOffice:
    """Real loopback HTTP h-mesh server supporting /capabilities, /providers, /agents, POST /agents, DELETE /agents/{name}."""

    def __init__(self, *, grants: list[str], fail_delete: bool = False) -> None:
        self.grants = list(grants)
        self.fail_delete = fail_delete
        self.roster: list[dict] = [
            _agent_row("wt-headless", "headless"),
            _agent_row("wt-tmux", "tmux"),
            {"agent": "api", "port_type": "api", "presence": {"state": "idle"}},
            {"agent": "host", "port_type": "host", "presence": {"state": "idle"}},
        ]
        self.hires: list[dict] = []
        self.retires: list[str] = []
        self._lock = threading.Lock()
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
                            "instance_id": "loopback/membership",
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
                if self.path == "/providers":
                    self._reply(
                        200,
                        {
                            "providers": [
                                {
                                    "name": "local",
                                    "model": "qwen4-main",
                                    "small_model": "qwen4-small",
                                    "url": "http://172.16.0.11:8000",
                                    "has_token": True,
                                }
                            ]
                        },
                    )
                    return
                if self.path == "/agents":
                    with outer._lock:
                        rows = list(outer.roster)
                    self._reply(200, {"agents": [r["agent"] for r in rows], "agent_details": rows})
                    return
                self._reply(404, {"error": "not_found"})

            def do_POST(self):
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b"{}"
                body = json.loads(raw.decode("utf-8"))
                if self.path == "/agents":
                    with outer._lock:
                        outer.hires.append(body)
                        outer.roster.append(_agent_row(body["name"], body["port_type"], body["cli"]))
                        sid = f"{len(outer.hires):032x}"
                    self._reply(
                        202,
                        {
                            "stream_id": sid,
                            "agent": body["name"],
                            "cli": body["cli"],
                            "port_type": body["port_type"],
                            "status": "admitted",
                        },
                    )
                    return
                self._reply(404, {"error": "not_found"})

            def do_DELETE(self):
                if self.path.startswith("/agents/"):
                    name = self.path.split("/", 2)[2]
                    with outer._lock:
                        if outer.fail_delete:
                            self._reply(500, {"error": "host_error"})
                            return
                        outer.retires.append(name)
                        outer.roster = [r for r in outer.roster if r["agent"] != name]
                        sid = f"{(100 + len(outer.retires)):032x}"
                    self._reply(202, {"stream_id": sid, "agent": name, "status": "admitted"})
                    return
                self._reply(404, {"error": "not_found"})

        self._httpd = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2.0)


class TelegramHireRetireSurfaceTests(unittest.TestCase):
    def _boot(self, *, grants: list[str], fail_delete: bool = False):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        bot_srv = _LoopbackBotApiServer()
        self.addCleanup(bot_srv.close)
        mesh_srv = _LoopbackMembershipOffice(grants=grants, fail_delete=fail_delete)
        self.addCleanup(mesh_srv.close)

        stop = threading.Event()
        events: queue.Queue = queue.Queue()
        api = TelegramApi(FAKE_BOT_TOKEN, stop, api_base=bot_srv.url)
        mesh = MeshV2(BackendConfig("mesh", mesh_srv.url, "loopback-membership-token"))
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
                    "message_id": 600 + uid,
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

    def test_hire_headless_and_tmux_and_retire_with_typed_confirm_and_eligibility(self) -> None:
        bot_srv, mesh_srv = self._boot(grants=["overview", "agents_read", "agents_admin", "providers"])
        uid = 0

        def next_id() -> int:
            nonlocal uid
            uid += 1
            return uid

        # 1. Hire headless agent: ForceReply -> invalid/reserved name rejected -> edited_message declined ->
        #    valid name -> provider -> port -> CLI -> discovered model -> confirm -> double-tap safe.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/hire")
        _, name_prompt = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Name for the new agent?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertTrue(name_prompt.get("reply_markup", {}).get("force_reply"))

        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "host")
        bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Invalid or reserved agent name" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )

        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "wt-hire-1", kind="edited_message")
        bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Edits don't answer the open prompt" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )

        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "wt-hire-1")
        _, prov_picker = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose a provider for wt-hire-1" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertNotIn("172.16.0.11", json.dumps(prov_picker))

        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), prov_picker, "local")
        _, port_picker = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose a port type for wt-hire-1" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), port_picker, "headless")
        _, cli_picker = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose a CLI for wt-hire-1" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), cli_picker, "claude")
        _, model_picker = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Choose a model for wt-hire-1" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), model_picker, "qwen4-main")
        _, hire_confirm = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Confirm: hire new office agent?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        for detail in ("Name: wt-hire-1", "CLI: claude", "Port: headless", "Provider: local", "Model: qwen4-main"):
            self.assertIn(detail, hire_confirm["text"])
        self.assertEqual(mesh_srv.hires, [])

        # Confirm + double tap -> exactly ONE POST /agents, admitted wording, second tap expired.
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), hire_confirm, "Confirm hire")
        self._tap(bot_srv, next_id(), hire_confirm, "Confirm hire")
        bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and "Hire admitted for wt-hire-1" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        bot_srv.wait_for(
            lambda item: item[0] == "answerCallbackQuery" and "Expired" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertEqual(len(mesh_srv.hires), 1)
        self.assertEqual(
            mesh_srv.hires[0],
            {"name": "wt-hire-1", "cli": "claude", "port_type": "headless", "provider": "local", "model": "qwen4-main"},
        )

        # 2. Hire tmux omits model selector and shows "Provider default"; Cancel aborts cleanly.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/hire")
        bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Name for the new agent?" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "wt-hire-2")
        _, prov2 = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Choose a provider" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), prov2, "local")
        _, port2 = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Choose a port type" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), port2, "tmux")
        _, cli2 = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Choose a CLI" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), cli2, "claude")
        _, tmux_confirm = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Confirm: hire new office agent?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertIn("Model: Provider default", tmux_confirm["text"])
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), tmux_confirm, "Cancel")
        bot_srv.wait_for(lambda item: item[0] == "editMessageText" and "Cancelled." in item[1].get("text", ""), since=idx, timeout=10.0)
        self.assertEqual(len(mesh_srv.hires), 1)

        # 3. Active selected agent and infrastructure (api, host) are excluded from Retire.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/agents")
        _, ag_picker = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Choose an active office agent" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), ag_picker, "wt-hire-1")
        bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Active agent · wt-hire-1" in item[1].get("text", ""), since=idx, timeout=10.0)

        # /lifecycle on currently selected wt-hire-1 must NOT show Retire button.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/lifecycle")
        _, lc_tgt = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Choose an agent to pause or resume" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), lc_tgt, "wt-hire-1")
        _, lc_act = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Choose a lifecycle action for wt-hire-1" in item[1].get("text", ""), since=idx, timeout=10.0)
        lc_buttons = [b["text"] for row in lc_act["reply_markup"]["inline_keyboard"] for b in row]
        self.assertFalse(any("Retire" in b for b in lc_buttons), lc_buttons)

        # /retire picker must exclude active wt-hire-1 and infrastructure api/host.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/retire")
        _, ret_picker = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Choose an agent to retire" in item[1].get("text", ""), since=idx, timeout=10.0)
        ret_buttons = [b["text"] for row in ret_picker["reply_markup"]["inline_keyboard"] for b in row]
        for excluded in ("wt-hire-1", "api", "host"):
            self.assertFalse(any(excluded in b for b in ret_buttons), ret_buttons)

        # Switch away to wt-headless -> now wt-hire-1 is eligible for Retire.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/agents")
        _, ag_picker2 = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Choose an active office agent" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), ag_picker2, "wt-headless")
        bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Active agent · wt-headless" in item[1].get("text", ""), since=idx, timeout=10.0)

        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/retire")
        _, ret_picker2 = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Choose an agent to retire" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), ret_picker2, "wt-hire-1")
        bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Type the exact agent name (wt-hire-1)" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )

        # Wrong case or trailing space does NOT advance or retire.
        for wrong in ("WT-HIRE-1", "wt-hire-1 "):
            idx = bot_srv.count()
            self._send(bot_srv, next_id(), wrong)
            bot_srv.wait_for(
                lambda item: item[0] == "sendMessage" and "Name did not match." in item[1].get("text", ""),
                since=idx,
                timeout=10.0,
            )
        self.assertEqual(mesh_srv.retires, [])

        # Exact name opens a SEPARATE confirmation menu (still zero DELETE calls!).
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "wt-hire-1")
        _, ret_confirm = bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Final confirmation: retire wt-hire-1?" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertEqual(mesh_srv.retires, [])

        # Confirm + double tap -> exactly ONE DELETE /agents/wt-hire-1, admitted wording.
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), ret_confirm, "Confirm retire")
        self._tap(bot_srv, next_id(), ret_confirm, "Confirm retire")
        bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and "Retirement admitted for wt-hire-1" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        bot_srv.wait_for(
            lambda item: item[0] == "answerCallbackQuery" and "Expired" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertEqual(mesh_srv.retires, ["wt-hire-1"])

    def test_failed_retire_preserves_state_and_missing_grants_refuse_cleanly(self) -> None:
        # Missing providers grant -> /hire refused, /retire still allowed; HTTP 500 on DELETE preserves state.
        bot_srv, mesh_srv = self._boot(grants=["overview", "agents_read", "agents_admin"], fail_delete=True)
        uid = 0

        def next_id() -> int:
            nonlocal uid
            uid += 1
            return uid

        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/hire")
        bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Hiring agents is unavailable." in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )

        # Select wt-headless, attempt to retire wt-tmux -> server returns 500 -> safe error, active selection preserved.
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/agents")
        _, ag = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Choose an active office agent" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), ag, "wt-headless")
        bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Active agent · wt-headless" in item[1].get("text", ""), since=idx, timeout=10.0)

        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/retire")
        _, rp = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Choose an agent to retire" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), rp, "wt-tmux")
        bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Type the exact agent name (wt-tmux)" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "wt-tmux")
        _, rc = bot_srv.wait_for(lambda item: item[0] == "sendMessage" and "Final confirmation: retire wt-tmux?" in item[1].get("text", ""), since=idx, timeout=10.0)
        idx = bot_srv.count()
        self._tap(bot_srv, next_id(), rc, "Confirm retire")
        bot_srv.wait_for(
            lambda item: item[0] == "editMessageText" and "Could not admit retirement." in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        idx = bot_srv.count()
        self._send(bot_srv, next_id(), "/status")
        bot_srv.wait_for(
            lambda item: item[0] == "sendMessage" and "Active agent · wt-headless" in item[1].get("text", ""),
            since=idx,
            timeout=10.0,
        )
        self.assertEqual(mesh_srv.retires, [])


if __name__ == "__main__":
    unittest.main()
