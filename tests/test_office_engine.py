"""Loopback HTTP/SSE contract tests. Never use ambient service configuration."""
import json
import os
from pathlib import Path
import tempfile
import threading
import time
import unittest

from h_ui.office import Adapter, Controller, OfficeError, contract
from tools.office_fixture import FakeOffice


class OfficeEngine(unittest.TestCase):
    def setUp(self):
        self.o = FakeOffice()
        self.addCleanup(self.o.close)
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.events = []

    def make(self, **kw):
        self.c = Controller(Adapter(self.o.url, self.o.token), chat_id="55", bot_id="9",
                            state_dir=self.root, emit=self.events.append, **kw)
        self.addCleanup(self.c.shutdown)
        self.c.start()
        return self.c

    def wait(self, read, timeout=4):
        until = time.monotonic() + timeout
        while time.monotonic() < until:
            if value := read():
                return value
            time.sleep(.01)
        self.fail(f"Timed out. Events: {[(e.kind, e.code) for e in self.events]}")

    def event(self, kind, turn=None):
        return self.wait(lambda: next((e for e in self.events
                                      if e.kind == kind and (not turn or e.turn_id == turn)), None))

    def submit(self):
        turn = self.c.send("hello", "u1", 10, agent="alice")
        return self.event("accepted", turn)

    def test_fifo_supersession_and_late_attribution(self):
        gate = threading.Event()
        c = self.make(before_submit=lambda _: gate.wait(2))
        c.select("alice", "sel")
        one = c.send("first", "1", 11)
        two = c.send("second", "2", 12, agent="bob")
        self.assertEqual(self.event("ended", one).code, "superseded")
        self.assertEqual(self.o.posts, [])
        gate.set()
        sid1 = self.event("accepted", one).stream_id
        sid2 = self.event("accepted", two).stream_id
        self.assertEqual([x[0] for x in self.o.posts], ["alice", "bob"])
        self.assertNotEqual(self.o.posts[0][1], self.o.posts[1][1])
        self.assertEqual(c.snapshot().selected_agent, "alice")
        self.o.reply("alice", "late", sid1)
        self.assertEqual(self.event("message", one).prompt_ref, 11)
        self.assertEqual(c.snapshot().active_turn_id, two)
        self.o.reply("bob", "current", sid2)
        self.assertEqual(self.event("reply", two).prompt_ref, 12)
        self.assertIsNone(c.snapshot().active_turn_id)

    def test_early_reply_bound_before_delivery(self):
        self.o.faults.append("early_reply")
        self.make()
        event = self.submit()
        self.assertEqual(self.event("reply", event.turn_id).text, "early")
        self.assertEqual([e.kind for e in self.events if e.turn_id], ["thinking", "accepted", "reply"])

    def test_mailbox_only_full_first_reply_then_standalone(self):
        self.make()
        e = self.submit()
        self.o.reply("alice", "feed-only", e.stream_id, feed_only=True)
        self.o.publish("/agents/api/messages", kind="Message", stream_id="a"*32,
                       l2={"source": "alice", "destination": "bob"},
                       payload={"text": "elsewhere"}, in_reply_to=e.stream_id)
        self.o.reply("bob", "wrong sender", e.stream_id)
        self.o.reply("alice", "standalone")
        self.wait(lambda: len([x for x in self.events if x.kind == "message"]) == 2)
        self.assertTrue(self.c.snapshot().active_turn_id)
        text = "🙂" * 17000
        sid = self.o.reply("alice", text, e.stream_id)
        self.assertEqual(self.event("reply").text, text)
        self.o.reply("alice", text, e.stream_id, stream_id=sid)
        self.o.reply("alice", "later", e.stream_id)
        self.assertEqual(self.event("message", e.turn_id).text, "later")
        self.assertEqual([x.text for x in self.events if x.kind == "message"],
                         ["wrong sender", "standalone", "later"])

    def test_single_explicit_recovery_after_lost_202(self):
        self.o.faults.append("lost_202")
        c = self.make()
        t = c.send("exact", "u", 1, agent="alice")
        self.assertTrue(self.event("uncertain", t).can_retry)
        self.assertIsNone(c.send("exact", "u", 1, agent="alice"))
        self.assertEqual(len(self.o.posts), 1)
        self.assertFalse(any(e.kind == "accepted" for e in self.events))
        self.assertTrue(c.retry(t, "tap"))
        self.assertFalse(c.retry(t, "again"))
        self.event("accepted", t)
        self.assertEqual(self.o.posts[0], self.o.posts[1])
        self.assertEqual(len(self.o.admissions), 1)
        self.assertEqual(c.delivery(t).state, "delivered")

    def test_conflict_after_lost_response_stops_recovery(self):
        self.o.faults.extend(["lost_202", "409"])
        c = self.make()
        t = c.send("prompt", "u", 1, agent="alice")
        self.event("uncertain")
        self.assertTrue(c.retry(t, "tap"))
        e = self.wait(lambda: next((x for x in self.events if x.code == "conflict"), None))
        self.assertEqual(e.kind, "uncertain")
        self.assertFalse(e.can_retry or c.retry(t, "another"))
        self.assertEqual(len(self.o.posts), 2)
        self.assertFalse(any(e.kind == "accepted" for e in self.events))

    def test_seed_to_empty_page_restart_catch_up_and_private_state(self):
        for i in range(203):
            self.o.reply("alice", "old")
        self.o.alert("alice")
        c = self.make()
        c.select("alice", "s")
        c.set_activity(False, "a")
        e = self.submit()
        c.shutdown()
        self.assertFalse(any(x.kind in ("alert", "message") for x in self.events))
        path, = self.root.glob("*.json")
        self.assertEqual(path.stat().st_mode & 0o777, 0o600)
        self.assertNotIn("hello", path.read_text())
        self.assertFalse(self.o.token in path.read_text())
        self.o.reply("alice", "catch up", e.stream_id)
        self.o.alert("bob")
        c = self.make()
        self.assertEqual(c.snapshot().selected_agent, "alice")
        self.assertFalse(c.snapshot().activity_enabled)
        self.assertTrue(c.is_duplicate("u1"))
        self.assertIsNone(c.send("hello", "u1", 10))
        self.assertEqual(self.event("message").prompt_ref, 10)
        self.assertEqual(self.event("alert").alert.agent, "bob")
        self.assertEqual(len(self.o.posts), 1)

    def test_checkpoint_invalid_or_unsafe_fails_closed(self):
        self.make().shutdown()
        path, = self.root.glob("*.json")
        os.chmod(path, 0o644)
        with self.assertRaises(OfficeError):
            self.make()
        os.chmod(path, 0o600)
        path.write_text("{}")
        with self.assertRaises(OfficeError):
            self.make()
        path.unlink()
        path.symlink_to(self.root / "other")
        with self.assertRaises(OfficeError):
            self.make()

    def test_disconnect_resume_then_stale_snapshot_and_delivery(self):
        c = self.make()
        e = self.submit()
        self.o.presence("alice", "working")
        self.wait(lambda: c.snapshot().agents[0].presence == "working")
        self.o.disconnect()
        self.wait(lambda: ("/events/stream", "1-0") in self.o.streams)
        self.o.disconnect(stale=True)
        aid = self.o.alert("alice")
        self.o.alert("alice", alert_id=aid)
        self.wait(lambda: any(x.code == "resync" for x in self.events))
        self.wait(lambda: ("/events/stream", "3-0") in self.o.streams)
        self.assertIn(("GET", "/agents/alice"), self.o.calls)
        self.assertIn(("GET", "/deliveries/" + e.stream_id), self.o.calls)
        self.assertEqual(self.event("alert").alert.alert_id, aid)
        self.assertEqual(len(c.alerts()), 1)
        self.o.reply("alice", "ok", e.stream_id)
        self.event("reply")
        self.assertEqual(len([x for x in self.events if x.kind == "alert"]), 1)
        self.assertEqual(len(self.o.posts), 1)

    def test_tool_names_only_and_close_on_toggle_dismiss_and_shutdown(self):
        self.o.activity("alice", "Historical")
        c = self.make()
        e = self.submit()
        self.o.activity("alice", "cat /sensitive")
        self.o.activity("alice", "Read")
        a = self.event("activity")
        self.assertEqual((a.tool, a.text), ("Read", ""))
        self.assertNotIn("DO_NOT_RENDER", repr(a))
        path = "/agents/alice/activity"
        c.set_activity(False, "off")
        self.wait(lambda: self.o.active_streams.get(path) == 0)
        c.set_activity(True, "on")
        self.wait(lambda: self.o.active_streams.get(path) == 1)
        self.assertFalse(c.dismiss("another"))
        self.assertTrue(c.dismiss(e.turn_id))
        self.assertEqual(self.event("ended").code, "dismissed")
        self.o.reply("alice", "after dismiss", e.stream_id)
        self.event("message", e.turn_id)
        start = time.monotonic()
        c.shutdown()
        self.assertLess(time.monotonic() - start, 1)
        self.assertFalse(c.threads)

    def test_timeout_checks_custody_and_never_completes_from_delivery(self):
        self.make(timeout_s=.08)
        e = self.submit()
        self.assertEqual(self.c.delivery().state, "delivered")
        self.assertIn("delivered", self.event("ended").text)
        self.o.reply("alice", "after timeout", e.stream_id)
        self.assertEqual(self.event("message").prompt_ref, 10)
        self.assertFalse(any(x.kind == "reply" for x in self.events))

    def test_pause_resume_confirm_revision_grant_and_duplicate(self):
        c = self.make()
        self.assertEqual(c.usage().total_usd, 1.25)
        rev = c.snapshot().revision
        with self.assertRaises(OfficeError):
            c.set_paused("alice", True, "1")
        with self.assertRaises(OfficeError):
            c.set_paused("alice", True, "1", confirmed=True, revision=rev-1)
        self.assertFalse(self.o.posts)
        self.assertTrue(c.set_paused("alice", True, "1", confirmed=True, revision=rev))
        self.assertIsNone(c.set_paused("alice", True, "1", confirmed=True, revision=rev))
        self.assertTrue(c.snapshot().agents[0].paused)
        c.set_paused("alice", False, "2", confirmed=True, revision=c.snapshot().revision)
        self.o.grants.remove("agents_admin")
        with self.assertRaises(OfficeError):
            c.set_paused("bob", True, "3", confirmed=True)
        self.assertEqual([(name, body) for name, _, body in self.o.posts],
                         [("host", {"kind": kind, "payload": {"agent": "alice"}})
                          for kind in ("PauseAgent", "ResumeAgent")])

    def test_missing_grants_is_read_only_for_chat(self):
        self.o.grants -= {"events_stream", "deliveries", "usage", "agents_admin", "alerts"}
        c = self.make()
        self.assertFalse(c.snapshot().agents[0].can_send)
        for action in (c.usage, c.alerts, c.delivery, lambda: c.send("x", "u", 1, agent="alice")):
            with self.assertRaises(OfficeError):
                action()
        self.assertFalse(self.o.posts or self.o.streams)

    def test_discovery_transient_and_permanent_failures(self):
        self.o.faults.append("503")
        with self.assertRaises(OfficeError) as err:
            self.make()
        self.assertTrue(err.exception.retryable)
        with self.assertRaises(OfficeError) as err:
            Adapter(self.o.url, "incorrect").discover(startup=True)
        self.assertFalse(err.exception.retryable)
        self.o.grants.remove("agents_read")
        with self.assertRaises(OfficeError):
            self.make()

    def test_contract_cursor_and_unicode_size_limits(self):
        for value in ("", "１２-0", "1", "9"*21+"-0", "18446744073709551616-0",
                      "18446744073709551615-18446744073709551615"):
            with self.assertRaises(OfficeError):
                contract.cursor(value)
        self.assertGreater(contract.cursor("10-0"), contract.cursor("9-8"))
        self.assertEqual(Adapter.encode({"text": "🙂"}, 24), json.dumps({"text": "🙂"}).encode())
        c = self.make()
        with self.assertRaises(OfficeError):
            c.send("🙂"*90000, "u", 1, agent="alice")
        self.assertFalse(self.o.posts)

    def test_delivery_failure_closes_wait_without_a_reply_or_retry(self):
        c = self.make(timeout_s=10)
        e = self.submit()
        self.o.deliveries[e.stream_id] = "failed"
        self.assertEqual(self.event("ended").code, "failed")
        self.assertIsNone(c.snapshot().active_turn_id)
        self.assertEqual(len(self.o.posts), 1)

    def test_isolated_host_runpy_launch_single_poller_and_sigterm(self):
        import subprocess
        import sys
        from tools.demo_telegram_fixed import LoopbackBotApiServer
        from tools.demo_telegram_office import DEMO_BOT_TOKEN

        bot = LoopbackBotApiServer(DEMO_BOT_TOKEN)
        self.addCleanup(bot.close)
        env = dict(HOME=str(self.root), TELEGRAM_BOT_TOKEN=DEMO_BOT_TOKEN,
                   TELEGRAM_API_BASE=bot.url, TELEGRAM_ALLOWED_CHAT_IDS="55",
                   BACKEND_TOKEN=self.o.token, BACKEND_URL=self.o.url.replace("127.0.0.1", "localhost"))
        cmd = [sys.executable, "-I", "-c",
               "import sys, runpy; sys.path.insert(0, sys.argv[1]); "
               "runpy.run_module('h_ui.surfaces.telegram_office', run_name='__main__')",
               str(Path(__file__).resolve().parents[1])]
        self.o.faults.append("503")
        with subprocess.Popen(cmd, cwd=self.root, env=env, stdout=subprocess.DEVNULL,
                              stderr=subprocess.DEVNULL) as child:
            try:
                bot.wait_for(lambda call: call[0] == "setMyCommands", timeout=5)
                second = subprocess.run(cmd, cwd=self.root, env=env, capture_output=True, timeout=4)
                self.assertEqual(second.returncode, 1)
                self.wait(lambda: self.o.active_streams.get("/events"))
                child.terminate()
                self.assertEqual(child.wait(timeout=4), 0)
            finally:
                if child.poll() is None:
                    child.kill()

    def test_snapshot_query_then_ordinary_resume_header_and_first_watermark(self):
        self.o.presence("alice", "working")
        self.make()
        self.wait(lambda: ("/events/stream", "1-0", None) in self.o.stream_requests)
        self.o.presence("alice", "idle")
        self.wait(lambda: self.c.snapshot().agents[0].presence == "idle")
        self.o.disconnect()
        self.wait(lambda: ("/events/stream", None, "2-0") in self.o.stream_requests)
        # Later agent and alert snapshots have newer watermarks, across pages.
        # Neither must displace the one sampled before the first roster read.
        def advance(office):
            for _ in range(101):
                office.alert("bob")
        self.o.on_resync = advance
        self.o.disconnect(stale=True)
        self.wait(lambda: ("/events/stream", "2-0", None) in self.o.stream_requests)
        self.wait(lambda: len([e for e in self.events if e.kind == "alert"]) == 101)
        self.assertIn(("GET", "/messages?limit=100"), self.o.calls)
        self.assertIn(("GET", "/alerts?limit=100&after=100-0"), self.o.calls)
        self.assertFalse(any(q and h for _, q, h in self.o.stream_requests))

    def test_null_first_watermark_on_nonempty_stream_clears_stale_cursor(self):
        self.o.presence("alice", "working")
        self.make()
        e = self.submit()
        self.o.null_watermark = True
        def unreadable(office):
            office.null_watermark = False  # Later snapshots are readable.
            office.alert("bob")
            # Latest snapshot is newer than the last retained presence event.
            office.agents["alice"]["presence"]["state"] = "idle"
        self.o.on_resync = unreadable
        self.o.disconnect(stale=True)
        self.wait(lambda: ("/events/stream", None, None) in self.o.stream_requests)
        self.wait(lambda: self.c.data["events"] == "2-0")
        self.wait(lambda: self.c.snapshot().agents[0].presence == "idle")
        self.assertEqual(len([v for v in self.events if v.kind == "alert"]), 1)
        self.assertIn(("GET", "/agents/alice"), self.o.calls)
        self.assertEqual(self.c.delivery(e.turn_id).state, "delivered")
        self.assertEqual(len(self.o.posts), 1)

    def test_repeated_410_rebuilds_snapshot_and_empty_cursor_is_omitted(self):
        self.make()
        self.wait(lambda: self.o.active_streams.get("/events"))
        self.assertEqual(self.o.stream_requests[0], ("/events/stream", None, None))
        self.o.presence("bob", "working")
        self.wait(lambda: self.c.data["events"] == "1-0")
        with self.o.condition:
            self.o.disconnect(stale=True)
            self.o.faults.append("410")
        self.wait(lambda: self.o.stream_requests.count(("/events/stream", "1-0", None)) == 2)
        self.assertEqual(len([v for v in self.events if v.code == "resync"]), 2)

    def test_legacy_same_timestamp_alerts_and_new_shared_id(self):
        self.make()
        self.o.alert("alice", legacy=True)
        self.o.alert("alice", legacy=True)
        aid = self.o.alert("alice")
        self.o.alert("alice", alert_id=aid)
        self.wait(lambda: self.c.data["alerts"] == "4-0")
        self.assertEqual([x.alert_id for x in self.c.alerts()], [None, None, aid])
        self.assertEqual([x.alert.alert_id for x in self.events if x.kind == "alert"], [None, None, aid])
        self.assertEqual(self.o.frames["/events"][-1]["alert_id"], aid)
        frames = self.c.api.stream("/alerts/stream", "2-0")
        try:
            kind, row = next(frames)
            self.assertEqual((kind, row["alert_id"]), ("alert", aid))
        finally:
            frames.close()

    def test_pending_and_unknown_outcome_reservations_cannot_be_retried_twice(self):
        c = self.make()
        for index, fault in enumerate(("in_progress", "unknown_outcome")):
            self.o.faults.append(fault)
            turn = c.send("prompt", fault, index + 10, agent="alice")
            self.assertTrue(self.event("uncertain", turn).can_retry)
            self.assertTrue(c.retry(turn, "retry-" + fault))
            conflict = self.wait(lambda: next((e for e in self.events
                                              if e.turn_id == turn and e.code == "conflict"), None))
            self.assertEqual(conflict.kind, "uncertain")
            self.assertFalse(conflict.can_retry or c.retry(turn, "again"))
            self.assertEqual(self.o.posts[-1], self.o.posts[-2])
        self.assertEqual(len(self.o.posts), 4)
        self.assertFalse(self.o.admissions)
        self.assertFalse(any(e.kind == "accepted" for e in self.events))

    def test_canonical_replay_key_scope_and_released_rejection(self):
        api = Adapter(self.o.url, self.o.token)
        key = "a" * 32
        self.o.faults.append("refused")
        body = b'{"text":"hey"}'
        with self.assertRaises(OfficeError) as err:
            api.submit("alice", body, key)
        self.assertEqual(err.exception.status, 422)
        self.assertNotIn(key, self.o.reserved)
        admitted = api.submit("alice", body, key)
        self.assertEqual(api.submit("alice", b'{"payload":{"text":"hey"}, "kind":"Message"}', key), admitted)
        for target, raw in (("bob", body), ("alice", b'{"text":"different"}')):
            with self.assertRaises(OfficeError) as err:
                api.submit(target, raw, key)
            self.assertEqual(err.exception.status, 409)
        self.assertEqual(len(self.o.admissions), 1)
        self.assertNotIn("as", self.o.posts[0][2])
        self.assertEqual(api.participant, "api")

    def test_fixture_ticket_priority_and_materialization_window(self):
        api = Adapter(self.o.url, self.o.token)
        path = "/agents/alice/board"
        ticket = {"title": "A", "description": "B", "id": "c" * 32}
        def post(data):
            return api._json(path, raw=json.dumps(data).encode(), key="ignored")
        self.assertEqual(post(ticket)["status"], "queued")
        post(ticket)  # A queued ID is not yet materialized and cannot prevent duplicates.
        self.assertFalse(api._json(path)["todo"])
        post(dict(ticket, id="d"*32, priority=" custom level "))
        self.o.materialize_tickets()
        self.assertEqual([x["priority"] for x in api._json(path)["todo"]], [None, None, "custom level"])
        with self.assertRaises(OfficeError) as err:
            post(ticket)
        self.assertEqual(err.exception.status, 409)

    def test_operator_roster_and_deferred_write_shapes_on_fixture_only(self):
        import http.client
        api = Adapter(self.o.url, self.o.token)
        self.o.agents["alice"]["delivery_unverified"] = True
        roster = api.discover()
        self.assertEqual([a.name for a in roster.agents], ["alice", "bob"])
        self.assertTrue(roster.agents[0].delivery_unverified and roster.agents[0].can_send)
        self.assertEqual(set(api.agent("alice")["delivery_unverified"]), {"since", "stream_id"})
        self.assertTrue({"events_stream", "deliveries", "agents_admin", "board_write", "broadcast"}
                        <= roster.grants)
        # Exercise only localhost handler responses. No production client routes
        # are added for enrollment, retirement, tickets or broadcast.
        def request(method, path, body=None):
            conn = http.client.HTTPConnection(*self.o.server.server_address, timeout=2)
            try:
                conn.request(method, path, json.dumps(body) if body else None, headers={
                    "Authorization": "Bearer " + self.o.token, "Idempotency-Key": "same"})
                with conn.getresponse() as response:
                    return response.status, json.load(response)
            finally:
                conn.close()
        status, hired = request("POST", "/agents", {"name": "local-test"})
        self.assertEqual((status, hired["cli"], hired["port_type"]), (202, "claude", "headless"))
        self.assertEqual(request("POST", "/agents", {"name": "alice"})[0], 409)
        self.assertEqual(request("DELETE", "/agents/host")[0], 403)
        self.assertEqual(request("DELETE", "/agents/bob")[0], 202)
        sid, _ = api.submit("all", b'{"text":"local"}', "same")
        delivery = api.delivery(sid)
        self.assertEqual(delivery.state, "partial")
        self.assertIn(("host", "dead"), delivery.locations)
        self.assertNotIn("api", dict(delivery.locations))

    def test_activity_and_presence_shapes_have_no_invented_tool_states(self):
        self.o.presence("alice", "working")
        self.o.presence("alice", "working")
        self.assertEqual(len(self.o.frames["/events"]), 1)
        self.assertEqual(set(self.o.frames["/events"][0]),
                         {"event", "cursor", "agent", "state", "previous_state", "since", "last_activity", "ts"})
        self.o.activity("alice", kind="input")
        self.o.activity("alice", "Read")
        self.o.activity("alice", kind="output")
        api = Adapter(self.o.url, self.o.token)
        rows = list(api.pages("/agents/alice/activity"))
        self.assertEqual([r["kind"] for r in rows], ["input", "tool", "output"])
        fields = {"v", "agent", "ts", "kind", "cursor"}
        self.assertEqual([set(r) for r in rows], [fields, fields | {"tool"}, fields])

    def test_usage_preserves_rows_unpriced_flags_and_headless_token_counters(self):
        self.o.usage_report = {
            "rows": [
                {"agent": "alice", "cli": "claude", "model": "local-model",
                 "input": 12000, "cache_read": 4000, "cache_write": 0, "output": 3200,
                 "usd": None, "unpriced": True},
            ],
            "total_usd": 0.0,
            "by_agent": [
                {"agent": "alice", "usd": 0.0, "headless_runs": 0},
                {"agent": "bob", "usd": 0.0, "headless_runs": 2},
            ],
            "headless": [
                {"agent": "bob", "cli": "claude", "model": "local-model",
                 "runs": 2, "usage": {"input_tokens": 5000, "output_tokens": 1200},
                 "usage_is_incomplete": True},
            ],
        }
        c = self.make()
        usage = c.usage()
        self.assertEqual(usage.total_usd, 0.0)
        self.assertEqual(len(usage.rows), 1)
        self.assertEqual(usage.rows[0]["input"], 12000)
        self.assertEqual(usage.rows[0]["output"], 3200)
        self.assertTrue(usage.rows[0]["unpriced"])
        self.assertNotIn("model", usage.rows[0])
        self.assertEqual(usage.headless[0]["runs"], 2)
        self.assertEqual(usage.headless[0]["usage"], {"input_tokens": 5000, "output_tokens": 1200})
        self.assertTrue(usage.headless[0]["usage_is_incomplete"])
