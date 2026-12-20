"""Write checks use one explicitly designated disposable agent and always clean up."""

from dataclasses import replace
import os
import secrets
import time
import unittest

from h_ui.adapters.mesh_v2 import MeshV2
from h_ui.core import AddTicket, Broadcast, ControlTarget, UiError
from h_ui.core.office import confirmed_action
from tests.test_live import Live
from tests.test_mesh_discovery import office_bundle


class ConfirmationTests(unittest.TestCase):
    def test_broadcast_is_distinct_from_target_control(self):
        message = Broadcast("owner", "hello", "one-use", confirmed=True)
        self.assertEqual(confirmed_action(message), ("broadcast", "broadcast"))
        for invalid in (replace(message, confirmed=False), replace(message, dedup_key=None),
                        replace(message, text="   "), replace(message, text="a\0b"),
                        ControlTarget("owner", "all", "broadcast", "key", confirmed=True)):
            with self.assertRaises(UiError):
                confirmed_action(invalid)

    def test_only_supported_and_explicitly_confirmed_actions(self):
        ticket = AddTicket("owner", "target", "Task", dedup_key="menu", confirmed=True)
        pause = ControlTarget("owner", "target", "pause", "menu", confirmed=True)
        self.assertEqual(confirmed_action(ticket), ("add_ticket", "board_write"))
        self.assertEqual(confirmed_action(pause), ("pause", "agents_admin"))
        self.assertEqual(confirmed_action(replace(pause, action="resume")), ("resume", "agents_admin"))
        for invalid in (replace(ticket, priority="urgent"), replace(ticket, title=" "),
                        replace(ticket, dedup_key=None), replace(ticket, confirmed=False),
                        replace(pause, action="retire"), replace(pause, action="hire"),
                        replace(pause, confirmed=1), replace(pause, dedup_key=" ")):
            with self.assertRaises(UiError):
                confirmed_action(invalid)


@unittest.skipUnless(os.getenv("H_UI_TEST_BROADCAST_AFTER"), "requires a retained PoC broadcast")
class BroadcastReceiptLive(unittest.TestCase):
    def test_single_live_broadcast_fanout_read_only(self):
        # A previous authorized single send is the evidence. Never reproduce
        # the office-wide side effect when this suite is run again.
        config = office_bundle("H_UI_TEST_MESH_DIR")
        self.assertEqual(config.url, "https://172.16.1.34:8080")
        mesh = MeshV2(config)
        self.assertEqual(mesh.http.json("GET", "/capabilities")["instance_id"], "hui/poc")
        cursor = os.environ["H_UI_TEST_BROADCAST_AFTER"]
        copies = []
        while True:
            page, after = mesh._page("/messages", cursor)
            copies.extend(r for r in page if r.get("source") == "api"
                          and r.get("text") == "h-ui broadcast test, no action needed")
            if after == cursor:
                break
            cursor = after
        self.assertEqual(len({r["stream_id"] for r in copies}), 1)
        self.assertCountEqual([r["destination"] for r in copies],
                              ["hl-claude", "tm-claude", "wt-headless", "wt-tmux", "host"])


@unittest.skipUnless(os.getenv("H_UI_TEST_MESH_WRITES") == "wt-tmux", "requires explicit disposable office opt-in")
class OfficeWriteLive(Live):
    def setUp(self):
        config = office_bundle("H_UI_TEST_MESH_DIR")
        self.assertEqual(config.url, "https://172.16.1.34:8080")
        self.mesh = MeshV2(config)
        caps = self.mesh.http.json("GET", "/capabilities")
        self.assertEqual(caps["instance_id"], "hui/poc")
        snap = self.start(self.mesh)
        self.assertTrue({"board_write", "agents_admin"} <= snap.backend.effective_office_actions)
        self.target = next(t for t in snap.targets if t.label == "wt-tmux" and t.port_type == "tmux")
        self.board = "/agents/wt-tmux/board"

    def _delivered(self, sid):
        deadline = time.monotonic() + 30
        while time.monotonic() < deadline:
            state = self.mesh.http.json("GET", "/deliveries/" + sid)["state"]
            if state == "delivered":
                return
            self.assertNotEqual(state, "failed")
            time.sleep(0.25)
        self.fail("Host delivery not confirmed.")

    def _matching(self, title):
        board = self.mesh.http.json("GET", self.board)
        return [t for column in ("todo", "doing", "hold", "done") for t in board[column]
                if t["title"] == title and t["created_by"] == "api"]

    def _cleanup_ticket(self, title):
        deadline = time.monotonic() + 20
        while not (tickets := self._matching(title)) and time.monotonic() < deadline:
            time.sleep(0.25)
        self.assertTrue(tickets, "No test ticket visible for cleanup.")
        for ticket in tickets:
            self.assertRegex(ticket["id"], r"^[a-f0-9]{32}$")
            result = self.mesh.http.json("DELETE", self.board + "/" + ticket["id"])
            self.assertTrue(result["deleted"])
        self.assertFalse(self._matching(title))

    def test_pause_resume_delivery_then_ticket_once_and_cleanup(self):
        pause = ControlTarget("1", self.target.id, "pause", secrets.token_hex(12), confirmed=True)
        resume = ControlTarget("1", self.target.id, "resume", secrets.token_hex(12), confirmed=True)
        for invalid in (replace(pause, confirmed=False), replace(pause, target_id="stale")):
            with self.assertRaises(UiError):
                self.dispatch(invalid)
        # Adapter delivery references stay private. Exercise the host delivery
        # channel directly and always send the separately confirmed resume.
        try:
            self._delivered(self.mesh.write(self.target, pause))
        finally:
            self._delivered(self.mesh.write(self.target, resume))
        title = "h-ui disposable check " + secrets.token_hex(12)
        ticket = AddTicket("1", self.target.id, title, priority="low", dedup_key=secrets.token_hex(12), confirmed=True)
        self.addCleanup(self._cleanup_ticket, title)
        result = self.dispatch(ticket)
        self.assertEqual((result.action, result.status, result.target_label), ("add_ticket", "queued", "wt-tmux"))
        self.assertIsNone(self.dispatch(ticket))
        deadline = time.monotonic() + 20
        while not (tickets := self._matching(title)) and time.monotonic() < deadline:
            time.sleep(0.25)
        self.assertEqual(len(tickets), 1)
        self.assertEqual(tickets[0]["description"], title)
        self.assertEqual(tickets[0]["priority"], "low")
