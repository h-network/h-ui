"""Opt-in real service tests. See docs/POC.md for private inputs and side effects."""

from dataclasses import replace
import os
from pathlib import Path
from queue import Queue
import secrets
from tempfile import TemporaryDirectory
import time
import unittest

from h_ui.config import BackendConfig
from h_ui.core import (
    CancelTurn, Controller, GetChatSnapshot, GetUsage, ListSessions, NewSession, SelectSession,
    DeleteSession, RenameSession, SetEffort, SetMemory, SetModel,
    SelectTarget, SetPreference, Shutdown, SubmitPrompt, TurnAccepted, TurnBusy, TurnRejected,
    TurnStarted, TurnTerminal, UiError,
)
from h_ui.core.backend import Accepted, CancelSignal, Progress, Result
from h_ui.core.state import Index
from h_ui.adapters._http import HTTPError
from h_ui.adapters.agent_v1 import AgentV1


class Live(unittest.TestCase):
    def start(self, adapter):
        work = TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.queue = Queue()
        self.state_dir = Path(work.name)
        self.controller = Controller(adapter, state_dir=self.state_dir, surface_id="integration",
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
        return events[-1]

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


@unittest.skipUnless(os.getenv("H_UI_TEST_POLICY_DIR"), "requires a hosted-mode discovery service")
class PolicyLive(Live):
    def test_model_policy_without_inference(self):
        for scope in ("allowed", "empty", "unrestricted"):
            key = (Path(os.environ["H_UI_TEST_POLICY_DIR"]) / scope).read_text().strip()
            agent = AgentV1(BackendConfig("agent", os.environ["H_UI_TEST_POLICY_URL"], key), scope=scope)
            snapshot = self.start(agent)
            target = next(t for t in snapshot.targets if t.cli == "claude")
            self.dispatch(SelectTarget("1", target.id))
            if scope == "empty":
                self.assertFalse({"effort", "model"} & target.effective_actions)
                with self.assertRaises(UiError):
                    self.dispatch(SetModel("1", "sonnet"))
                continue
            self.assertIn("model", target.effective_actions)
            if scope == "allowed":
                with self.assertRaises(UiError):
                    self.dispatch(SetModel("1", "outside-list"))
                model = "sonnet"
            else:
                model = "outside-list"
            self.assertEqual(self.dispatch(SetModel("1", model)).tuning.effective_model, model)
            self.assertIsNone(self.dispatch(SetModel("1", None)).tuning.model)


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

    def test_confirmed_delete_is_bound_to_active_session_and_owner(self):
        self.assertTrue({"rename_session", "delete_session"} <= self.target.effective_actions)
        first = self.dispatch(NewSession("1")).active_session
        renamed = self.dispatch(RenameSession("1", first.id, "  Research  ", "rename"))
        self.assertEqual(renamed.active_session.label, "Research")
        self.assertIsNone(self.dispatch(RenameSession("1", first.id, "Other", "rename")))
        current = self.dispatch(NewSession("1")).active_session
        self.dispatch(SelectTarget("2", self.target.id))
        self.dispatch(NewSession("2"))
        for intent in (DeleteSession("1", current.id), DeleteSession("1", first.id, confirmed=True),
                       DeleteSession("2", current.id, confirmed=True), RenameSession("2", current.id, "Other"),
                       RenameSession("1", first.id, "Other"), RenameSession("1", current.id, "Research")):
            with self.assertRaises(UiError):
                self.dispatch(intent)
        self.exact_reply()
        self.assertTrue(self.dispatch(GetUsage("1")).session_totals)
        intent = DeleteSession("1", current.id, "delete", confirmed=True)
        self.assertIsNone(self.dispatch(intent).active_session)
        self.assertIsNone(self.dispatch(intent))
        self.assertEqual(self.dispatch(ListSessions("1")), (replace(renamed.active_session, active=False),))
        self.assertIsNone(self.dispatch(GetUsage("1")).last_run)
        with self.assertRaises(UiError):
            self.dispatch(SelectSession("1", current.id))
        self.dispatch(SelectSession("1", first.id))
        # The empty first chat has no transcript, so DELETE responds with 404.
        self.assertIsNone(self.dispatch(DeleteSession("1", first.id, confirmed=True)).active_session)
        self.assertEqual(self.dispatch(ListSessions("1")), ())
        self.dispatch(SubmitPrompt("1", "Reply with OK."))
        self.assertEqual(self.until(TurnTerminal)[-1].outcome, "completed")
        self.assertEqual(self.dispatch(GetChatSnapshot("1")).active_session.label, "Chat 3")

    def test_server_busy_preserves_active_session_and_usage(self):
        self.exact_reply()
        active = self.dispatch(GetChatSnapshot("1")).active_session
        usage = self.dispatch(GetUsage("1"))
        index = Index(self.state_dir, ("integration", self.agent.instance_id), "1")
        key = index.active("backend")["key"]
        other = self.agent.submit(self.target, "job", key, "Count to 300 in prose.", {}, CancelSignal())
        self.assertIsInstance(other, Accepted)
        try:
            with self.assertRaises(HTTPError) as error:
                self.dispatch(DeleteSession("1", active.id, "busy", confirmed=True))
            self.assertEqual(error.exception.status, 409)
            self.assertEqual(self.dispatch(GetChatSnapshot("1")).active_session, active)
            self.assertEqual(self.dispatch(GetUsage("1")), usage)
        finally:
            self.agent.cancel(other.handle)
            list(self.agent.events(other.handle))
            self.agent.close(other.handle)
        self.assertIsNone(self.dispatch(DeleteSession("1", active.id, "retry", confirmed=True)).active_session)

    def test_fixed_model_explicit_defaults_and_session_usage(self):
        target = self.target
        self.assertTrue({"effort", "memory", "usage"} <= target.effective_actions)
        self.assertNotIn("model", target.effective_actions)
        snapshot = self.dispatch(GetChatSnapshot("1"))
        self.assertEqual(snapshot.tuning.effective_model, target.caps.tuning.model.fixed)
        limit = target.caps.limits.history_turns
        for invalid in (SetModel("1", "other"), SetEffort("1", None), SetEffort("1", "unknown"),
                        SetMemory("1", True), SetMemory("1", -1), SetMemory("1", limit.max + 1)):
            with self.assertRaises(UiError):
                self.dispatch(invalid)
        self.assertEqual(self.dispatch(SetMemory("1", limit.max)).tuning.history_turns, limit.max)
        self.assertEqual(self.dispatch(SetMemory("1", 1)).tuning.effective_memory, "1 turn")
        self.assertEqual(self.dispatch(SetMemory("1", 0, "off")).tuning.effective_memory, "Off")
        self.assertIsNone(self.dispatch(SetMemory("1", 1, "off")))
        self.assertEqual(self.dispatch(SetEffort("1", "")).tuning.effort, "")
        self.assertIsNone(self.dispatch(GetUsage("1")).last_run)
        terminal = self.exact_reply()
        usage = self.dispatch(GetUsage("1"))
        self.assertEqual(usage.last_run.counters, terminal.usage)
        tokens = {k: v for k, v in terminal.usage.items() if k.lower().endswith("tokens")}
        self.assertTrue(tokens)
        self.assertEqual(usage.session_totals, {target.id: tokens})
        self.assertIsNone(usage.office_summary)
        session = self.dispatch(GetChatSnapshot("1")).active_session
        fresh = self.dispatch(NewSession("1"))
        self.assertEqual((fresh.tuning.history_turns, fresh.tuning.effort), (0, ""))
        self.assertIsNone(self.dispatch(GetUsage("1")).last_run)
        self.dispatch(SelectSession("1", session.id))
        self.assertEqual(self.dispatch(GetUsage("1")), usage)
        self.dispatch(SelectTarget("2", target.id))
        self.assertIsNone(self.dispatch(GetUsage("2")).last_run)
        self.assertIsNone(self.dispatch(GetChatSnapshot("2")).tuning.history_turns)
        self.assertIsNone(self.dispatch(SetMemory("1", None)).tuning.history_turns)

    def test_pre_dispatch_stop_has_no_acceptance(self):
        def stop_on_start(event):
            self.queue.put(event)
            if isinstance(event, TurnStarted):
                second.dispatch(CancelTurn(event.chat_id, event.turn_id))

        self.dispatch(Shutdown())
        second = Controller(self.agent, state_dir=self.state_dir, surface_id="integration",
                            allowed_owners={"1"}, emit=stop_on_start)
        self.addCleanup(second.dispatch, Shutdown())
        second.dispatch(GetChatSnapshot("1"))
        second.dispatch(SubmitPrompt("1", "This pre-dispatch cancellation should prevent submission."))
        events = self.until(TurnTerminal)
        self.assertEqual(events[-1].outcome, "cancelled")
        self.assertFalse(any(isinstance(e, TurnAccepted) for e in events))

    def test_restart_keeps_session_selection_and_dedup(self):
        session = self.dispatch(NewSession("1", "create")).active_session
        self.dispatch(SetPreference("1", "activity", False))
        self.dispatch(Shutdown())
        second = Controller(self.agent, state_dir=self.state_dir, surface_id="integration",
                            allowed_owners={"1"}, emit=self.queue.put)
        self.addCleanup(second.dispatch, Shutdown())
        snapshot = second.dispatch(GetChatSnapshot("1"))
        self.assertEqual(snapshot.active_session, session)
        self.assertFalse(snapshot.preferences.activity)
        self.assertIsNone(second.dispatch(NewSession("1", "create")))
        self.assertEqual(second.dispatch(ListSessions("1")), (session,))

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


@unittest.skipUnless(os.getenv("H_UI_TEST_MESH_DIR"), "requires dedicated h-mesh office")
class MeshLive(Live):
    def setUp(self):
        from h_ui.adapters.mesh_v2 import MeshV2

        root = Path(os.environ["H_UI_TEST_MESH_DIR"])
        values = dict(line.split("=", 1) for line in (root / "poc.env").read_text().splitlines()
                      if line.startswith("H_MESH_") and "=" in line)
        self.mesh = MeshV2(BackendConfig("mesh", values["H_MESH_API_URL"],
                                         values["H_MESH_API_TOKEN"], root / "ca.pem"))
        snapshot = self.start(self.mesh)
        self.headless = next(t for t in snapshot.targets if t.label == values["H_MESH_HEADLESS_AGENT"])
        self.tmux = next(t for t in snapshot.targets if t.label == values["H_MESH_TMUX_AGENT"])
        self.dispatch(SelectTarget("1", self.headless.id))

    def test_overview_selection_agui_and_new(self):
        from h_ui.core import GetOverview

        entries = self.dispatch(GetOverview("1"))
        self.assertIn(self.headless.id, {entry.target.id for entry in entries})
        self.assertNotIn("cancel", self.tmux.effective_actions)
        self.assertNotIn("new_session", self.tmux.effective_actions)
        self.exact_reply()
        old = self.dispatch(GetChatSnapshot("1")).active_session
        snapshot = self.dispatch(NewSession("1"))
        self.assertNotEqual(snapshot.active_session.id, old.id)
        self.dispatch(SelectTarget("1", self.tmux.id))
        with self.assertRaises(UiError):
            self.dispatch(NewSession("1"))
        self.assertEqual(self.dispatch(SelectTarget("1", self.headless.id)).active_session,
                         snapshot.active_session)

    def test_agui_stop(self):
        self.stop_turn()

    def test_usage_is_office_only_and_tuning_unavailable(self):
        snapshot = self.dispatch(GetChatSnapshot("1"))
        self.assertIn("usage", snapshot.backend.effective_office_actions)
        for target in snapshot.targets:
            self.assertFalse({"model", "effort", "memory", "usage"} & target.effective_actions)
        for intent in (SetModel("1", "other"), SetEffort("1", ""), SetMemory("1", 0)):
            with self.assertRaises(UiError):
                self.dispatch(intent)
        report = self.dispatch(GetUsage("1"))
        self.assertIsNone(report.last_run)
        self.assertFalse(report.session_totals)
        self.assertIsInstance(report.office_summary.by_target, tuple)
        self.assertIsNone(self.dispatch(GetUsage("-3")))

    def test_headless_envelope(self):
        session = "hui-test-" + secrets.token_hex(16)
        self.addCleanup(self.mesh.forget, self.headless, session)
        marker = "HUI-" + secrets.token_hex(4)
        submit = self.mesh.submit(self.headless, "envelope", session,
                                  "Reply with exactly this string: " + marker, {}, CancelSignal())
        self.assertIsInstance(submit, Accepted)
        self.addCleanup(self.mesh.close, submit.handle)
        events = list(self.mesh.events(submit.handle))
        self.assertEqual(events[-1].outcome, "completed")
        self.assertTrue(events[-1].final_text.strip() == marker)

    def test_tmux_correlated_reply(self):
        self.dispatch(SelectTarget("1", self.tmux.id))
        self.exact_reply()

    def test_tmux_sends_queue_in_order_and_replies_remain_bound(self):
        self.dispatch(SelectTarget("1", self.tmux.id))
        markers = ["HUI-" + secrets.token_hex(4) for _ in range(2)]
        turns = [self.dispatch(SubmitPrompt("1", "Reply with exactly this string: " + marker))
                 for marker in markers]
        accepted = []
        replies = {}
        deadline = time.monotonic() + 100
        while len(replies) < 2:
            event = self.queue.get(timeout=max(0, deadline - time.monotonic()))
            self.assertNotIsInstance(event, (TurnBusy, TurnRejected))
            if isinstance(event, TurnAccepted):
                accepted.append(event.turn_id)
            if isinstance(event, TurnTerminal):
                self.assertEqual(event.outcome, "completed")
                replies[event.turn_id] = event.final_text.strip()
        self.assertEqual(accepted, turns)
        self.assertTrue([replies[t] for t in turns] == markers)
