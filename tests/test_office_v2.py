"""Authenticated localhost office v2 exercises. No external office or Telegram."""
import json
from pathlib import Path
import tempfile
import threading
import time
import unittest

from h_ui.office import Adapter, Controller, OfficeError
from tools.office_fixture import FakeOffice


class OfficeV2(unittest.TestCase):
    def setUp(self):
        self.o = FakeOffice()
        self.addCleanup(self.o.close)
        self.o.add_live("nova")
        self.o.add_live("box", "openshell")
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.events = []

    def make(self, chat="23", **kwargs):
        c = Controller(Adapter(self.o.url, self.o.token), chat_id=chat, bot_id="9", state_dir=self.root,
                       emit=self.events.append, **kwargs)
        self.addCleanup(c.shutdown)
        c.start()
        self.c = c
        return c

    def confirm(self):
        return dict(confirmed=True, revision=self.c.snapshot().revision)

    def wait(self, read, timeout=4):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if value := read():
                return value
            time.sleep(.01)
        self.fail("Timed out. Events: " + repr([(e.kind, e.code) for e in self.events]))

    def event(self, kind, tid):
        return self.wait(lambda: next((e for e in self.events if e.kind == kind and e.turn_id == tid), None))

    def submit(self, agent="nova", key="send"):
        turn = self.c.send("private prompt", key, 100, agent=agent)
        return self.event("accepted", turn)

    def test_metadata_filters_and_read_grants(self):
        self.o.agents["alice"]["presence"]["state"] = "stuck"
        self.o.agents["alice"]["delivery_unverified"] = True
        c = self.make()
        snapshot = c.snapshot()
        self.assertEqual(snapshot.accounts["claude"], ("default", "research"))
        a, b, nova, box = snapshot.agents
        self.assertEqual(a.presence, "unknown")
        self.assertTrue(c.status("alice").delivery_unverified)
        self.assertEqual(nova.accounts, snapshot.accounts["claude"])
        self.assertTrue(nova.can_send and box.can_new and box.can_cancel and box.can_history)
        self.assertFalse(a.can_new or a.can_cancel or b.can_history)
        self.assertEqual(vars(c.providers()[0]), dict(name="local", model="local-model", small_model="local-small"))
        self.o.grants -= {"board_read", "providers", "broadcast"}
        self.o.target_grants["headless"].remove("contexts")
        self.o.target_grants["openshell"].remove("cancel")
        self.o.kinds = ["Message"]
        snap = c.snapshot(refresh=True)
        self.assertFalse(snap.can_broadcast or snap.can_pause or snap.agents[-1].can_cancel)
        for action in (c.providers, c.board, lambda: c.history("nova"), lambda: c.status("host"),
                       lambda: c.dead("../host"), lambda: c.dead("api")):
            with self.assertRaises(OfficeError):
                action()
        self.assertFalse(self.o.writes)
        self.o.publish("/alerts", kind="credential", cli="codex", status="expired", account="never-display")
        self.assertEqual(c.alerts()[-1].agent, "codex")
        self.assertNotIn("never-display", repr(c.alerts()))

    def test_port_switch_is_operator_granted_confirmed_and_uses_cli_capabilities(self):
        c = self.make()
        self.o.grants.add("agents_switch_port")
        self.o.agents["nova"]["capabilities"]["tuning"]["model"] = {
            "mode": "allowed", "fixed": None, "choices": ["local-model", "local-small"]}
        self.o.agents["nova"]["capabilities"]["tuning"]["efforts"] = ["low", "high"]
        c._refresh()
        bob = next(a for a in c.snapshot().agents if a.name == "bob")
        self.assertTrue(bob.can_switch_port)
        self.assertEqual(bob.switch_models, ("local-model", "local-small"))
        self.assertEqual(bob.switch_efforts, ("high", "low"))

        revision = c.snapshot().revision
        with self.assertRaises(OfficeError):
            c.switch_port("bob", "headless", "bad-model-key", model="not-advertised",
                          confirmed=True, revision=revision)
        self.assertFalse(self.o.switch_posts)
        result = c.switch_port("bob", "headless", "switch-key-001", model="local-model",
                               effort="high", confirmed=True, revision=c.snapshot().revision)
        self.assertEqual(result.status, "queued")
        self.assertEqual(self.o.switch_posts[0][1], {
            "port_type": "headless", "model": "local-model", "effort": "high"})
        self.assertIsNone(c.switch_port("bob", "headless", "switch-key-001", model="local-model",
                                        effort="high", confirmed=True, revision=c.snapshot().revision))
        self.assertEqual(len(self.o.switch_posts), 1)
        c._refresh()
        bob = next(a for a in c.snapshot().agents if a.name == "bob")
        self.assertIsNotNone(bob.switching)
        self.assertFalse(bob.can_send)

        with self.assertRaises(OfficeError) as conflict:
            c.api.switch_port("bob", "headless", {"port_type": "headless"}, "switch-key-002")
        self.assertEqual((conflict.exception.code, conflict.exception.status), ("swap_in_progress", 409))

    def test_hire_retire_verified_double_tap_and_restart(self):
        c = self.make()
        initial = set(self.o.agents)
        args = ("visitor", "codex", "openshell", "local", "hire-1")
        confirm = self.confirm()
        with self.assertRaises(OfficeError):
            c.hire(*args, revision=confirm["revision"])
        result = c.hire(*args, model="local-small", effort="high", **confirm)
        self.assertEqual(result.status, "verified")
        self.assertIsNone(c.hire(*args, **confirm))
        self.assertEqual(c.delivery().stream_id, result.stream_id)
        self.assertIn("visitor", c.snapshot().retirable)
        self.assertEqual(self.o.agents["visitor"]["effort"], "high")
        c.shutdown()
        c = self.make()
        self.assertIsNone(c.hire(*args, **self.confirm()))
        confirm = self.confirm()
        self.assertEqual(c.retire("visitor", "visitor", "retire", **confirm).status, "verified")
        self.assertIsNone(c.retire("visitor", "visitor", "retire", **confirm))
        self.assertEqual(set(self.o.agents), initial)
        self.assertEqual([(m, p) for m, p, k in self.o.writes], [("POST", "/agents"), ("DELETE", "/agents/visitor")])
        self.assertEqual(len({k for _, _, k in self.o.writes if k}), 2)

    def test_hire_inputs_fresh_grants_and_stale_roster(self):
        c = self.make()
        for i, values in enumerate((("all", "claude", "tmux", "local", None),
                                    ("123", "claude", "tmux", "local", None),
                                    ("visitor", "other", "headless", "local", None),
                                    ("visitor", "agy", "headless", "unknown", None),
                                    ("visitor", "agy", "headless", "local", "arbitrary"),
                                    ("visitor", "grok", "tmux", "local", "local-model"))):
            with self.assertRaises(OfficeError):
                c.hire(*values[:4], str(i), model=values[4], **self.confirm())
        self.o.add_live("other")
        with self.assertRaises(OfficeError):
            c.broadcast("changed roster", "stale", **self.confirm())
        self.o.grants.remove("providers")
        with self.assertRaises(OfficeError):
            c.hire("visitor", "agy", "headless", "local", "revoked", **self.confirm())
        self.assertFalse(self.o.writes)
        self.assertTrue(c.is_duplicate("revoked"))

    def test_retirement_safety_and_selected_target_stability(self):
        c = self.make()
        c.select("alice", "select")
        self.submit()
        for i, name in enumerate(("api", "host", "relay", "all", "unknown", "alice", "nova")):
            self.assertNotIn(name, c.snapshot().retirable)
            with self.assertRaises(OfficeError):
                c.retire(name, name, str(i), **self.confirm())
        for wrong in ("BOB", "bob ", "alice", ""):
            with self.assertRaises(OfficeError):
                c.retire("bob", wrong, "wrong", **self.confirm())
        self.o.faults.append("403")
        with self.assertRaises(OfficeError) as err:
            c.retire("bob", "bob", "denied", **self.confirm())
        self.assertEqual(err.exception.status, 403)
        self.assertEqual(c.snapshot().selected_agent, "alice")
        self.assertIn("bob", self.o.agents)
        self.assertEqual(sum(m == "DELETE" for m, _, _ in self.o.writes), 1)

    def test_pending_ticket_id_priority_status_and_readback(self):
        c = self.make()
        result = c.add_ticket("alice", "Title", "Secret description", "ticket", priority=" urgent now ",
                              **self.confirm())
        self.assertEqual(result.status, "queued")
        self.assertFalse(c.board())
        self.o.materialize_tickets()
        ticket, = c.board("alice")
        self.assertEqual((ticket.id, ticket.state, ticket.priority), (result.ticket_id, "todo", "urgent now"))
        self.assertNotIn("Secret description", c.store.path.read_text())
        self.assertIsNone(c.add_ticket("alice", "Title", "Secret description", "ticket", **self.confirm()))
        with self.assertRaises(OfficeError):
            c.add_ticket("alice", "x", "y", "bad", priority="a\nb", **self.confirm())
        from concurrent.futures import ThreadPoolExecutor
        with ThreadPoolExecutor(1) as pool:
            submitted = pool.submit(c.add_ticket, "bob", "Second", "Second", "ticket2", **self.confirm())
            self.wait(lambda: self.o.pending_tickets)
            self.o.materialize_tickets()
            result = submitted.result()
        self.assertEqual(result.status, "verified")
        self.assertIsNone(c.board("bob")[0].priority)
        self.assertEqual(len(c.board()), 2)
        self.assertTrue(all(k for _, _, k in self.o.writes))

    def test_broadcast_partial_and_dead_letter_metadata_only(self):
        c = self.make()
        confirm = self.confirm()
        with self.assertRaises(OfficeError):
            c.broadcast("ignored", "all")
        result = c.broadcast("broadcast contents", "all", **confirm)
        self.assertIsNone(c.broadcast("broadcast contents", "all", **confirm))
        delivery = c.delivery()
        self.assertEqual((delivery.stream_id, delivery.state), (result.stream_id, "partial"))
        self.assertIn(("host", "dead"), delivery.locations)
        self.o.dead_letters["host"][0].update(error="secret", preview="secret", text="secret")
        item, = c.dead("host")
        self.assertEqual(item.stream_id, result.stream_id)
        self.assertNotIn("secret", repr(item))
        self.assertNotIn("broadcast contents", c.store.path.read_text())
        self.assertEqual(len(self.o.writes), 1)
        self.assertTrue(self.o.writes[0][2])

    def test_lost_control_admissions_never_replay(self):
        c = self.make()
        for i, action in enumerate((
            lambda: c.hire("guest", "claude", "tmux", "local", "hire", **self.confirm()),
            lambda: c.retire("bob", "bob", "retire", **self.confirm()),
            lambda: c.add_ticket("alice", "a", "b", "add", **self.confirm()),
            lambda: c.broadcast("test", "all", **self.confirm()),
            lambda: c.set_paused("alice", True, "pause", **self.confirm()),
        )):
            c.snapshot(refresh=True)
            self.o.faults.append("lost_202")
            with self.assertRaises(OfficeError) as raised:
                action()
            self.assertEqual(raised.exception.code, "uncertain")
            self.assertIsNone(action())
            self.assertEqual(len(self.o.writes), i+1)
        self.assertEqual(len(self.o.pending_tickets), 1)
        self.assertEqual(len({k for _, _, k in self.o.writes if k}), 5)

    def test_reservation_409_distinct_from_ticket_conflict(self):
        c = self.make()
        self.o.faults.extend(["409", "409"])
        with self.assertRaises(OfficeError) as err:
            c.broadcast("x", "1", **self.confirm())
        self.assertEqual(err.exception.code, "uncertain")
        with self.assertRaises(OfficeError) as err:
            c.add_ticket("bob", "one", "two", "2", **self.confirm())
        self.assertEqual(err.exception.code, "conflict")
        self.assertFalse(self.o.pending_tickets)
        self.assertEqual(len(self.o.writes), 2)

    def test_context_scoping_rotation_and_restart(self):
        c = self.make()
        c.select("nova", "1")
        e = self.submit()
        context = self.o.posts[-1][2]["payload"]["context"]
        self.assertRegex(context, "^hui-[0-9a-f]{32}$")
        self.o.add_history("nova", context, "user", "private history")
        self.o.add_history("nova", "other", "user", "do not show")
        self.o.reply("nova", "answered", e.stream_id)
        self.event("reply", e.turn_id)
        self.assertEqual([x.content for x in c.history("nova")], ["private history"])
        c.shutdown()
        c = self.make()
        self.assertEqual(c.history("nova")[0].content, "private history")
        self.assertFalse(self.make(chat="24").history("nova"))
        self.c = c
        with self.assertRaises(OfficeError):
            c.new_session("alice", "tmux", **self.confirm())
        c.new_session("nova", "rotate", **self.confirm())
        self.assertFalse(c.history("nova"))
        self.assertEqual(c.snapshot().selected_agent, "nova")
        self.assertNotIn("private", c.store.path.read_text())
        self.assertFalse(any(m == "DELETE" or p.endswith("/contexts") for m, p in self.o.calls))

    def test_live_turn_is_stream_bound_and_only_mailbox_answers(self):
        c = self.make()
        self.o.faults.append("run_410")
        e = self.submit("box")
        with self.assertRaises(OfficeError):
            c.send("overlap", "2", 101, agent="alice")
        self.assertFalse(c.dismiss(e.turn_id))
        self.o.run("box", "b"*32, "run.cancelled", 1)
        self.o.run("box", e.stream_id, "tool.started", 1, tool="Read", args="hidden")
        self.o.run("box", e.stream_id, "tool.started", 1, tool="Duplicate")
        self.o.run("box", e.stream_id, "assistant.delta", 2, text="hidden")
        self.o.run("box", e.stream_id, "run.completed", 3, response="hidden")
        self.assertEqual(self.event("activity", e.turn_id).tool, "Read")
        self.wait(lambda: not c.snapshot().can_cancel)
        self.assertEqual(sum(x.kind == "activity" for x in self.events), 1)
        self.assertEqual(c.snapshot().active_turn_id, e.turn_id)
        self.o.reply("box", "real final", e.stream_id)
        self.assertEqual(self.event("reply", e.turn_id).text, "real final")
        self.assertNotIn("hidden", repr(self.events))
        self.assertIn(("GET", f"/agents/box/runs/stream?stream_id={e.stream_id}"), self.o.calls)

    def test_stop_frozen_target_activity_off_and_cancel_race(self):
        c = self.make()
        c.set_activity(False, "off")
        e = self.submit()
        c.select("box", "pick")
        self.assertFalse(c.cancel("foreign", "ignore"))
        self.assertTrue(c.cancel(e.turn_id, "stop"))
        self.assertFalse(c.cancel(e.turn_id, "stop2"))
        self.wait(lambda: len(self.o.writes) == 2)
        method, path, key = self.o.writes[-1]
        self.assertEqual((method, path), ("POST", f"/agents/nova/runs/{e.stream_id}/cancel"))
        self.assertTrue(key)
        self.assertEqual(c.snapshot().active_turn_id, e.turn_id)
        self.o.run("nova", e.stream_id, "run.cancelled", 1, run_id="unknown")
        self.assertEqual(self.event("ended", e.turn_id).code, "cancelled")
        e = self.submit(key="new")
        self.assertTrue(c.cancel(e.turn_id, "stop3"))
        self.o.reply("nova", "completed first", e.stream_id)
        self.assertEqual(self.event("reply", e.turn_id).text, "completed first")
        self.assertIsNone(c.snapshot().active_turn_id)

    def test_stop_before_send_and_removed_cancel_grant(self):
        ready, release = threading.Event(), threading.Event()
        self.addCleanup(release.set)
        def before(_):
            ready.set()
            release.wait(2)
        c = self.make(before_submit=before)
        tid = c.send("stop", "1", 1, agent="nova")
        self.assertTrue(ready.wait(1))
        self.assertTrue(c.cancel(tid, "stop"))
        release.set()
        self.assertEqual(self.event("ended", tid).code, "cancelled")
        self.assertFalse(self.o.writes)
        e = self.submit()
        self.o.target_grants["headless"].remove("cancel")
        self.assertTrue(c.cancel(e.turn_id, "stop2"))
        self.event("message", e.turn_id)
        self.assertEqual(len(self.o.writes), 1)

    def test_live_completion_without_reply_and_terminal_failure(self):
        c = self.make()
        e = self.submit()
        self.o.run("nova", e.stream_id, "run.failed", 1, error="never render")
        self.assertEqual(self.event("ended", e.turn_id).code, "failed")
        e = self.submit(key="2")
        self.o.run("nova", e.stream_id, "run.completed", 1)
        self.assertEqual(self.event("ended", e.turn_id).code, "reply_unavailable")
        self.o.reply("nova", "late", e.stream_id)
        self.assertEqual(self.event("message", e.turn_id).text, "late")

    def test_run_resume_and_expired_cursor_reconcile_same_stream(self):
        c = self.make()
        e = self.submit()
        self.o.run("nova", e.stream_id, "tool.started", 1, tool="Read")
        self.event("activity", e.turn_id)
        self.o.faults.extend(["run_drop", "run_410"])
        self.wait(lambda: ("GET", "/deliveries/" + e.stream_id) in self.o.calls)
        path = "/agents/nova/runs/stream"
        self.wait(lambda: len([r for r in self.o.stream_requests if r[0] == path]) >= 3)
        requests = [r[2] for r in self.o.stream_requests if r[0] == path]
        self.assertEqual(requests[:3], [None, "1-0", None])
        self.assertIn(("GET", "/agents/nova"), self.o.calls)
        self.o.run("nova", e.stream_id, "tool.started", 2, tool="Write")
        self.wait(lambda: len([x for x in self.events if x.kind == "activity"]) >= 2)
        self.assertEqual([x.tool for x in self.events if x.kind == "activity"], ["Read", "Write"])
        self.assertEqual(len(self.o.writes), 1)
        self.assertEqual(c.snapshot().active_turn_id, e.turn_id)

    def test_migrate_private_checkpoint_and_reject_unsafe_context(self):
        c = self.make()
        c.select("alice", "older")
        c.shutdown()
        path = c.store.path
        saved = json.loads(path.read_text())
        for field in ("control", "contexts"):
            del saved[field]
        saved["version"] = 1
        path.write_text(json.dumps(saved))
        c = self.make()
        self.assertEqual(c.snapshot().selected_agent, "alice")
        self.assertTrue(c.is_duplicate("older"))
        c.shutdown()
        state = json.loads(path.read_text())
        state["contexts"]["nova"] = "../someone"
        path.write_text(json.dumps(state))
        with self.assertRaises(OfficeError):
            self.make()

    def test_rejection_preserves_delivery_and_duplicate_control_does_no_io(self):
        c = self.make()
        first = c.broadcast("first", "a", **self.confirm())
        self.o.faults.append("403")
        with self.assertRaises(OfficeError):
            c.broadcast("second", "b", **self.confirm())
        self.assertEqual(c.delivery().stream_id, first.stream_id)
        self.assertIsNone(c.broadcast("second", "b", **self.confirm()))
        self.assertEqual(len(self.o.writes), 2)

    def test_lead_landing_and_retirement_exclusion_survive_user_selection(self):
        self.o.lead = "bob"
        c = self.make()
        self.assertEqual(c.snapshot().selected_agent, "bob")
        self.assertEqual(c.snapshot().lead, "bob")
        c.select("alice", "switch")
        self.assertNotIn("bob", c.snapshot().retirable)
        with self.assertRaises(OfficeError):
            c.retire("bob", "bob", "attempt", **self.confirm())
        self.assertFalse(self.o.writes)
        c.shutdown()
        self.assertEqual(self.make().snapshot().selected_agent, "alice")

    def test_dedicated_mailbox_requires_enrollment_and_verifies_destination(self):
        api = Adapter(self.o.url, self.o.token, participant="telegram")
        with self.assertRaises(OfficeError):
            api.discover()
        self.o.agents["telegram"] = dict(self.o.agents["api"], agent="telegram")
        c = Controller(api, chat_id="42", bot_id="9", state_dir=self.root, emit=self.events.append)
        self.addCleanup(c.shutdown)
        c.start()
        tid = c.send("hello", "send", 42, agent="alice")
        accepted = self.event("accepted", tid)
        self.assertEqual(self.o.posts[-1][2]["as"], "telegram")
        for destination in ("api", "telegram"):
            self.o.publish("/agents/telegram/messages", kind="Message", stream_id=("a" if destination == "api" else "b")*32,
                           l2={"source": "alice", "destination": destination}, payload={"text": destination},
                           in_reply_to=accepted.stream_id)
        c.wake.set()
        self.assertEqual(self.event("reply", tid).text, "telegram")

    def test_device_policy_even_if_discovery_includes_operator_grants(self):
        operator = self.make()
        operator.select("alice", "operator-selection")
        operator.shutdown()
        self.o.role = "device"
        self.o.kinds = ["Message", "AddTicket", "Attachment", "PauseAgent", "ResumeAgent"]
        with self.assertRaises(OfficeError):
            Adapter(self.o.url, self.o.token, participant="telegram").discover()
        c = self.make()
        snap = c.snapshot()
        self.assertEqual(snap.role, "device")
        self.assertNotEqual(c.store.path, operator.store.path)
        self.assertIsNone(snap.selected_agent)
        self.assertFalse(snap.accounts or snap.retirable or snap.can_broadcast)
        self.assertFalse(any(a.accounts for a in snap.agents))
        self.assertTrue(all(a.can_send for a in snap.agents))
        self.assertFalse(snap.office_grants & {"agents_admin", "coops", "providers", "broadcast"})
        for operation in (c.providers, lambda: c.dead("host"), lambda: c.broadcast("test", "id", **self.confirm())):
            with self.assertRaises(OfficeError):
                operation()
        self.assertFalse(self.o.writes)

    def test_attachments_closed_schema_no_retry_and_paused_tmux_queueing(self):
        import base64
        from h_ui.office.models import Attachment

        c = self.make()
        self.assertTrue(all(a.can_attach for a in c.snapshot().agents))

        # 1. Valid inbound attachment -> 202 admission, closed schema, no raw data in repr.
        payload_bytes = b"SECRET_ATTACHMENT_BYTES_12345"
        tid = c.send_attachment("notes.txt", "text/plain", payload_bytes, "att-1", 201, caption="Check this", agent="alice")
        acc = self.event("accepted", tid)
        self.assertEqual(acc.agent, "alice")
        name, key, body = self.o.posts[-1]
        self.assertEqual(name, "alice")
        self.assertEqual(body["kind"], "Attachment")
        self.assertEqual(set(body["payload"]), {"filename", "mime_type", "content_base64", "caption"})
        self.assertEqual(base64.b64decode(body["payload"]["content_base64"]), payload_bytes)
        self.assertNotIn("SECRET_ATTACHMENT_BYTES_12345", c.store.path.read_text())

        # 2. Invalid inbound filename / MIME / empty / oversize rejected locally with zero POSTs.
        posts_before = len(self.o.posts)
        for bad in (
            ("../etc/passwd", "text/plain", b"x"),
            ("bad\nname.txt", "text/plain", b"x"),
            ("ok.txt", "bad mime", b"x"),
            ("ok.txt", "text/plain", b""),
        ):
            with self.assertRaises(OfficeError):
                c.send_attachment(*bad, "bad-" + bad[0], 202, agent="alice")
        self.assertEqual(len(self.o.posts), posts_before)

        # 3. Lost 202 on attachment send -> uncertain with can_retry=False (never cached or retried).
        self.o.faults.append("lost_202")
        tid_lost = c.send_attachment("lost.bin", "application/octet-stream", b"abc", "att-lost", 203, agent="alice")
        unc = self.event("uncertain", tid_lost)
        self.assertFalse(unc.can_retry)
        self.assertFalse(c.retry(tid_lost, "att-retry"))
        self.assertEqual(len(self.o.posts), posts_before + 1)

        # 4. Outbound valid & invalid Attachment envelopes in mailbox.
        self.o.send_attachment_reply("alice", "out.txt", "text/plain", payload_bytes, caption="Output", in_reply_to=acc.stream_id)
        att_ev = self.wait(lambda: next((e for e in self.events if e.kind == "attachment"), None))
        self.assertIsInstance(att_ev.attachment, Attachment)
        self.assertEqual((att_ev.attachment.filename, att_ev.attachment.mime_type, att_ev.attachment.data),
                         ("out.txt", "text/plain", payload_bytes))
        self.assertNotIn("SECRET_ATTACHMENT_BYTES_12345", repr(att_ev))
        self.assertNotIn("SECRET_ATTACHMENT_BYTES_12345", repr(att_ev.attachment))

        # Invalid outbound attachment (extra field) -> attachment_rejected event, never silently dropped.
        self.o.send_attachment_reply(
            "alice", "bad.txt", "text/plain", b"x",
            raw_payload={"filename": "bad.txt", "mime_type": "text/plain", "content_base64": "eA==", "extra": 1},
        )
        rej_ev = self.wait(lambda: next((e for e in self.events if e.kind == "attachment_rejected"), None))
        self.assertIn("refused", rej_ev.text)

        # 5. Paused tmux queues with accepted(code="paused"), while paused headless is still refused.
        self.o.agents["alice"]["paused"] = True
        self.o.agents["nova"]["paused"] = True
        c.snapshot(refresh=True)
        tid_p = c.send("queued while paused", "paused-tmux-1", 204, agent="alice")
        acc_p = self.event("accepted", tid_p)
        self.assertEqual(acc_p.code, "paused")
        self.assertEqual(c.delivery(tid_p).state, "queued")
        with self.assertRaises(OfficeError):
            c.send("blocked on paused headless", "paused-live-1", 205, agent="nova")

    def test_invalid_unicode_attachment_does_not_interrupt_mailbox(self):
        from h_ui.office.contract import parse_attachment_payload

        payload = dict(filename="file.txt", mime_type="text/plain", content_base64="YQ==")
        for field in ("filename", "caption"):
            attachment, reason = parse_attachment_payload({**payload, field: "\ud800"})
            self.assertIsNone(attachment)
            self.assertEqual(reason, "invalid " + field)

    def test_attachment_without_target_is_denied(self):
        c = self.make()
        for name in (None, "removed"):
            with self.assertRaises(OfficeError):
                c.send_attachment("doc.txt", "text/plain", b"x", "upload", 1, agent=name)
        self.assertFalse(self.o.posts)

    def test_mailbox_splits_large_pages_at_same_cursor(self):
        api = Adapter(self.o.url, self.o.token)
        api.mailbox_page_bytes = 2048
        self.o.reply("alice", "previous")
        for name in ("one", "two"):
            self.o.send_attachment_reply("alice", name, "text/plain", b"x" * 1000)
        self.o.reply("alice", "next")
        items = list(api.pages(api.mailbox, "1-0"))
        self.assertEqual([x["cursor"] for x in items], ["2-0", "3-0", "4-0"])
        self.assertIn(("GET", api.mailbox + "?limit=1&after=1-0"), self.o.calls)
