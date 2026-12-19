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
