"""Pure state and wire decoding checks. No transport doubles."""

from io import BytesIO
from pathlib import Path
import tempfile
import unittest

from h_ui.adapters._http import sse
from h_ui.adapters.agent_v1 import _result
from h_ui.core import UiError
from h_ui.core.state import Index


class StateTests(unittest.TestCase):
    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)

    def test_owner_backend_and_surface_isolation(self):
        first = Index(self.root, ("ui", "agent"), "1")
        first.new("backend", named=True)
        session = first.summaries("backend")[0]
        self.assertNotEqual(first.active("backend")["key"], session.id)
        for surface, backend, owner in (("web", "agent", "1"), ("ui", "mesh", "1"), ("ui", "agent", "2")):
            other = Index(self.root, (surface, backend), owner)
            self.assertEqual(other.summaries("backend"), ())
            with self.assertRaises(UiError):
                other.select("backend", session.id)

    def test_recent_claim_survives_reload(self):
        index = Index(self.root, "surface", "1")
        self.assertTrue(index.claim("receipt"))
        self.assertFalse(Index(self.root, "surface", "1").claim("receipt"))
        self.assertEqual(index.path.stat().st_mode & 0o777, 0o600)

    def test_monotonic_labels_survive_migration_rename_and_delete(self):
        index = Index(self.root, "surface", "1")
        index.new("backend", named=True)
        item = index.active("backend")
        item["label"] = "Chat 12"
        del index.data["last_chat_number"]  # Original PoC state file.
        index.save()
        index = Index(self.root, "surface", "1")
        index.rename("backend", item["id"], "Chat 13")
        index.new("backend", named=True)
        current = index.active("backend")
        self.assertEqual(current["label"], "Chat 14")
        for label in ("", "  ", "x" * 49, "bad\nname", "Chat 13"):
            with self.assertRaises(UiError):
                index.rename("backend", current["id"], label)
        index.remove_active("backend", current["id"])
        index = Index(self.root, "surface", "1")
        self.assertIsNone(index.active("backend"))
        index.new("backend", named=True)
        self.assertEqual(index.active("backend")["label"], "Chat 15")

    def test_target_rotation_is_independent(self):
        index = Index(self.root, "surface", "1")
        for agent in ("A", "B"):
            index.new(agent, named=False)
        old = index.active("A")["key"]
        other = index.active("B")["key"]
        index.new("A", named=False)
        self.assertNotEqual(index.active("A")["key"], old)
        self.assertEqual(index.active("B")["key"], other)
        self.assertEqual(len(index.summaries("A")), 1)


class WireTests(unittest.TestCase):
    def test_comments_boundaries_and_partial_frame(self):
        data = ': heartbeat\r\n\r\nid: 5\r\ndata: {"text":\r\ndata: "☕"}\r\n\r\ndata: {"incomplete":'
        self.assertEqual(list(sse(BytesIO(data.encode()))), [("5", None, {"text": "☕"})])

    def test_storage_warning_preserves_text_and_usage(self):
        result = _result({"type": "run.failed", "response": "answer", "error": {"code": "storage_failed"},
                          "usage": {"x": 1}, "usage_is_incomplete": True})
        self.assertEqual((result.outcome, result.final_text, result.usage), ("failed", "answer", {"x": 1}))
        self.assertEqual(set(result.warnings), {"storage_failed", "usage_incomplete"})

    def test_cancelled_never_exposes_draft(self):
        self.assertIsNone(_result({"type": "run.cancelled", "response": "draft"}).final_text)


class ReconciliationTests(unittest.TestCase):
    def test_corrected_agui_message_replaces_earlier_draft(self):
        from h_ui.adapters.mesh_v2 import OfficeTurn, _agui
        from h_ui.core.backend import Text
        turn = OfficeTurn("agent", "agui", "internal", run="run", thread="thread")
        records = [
            {"type": "RUN_STARTED", "runId": "run", "threadId": "thread"},
            {"type": "TEXT_MESSAGE_START", "messageId": "one", "role": "assistant"},
            {"type": "TEXT_MESSAGE_CONTENT", "messageId": "one", "delta": "draft"},
            {"type": "TEXT_MESSAGE_END", "messageId": "one"},
            {"type": "TEXT_MESSAGE_START", "messageId": "two", "role": "assistant"},
            {"type": "TEXT_MESSAGE_CONTENT", "messageId": "two", "delta": "final"},
            {"type": "TEXT_MESSAGE_CONTENT", "messageId": "two", "delta": " answer"},
            {"type": "TEXT_MESSAGE_END", "messageId": "two"},
            {"type": "RUN_FINISHED", "runId": "run", "threadId": "thread", "outcome": {"type": "success"}},
        ]
        events = list(_agui(turn, ((None, None, record) for record in records)))
        ids = [e.segment_id for e in events if isinstance(e, Text)]
        self.assertNotEqual(ids[0], ids[1])
        self.assertEqual(ids[1], ids[2])
        self.assertEqual(events[-1].final_text, "final answer")

    def test_unavailable_reply_is_completed_with_warning(self):
        from h_ui.adapters.mesh_v2 import OfficeTurn, _agui
        turn = OfficeTurn("agent", "agui", "internal")
        result, = _agui(turn, [(None, None, {"type": "RUN_ERROR", "code": "reply_unavailable"})])
        self.assertEqual(result.outcome, "completed")
        self.assertIsNone(result.final_text)
        self.assertEqual(result.warnings, ("reply_unavailable",))
