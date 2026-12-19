"""Opt-in real service tests. See docs/POC.md for private inputs and side effects."""

import os
from pathlib import Path
from queue import Queue
import secrets
from tempfile import TemporaryDirectory
import time
import unittest

from h_ui.config import BackendConfig
from h_ui.core import (
    CancelTurn, Controller, GetChatSnapshot, ListSessions, NewSession, SelectSession,
    SelectTarget, Shutdown, SubmitPrompt, TurnAccepted, TurnBusy, TurnRejected,
    TurnStarted, TurnTerminal, UiError,
)
from h_ui.core.backend import Accepted, CancelSignal, Progress, Result
from h_ui.adapters.agent_v1 import AgentV1


class Live(unittest.TestCase):
    def start(self, adapter):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.queue = Queue()
        self.controller = Controller(adapter, state_dir=Path(work.name), surface_id="integration",
                                     allowed_owners={"1", "2", "-3"}, emit=self.queue.put)
        self.dispatch = self.controller.dispatch
        self.addCleanup(self.dispatch, Shutdown())
        snapshot = self.dispatch(GetChatSnapshot("1"))
        self.assertTrue(snapshot.targets)
        return snapshot

    def until(self, kind):
        deadline = time.monotonic() + 100
        events = []
        while True:
            event = self.queue.get(timeout=max(0, deadline - time.monotonic()))
            events.append(event)
            if isinstance(event, kind):
                return events
            if isinstance(event, (TurnRejected, TurnTerminal)):
                self.fail("Unexpected turn outcome before " + kind.__name__)

    def exact_reply(self):
        marker = "HUI-" + secrets.token_hex(4)
        intent = SubmitPrompt("1", "Reply with exactly this string: " + marker, "123", "key")
        turn = self.dispatch(intent)
        self.assertIsNone(self.dispatch(intent))
        events = self.until(TurnTerminal)
        self.assertEqual(sum(isinstance(e, TurnAccepted) for e in events), 1)
        self.assertEqual(sum(isinstance(e, TurnStarted) for e in events), 1)
        self.assertEqual(events[-1].turn_id, turn)
        self.assertEqual(events[-1].outcome, "completed")
        self.assertTrue(events[-1].final_text.strip() == marker, "Unexpected live reply")
        self.assertIsNone(self.dispatch(intent))

    def stop_turn(self):
        turn = self.dispatch(SubmitPrompt("1", "Count to 300 in prose, one sentence per number."))
        self.until(TurnAccepted)
        self.assertIsNone(self.dispatch(SubmitPrompt("1", "This busy prompt must never run.")))
        self.until(TurnBusy)
        self.assertFalse(self.dispatch(CancelTurn("2", turn)))
        self.assertFalse(self.dispatch(CancelTurn("1", "stale")))
        start = time.monotonic()
        self.assertTrue(self.dispatch(CancelTurn("1", turn)))
        self.assertLess(time.monotonic() - start, 0.5)
        end = self.until(TurnTerminal)[-1]
        self.assertEqual(end.outcome, "cancelled")
        self.assertIsNone(end.final_text)


@unittest.skipUnless(os.getenv("H_UI_TEST_AGENT_BEARER_FILE"), "requires private h-agent service")
class AgentLive(Live):
    def setUp(self):
        key = Path(os.environ["H_UI_TEST_AGENT_BEARER_FILE"]).read_text().strip()
        self.agent = AgentV1(BackendConfig("agent", os.environ["H_UI_TEST_AGENT_URL"], key))
        snapshot = self.start(self.agent)
        self.target = next(t for t in snapshot.targets if t.cli == "claude")
        self.dispatch(SelectTarget("1", self.target.id))

    def test_turn_and_private_sessions(self):
        self.assertIsNone(self.dispatch(GetChatSnapshot("-3")))
        self.assertIsNone(self.dispatch(GetChatSnapshot("4")))
        self.exact_reply()
        first, = self.dispatch(ListSessions("1"))
        self.dispatch(NewSession("1", "new"))
        self.assertIsNone(self.dispatch(NewSession("1", "new")))
        self.assertEqual(len(self.dispatch(ListSessions("1"))), 2)
        self.assertEqual(self.dispatch(SelectSession("1", first.id)).active_session, first)
        self.dispatch(SelectTarget("2", self.target.id))
        self.assertEqual(self.dispatch(ListSessions("2")), ())
        with self.assertRaises(UiError):
            self.dispatch(SelectSession("2", first.id))

    def test_stop(self):
        self.stop_turn()

    def test_disconnect_and_resume_same_job(self):
        marker = "HUI-" + secrets.token_hex(4)
        submit = self.agent.submit(self.target, "job", "hui-test-" + secrets.token_hex(12),
                                   "Reply with exactly this string: " + marker, {}, CancelSignal())
        self.assertIsInstance(submit, Accepted)
        job = submit.handle
        events = self.agent.events(job)
        self.assertIsInstance(next(events), Progress)
        self.assertEqual(job.after, 1)
        reader = job.reader
        reader.abort()
        remaining = list(events)
        self.assertEqual(sum(isinstance(e, Result) for e in remaining), 1)
        self.assertTrue(remaining[-1].final_text.strip() == marker)
        self.assertEqual(self.agent.status(job), remaining[-1])
        self.assertGreater(job.after, 1)
