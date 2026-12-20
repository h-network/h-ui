"""Public office controls and opt-in real SSE replay across controller restarts."""

import os
from pathlib import Path
from queue import Queue
from tempfile import TemporaryDirectory
import time
import unittest

from h_ui.adapters._mesh_reads import _alert, _position
from h_ui.adapters.mesh_v2 import MeshV2
from h_ui.core import (
    Controller, GetAlerts, GetBoard, GetChatSnapshot, GetOverview, OfficeAlert,
    SelectTarget, Shutdown, SubmitPrompt, TurnAccepted, TurnTerminal, UiError, parse_mention,
)
from h_ui.core.state import Index
from tests.test_live import Live
from tests.test_mesh_discovery import office_bundle


class OfficeReadTests(unittest.TestCase):
    def test_only_first_position_routes(self):
        for text in ("hi @someone", " @someone hi", "a@b", "@a-b@example.com", "@a_b hi", "@" + "a" * 64):
            self.assertIsNone(parse_mention(text))
        self.assertEqual(parse_mention("@Agent-1\t hello @another\nline two"), ("agent-1", "hello @another\nline two"))
        self.assertEqual(parse_mention("@Agent"), ("agent", ""))

    def test_watchdog_fields_are_filtered(self):
        private = {"kind": "credential", "account": "private", "cli": "claude",
                   "status": "expiring", "other": "private", "ts": "private"}
        self.assertNotIn("private", repr(_alert(private)))
        self.assertIsNone(_alert({"kind": "other", "agent": "unknown"}))
        self.assertIsNone(_alert({"kind": "stalled", "agent": []}))
        self.assertIn("2m", _alert({"kind": "stalled", "agent": "agent", "doing_age_s": 123}).detail)
        self.assertGreater(_position("10-0"), _position("9-1"))
        with self.assertRaises(UiError):
            _position("invalid")


@unittest.skipUnless(os.getenv("H_UI_TEST_MESH_DIR"), "requires a dedicated office")
class OfficeReadLive(Live):
    def setUp(self):
        self.mesh = MeshV2(office_bundle("H_UI_TEST_MESH_DIR"))
        snapshot = self.start(self.mesh)
        self.assertTrue({"overview", "board_read", "alerts", "broadcast"} <= snapshot.backend.effective_office_actions)
        root = Path(os.environ["H_UI_TEST_MESH_DIR"])
        names = dict(line.split("=", 1) for line in (root / "poc.env").read_text().splitlines()
                     if line.startswith(("H_MESH_HEADLESS_AGENT=", "H_MESH_TMUX_AGENT=")))
        self.sticky = next(t for t in snapshot.targets if t.label == names["H_MESH_HEADLESS_AGENT"])
        self.once = next(t for t in snapshot.targets if t.label == names["H_MESH_TMUX_AGENT"])

    def test_board_and_overview_match_the_roster(self):
        entries = self.dispatch(GetBoard("1", "all"))
        overview = self.dispatch(GetOverview("1"))
        self.assertEqual({e.target.id for e in entries}, {e.target.id for e in overview})
        self.dispatch(SelectTarget("1", self.sticky.id))
        active, = self.dispatch(GetBoard("1"))
        self.assertEqual(active.target.id, self.sticky.id)
        self.assertLessEqual(len(active.todo), 10)
        with self.assertRaises(UiError):
            self.dispatch(GetBoard("1", "target", "stale"))
        with self.assertRaises(UiError):
            self.dispatch(GetBoard("1", "all", self.once.id))

    def test_one_off_route_keeps_sticky_target_and_uses_own_path(self):
        self.dispatch(SelectTarget("1", self.sticky.id))
        for intent in (SubmitPrompt("1", "@missing-agent text"), SubmitPrompt("1", "@" + self.once.label),
                       SubmitPrompt("1", "text", target_override="invalid")):
            with self.assertRaises(UiError):
                self.dispatch(intent)
        turn = self.dispatch(SubmitPrompt("1", f"@{self.once.label.upper()} Reply with exactly OK.", dedup_key="one"))
        self.assertIsNone(self.dispatch(SubmitPrompt("1", "duplicate", dedup_key="one")))
        events = self.until(TurnTerminal)
        accepted, = [e for e in events if isinstance(e, TurnAccepted)]
        self.assertEqual((accepted.turn_id, accepted.target_id), (turn, self.once.id))
        self.assertFalse(accepted.routed_implicitly)
        self.assertEqual(events[-1].outcome, "completed")
        self.assertEqual(self.dispatch(GetChatSnapshot("1")).selected_target_id, self.sticky.id)

    def test_alert_tail_and_resume_from_persisted_cursor(self):
        alerts = self.dispatch(GetAlerts("1", 1))
        self.assertIsNone(self.dispatch(GetAlerts("-3")))
        for limit in (0, 1001, True):
            with self.assertRaises(UiError):
                self.dispatch(GetAlerts("1", limit))
        if not alerts:
            self.skipTest("requires a retained watchdog event")
        last, = alerts
        self.assertIsInstance(last, OfficeAlert)
        self.assertEqual(last.recipient_chat_ids, ("1",))
        _, tail = self.mesh.alerts(0)
        with TemporaryDirectory() as work:
            root, events = Path(work), Queue()
            namespace = (("alerts-live", self.mesh.instance_id), "alerts")
            def checkpoint():
                return Index(root, namespace, ("1",))

            def run():
                return Controller(self.mesh, state_dir=root, surface_id="alerts-live",
                                  allowed_owners={"1", "2"}, alert_recipients={"1"}, emit=events.put)

            # A fresh installation silently seeds at the true tail.
            for phase in ("seed", "replay", "restart"):
                if phase == "replay":
                    saved = checkpoint()
                    saved.data["cursor"] = "0-0"
                    saved.save()
                core = run()
                try:
                    deadline = time.monotonic() + 10
                    while checkpoint().data.get("cursor") != tail and time.monotonic() < deadline:
                        time.sleep(0.02)
                    self.assertEqual(checkpoint().data.get("cursor"), tail)
                    time.sleep(0.2)
                finally:
                    core.dispatch(Shutdown(2))
                self.assertFalse(core._threads)
                delivered = []
                while not events.empty():
                    delivered.append(events.get_nowait())
                if phase == "replay":
                    self.assertTrue(all(e.chat_id == "1" for e in delivered))
                    self.assertEqual(delivered[-1], last)
                else:
                    self.assertFalse(delivered)
