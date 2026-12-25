"""Loopback HTTP/SSE integration with the pinned mesh protocol. No real office."""
from concurrent.futures import ThreadPoolExecutor
from contextlib import redirect_stderr, redirect_stdout
import io
import json
from pathlib import Path
import select
import secrets
import subprocess
import sys
import tempfile
import time
import unittest

from h_ui.surfaces.web.policy import Config
from h_ui.surfaces.web.server import Server
from tests.test_web_gateway import Browser, environment, frame, key, serve, until
from tools.web_office_fixture import FakeOffice

C = "/api/connections/office/"


def wait(predicate):
    for _ in range(200):
        if predicate():
            return
        time.sleep(.02)
    raise AssertionError("office condition did not settle")


class WebOffice(unittest.TestCase):
    def setUp(self):
        self.o = FakeOffice()
        self.addCleanup(self.o.close)
        self.o.add_live("eve")
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.start("alice")
        self.addCleanup(self.close)

    def start(self, lead=None):
        self.env = environment(self.tmp.name, self.o.url, self.o.token)
        if lead:
            self.env["H_UI_WEB_OFFICE_LEAD"] = lead
        self.ctx = serve(self.env)
        self.s = self.ctx.__enter__()
        self.b = Browser(self.env["H_UI_WEB_BIND"])
        self.b.login(self.env["H_UI_WEB_LAUNCH_TOKEN"])

    def close(self):
        if self.ctx:
            self.ctx.__exit__(None, None, None)
            self.ctx = None

    def snapshot(self):
        return self.b.call(C + "snapshot")

    def payload(self, **kw):
        return dict(revision=self.snapshot()["revision"], dedup_key=key(), **kw)

    def send(self, agent="eve", prompt="hello", status=202):
        return self.b.call(C + "send", self.payload(agent=agent, text=prompt), status=status)

    def change(self, action, route="admin", status=202, **fields):
        data = self.payload(action=action, confirmed=True, **fields)
        return self.b.call(C + route, data, status=status)

    def stream(self, after=None, headers=None):
        stream = self.b.open(C + "events?after=" + (after or self.snapshot()["cursor"]), headers=headers)
        self.assertEqual(stream.status, 200)
        self.addCleanup(stream.close)
        return stream

    def test_discovery_actions_and_browser_policy(self):
        self.assertEqual(self.b.call("/api/connections")["connections"],
                         [dict(id="office", kind="h-mesh", label=self.o.office)])
        snap = self.snapshot()
        self.assertEqual({a["name"] for a in snap["agents"]}, {"alice", "bob", "eve"})
        self.assertNotIn("private-account", str(snap))
        with self.b.open(C + "snapshot") as r:
            self.assertIn("frame-ancestors 'none'", r.headers["Content-Security-Policy"])
            self.assertEqual(r.headers["Cache-Control"], "no-store")
        for h in ({"Host": "invalid"}, {"Origin": "https://invalid"}, {"X-H-UI-CSRF": None}):
            self.b.call(C + "send", self.payload(text="hello", agent="eve"), headers=h, status=403)
        for path in ("providers", "accounts", "offices", "memory", "audit", "envelopes", "broadcast",
                     "terminal", "contexts", "agents", "cli"):
            self.b.call(C + path, {}, status=404)
        self.b.call("/api/connections/agent/snapshot", status=404)
        self.b.call(C + "send", self.payload(agent="bob", text="hello", kind="Command"), status=400)
        self.b.call(C + "ticket", method="DELETE", status=405)
        self.change("delete", "ticket", agent="bob", status=400)
        self.change("retitle", "ticket", agent="bob", status=400)
        for agent in ("all", "host", "api", "a/b", "eve?token=foo", "missing"):
            self.send(agent, status=403)
        self.assertFalse(self.o.writes)

    def test_office_attachment_upload_envelope_conversations_download_and_policy(self):
        snap = self.snapshot()
        self.assertTrue(self.s.connection.attachment_owner)
        self.assertIn("attachments", snap["actions"])
        eve = next(a for a in snap["agents"] if a["name"] == "eve")
        self.assertIn("attachments", eve["actions"])
        payload = b"office attachment bytes\x00\xff"
        with self.b.open(C + "attachments", payload, method="POST", headers={
            "Content-Type": "application/octet-stream",
            "X-H-UI-Filename": "office-file.bin",
        }) as upload:
            self.assertEqual(upload.status, 201)
            staged = json.loads(upload.read())
        self.assertEqual(staged["size_bytes"], len(payload))
        self.assertEqual(staged["direction"], "out")
        self.assertNotIn(payload.decode("latin1"), str(staged))
        office_spool = self.s.connection.attachment_refs[staged["attachment_id"]]["path"]
        self.assertEqual(self.s.connection.attachment_dir.stat().st_mode & 0o777, 0o700)
        self.assertEqual(office_spool.stat().st_mode & 0o777, 0o600)

        write = self.payload(agent="eve", attachment_id=staged["attachment_id"])
        accepted = self.b.call(C + "attachment", write, status=202)
        self.assertEqual(accepted["phase"], "admitted")
        self.assertEqual(len(self.o.attachment_posts), 1)
        dest, backend_key, filename, mime, sent_bytes, caption = self.o.attachment_posts[0]
        self.assertEqual((dest, filename, mime, sent_bytes, caption),
                         ("eve", "office-file.bin", "application/octet-stream", payload, None))
        self.assertRegex(backend_key, "^[a-f0-9]{32}$")
        self.assertEqual(self.b.call(C + "attachment", write, status=202), accepted)
        self.assertEqual(len(self.o.attachment_posts), 1)
        state = b"".join(path.read_bytes() for path in Path(self.tmp.name).rglob("*.json"))
        self.assertNotIn(payload, state)
        sent_page = self.b.call(C + "conversations?limit=25")
        sent_row = next(item for item in sent_page["messages"] if item["stream_id"] == accepted["stream_id"])
        self.assertEqual(sent_row["attachments"][0]["attachment_id"], staged["attachment_id"])
        self.assertEqual(sent_row["attachments"][0]["direction"], "in")
        self.assertEqual(self.b.call(C + "delivery?stream_id=" + accepted["stream_id"])["state"], "delivered")

        incoming = b"incoming office file"
        incoming_id = self.o.reply_attachment("bob", "reply.txt", incoming, "text/plain", "file caption")
        page = self.b.call(C + "conversations?limit=25&after=" + sent_page["next_cursor"])
        rows = list(page["messages"])
        next_cursor = page["next_cursor"]
        while not any(item["stream_id"] == incoming_id for item in rows):
            page = self.b.call(C + "conversations?limit=25&after=" + next_cursor)
            if not page["messages"]:
                break
            rows.extend(page["messages"])
            next_cursor = page["next_cursor"]
        row = next(item for item in rows if item["stream_id"] == incoming_id)
        self.assertEqual(row["text"], "file caption")
        self.assertEqual(row["attachments"][0]["filename"], "reply.txt")
        self.assertEqual(row["attachments"][0]["direction"], "out")
        self.assertNotIn("content_base64", str(row))
        alias = row["attachments"][0]["attachment_id"]
        with self.b.open(C + "attachments/" + alias) as response:
            self.assertEqual(response.status, 200)
            self.assertIn("attachment;", response.headers["Content-Disposition"])
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")
            self.assertEqual(response.headers["Cache-Control"], "no-store")
            self.assertIn("frame-ancestors 'none'", response.headers["Content-Security-Policy"])
            self.assertEqual(response.read(), incoming)
        with self.b.open(C + "attachments/" + alias, headers={"X-H-UI-CSRF": None}) as denied_download:
            self.assertEqual(denied_download.status, 403)
        with self.b.open(C + "attachments/" + staged["attachment_id"], method="DELETE",
                         headers={"X-H-UI-CSRF": None}) as denied_discard:
            self.assertEqual(denied_discard.status, 403)
        self.assertEqual(next(item for item in rows if item["stream_id"] == incoming_id)["attachments"][0]["attachment_id"], alias)

        bad_id = secrets.token_hex(16)
        self.o.publish("/messages", kind="Attachment", stream_id=bad_id, source="bob", destination="api",
                       ts="2026-12-21T00:00:00Z", payload={"filename": "bad.bin", "mime_type": "application/octet-stream",
                       "content_base64": "not-base64", "surprise": "must-not-project"})
        bad = self.b.call(C + "conversations?limit=100&after=" + page["next_cursor"])
        invalid = next(item for item in bad["messages"] if item["stream_id"] == bad_id)
        self.assertEqual(invalid["attachment_error"], "invalid_reply_file")
        self.assertNotIn("content_base64", str(invalid))
        self.assertNotIn("surprise", str(invalid))

        svg_id = self.o.reply_attachment("bob", "unsafe.svg", b"<svg></svg>", "image/svg+xml")
        svg_page = self.b.call(C + "conversations?limit=100&after=" + bad["next_cursor"])
        svg = next(item for item in svg_page["messages"] if item["stream_id"] == svg_id)
        with self.b.open(C + "attachments/" + svg["attachments"][0]["attachment_id"]) as response:
            self.assertEqual(response.headers.get_content_type(), "image/svg+xml")
            self.assertIn("attachment;", response.headers["Content-Disposition"])
            self.assertNotIn("inline", response.headers["Content-Disposition"].lower())
            self.assertEqual(response.headers["X-Content-Type-Options"], "nosniff")

        with self.b.open(C + "attachments", b"x", method="POST", headers={"X-H-UI-CSRF": None}) as no_csrf:
            self.assertEqual(no_csrf.status, 403)
        self.o.grants.remove("attachments")
        self.b.call(C + "attachments", b"x", method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": "blocked.bin",
        }, status=409)
        self.assertNotIn("attachments", self.snapshot()["actions"])

    def test_office_attachment_envelope_limit_unknown_admission_and_target_gate(self):
        snap = self.snapshot()
        eve = next(a for a in snap["agents"] if a["name"] == "eve")
        maximum = eve["attachment_max_bytes"]
        self.assertGreater(maximum, 600_000)
        payload = bytes(range(251)) * 2400
        self.assertLessEqual(len(payload), maximum)
        with self.b.open(C + "attachments", payload, method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": "large.bin",
        }) as upload:
            self.assertEqual(upload.status, 201)
            staged = json.loads(upload.read())
        request = self.payload(agent="eve", attachment_id=staged["attachment_id"])
        self.o.faults.append("unknown_outcome")
        unknown = self.b.call(C + "attachment", request, status=503)
        self.assertEqual(unknown["error"]["code"], "admission_unknown")
        self.b.call(C + "attachment", request, status=409)
        self.assertEqual(len(self.o.attachment_posts), 1)
        self.assertEqual(len(self.o.posts), 1)
        # A fresh user action gets a fresh key. The server sees the exact streamed bytes once.
        next_upload = self.b.open(C + "attachments", payload, method="POST", headers={
            "Content-Type": "application/octet-stream", "X-H-UI-Filename": "large.bin",
        })
        self.assertEqual(next_upload.status, 201)
        next_ref = json.loads(next_upload.read())
        self.b.call(C + "attachment", self.payload(agent="eve", attachment_id=next_ref["attachment_id"]), status=202)
        self.assertEqual(self.o.attachment_posts[-1][4], payload)
        self.assertEqual(len(self.o.attachment_posts), 2)
        self.o.agents["eve"]["capabilities"]["supports_attachments"] = False
        self.assertNotIn("attachments", next(a for a in self.snapshot()["agents"] if a["name"] == "eve")["actions"])
        self.b.call(C + "attachment", self.payload(agent="eve", attachment_id=next_ref["attachment_id"]), status=403)
        self.assertEqual(len(self.o.attachment_posts), 2)

    def test_office_attachment_file_actions_use_distinct_keys_and_current_revisions(self):
        refs = []
        for filename, payload in (("first.bin", b"first"), ("second.bin", b"second")):
            with self.b.open(C + "attachments", payload, method="POST", headers={
                "Content-Type": "application/octet-stream", "X-H-UI-Filename": filename,
            }) as upload:
                refs.append(json.loads(upload.read()))
        revision = self.snapshot()["revision"]
        first = self.b.call(C + "attachment", dict(agent="eve", attachment_id=refs[0]["attachment_id"],
            revision=revision, dedup_key=key()), status=202)
        stale = self.b.call(C + "attachment", dict(agent="eve", attachment_id=refs[1]["attachment_id"],
            revision=revision, dedup_key=key()), status=409)
        self.assertEqual(stale["error"]["code"], "stale_revision")
        next_revision = self.snapshot()["revision"]
        second = self.b.call(C + "attachment", dict(agent="eve", attachment_id=refs[1]["attachment_id"],
            revision=next_revision, dedup_key=key()), status=202)
        self.assertNotEqual(first["stream_id"], second["stream_id"])
        keys = [entry[1] for entry in self.o.attachment_posts]
        self.assertEqual(len(keys), 2)
        self.assertEqual(len(set(keys)), 2)

    def test_invalid_identity_and_startup_grants_fail_closed(self):
        self.o.grants.remove("events_stream")
        with self.assertRaises(ValueError):
            Server(Config.load(environment(self.tmp.name, self.o.url, self.o.token)))
        self.o.grants.add("events_stream")
        self.o.office = "different/office"
        self.b.call(C + "snapshot", status=403)
        self.assertTrue(self.s.connection.feed.closed)

    def test_grant_revocation_hides_and_refuses_actions(self):
        self.o.grants.difference_update({"coops", "agents_admin", "alerts", "messages_feed", "board_write", "attachments"})
        snap = self.snapshot()
        self.assertEqual(set(snap["actions"]), {"board", "delivery"})
        self.assertNotIn("hire_models", snap)
        self.assertFalse(any(t["actions"] for t in snap["agents"]))
        for read in ("coops", "alerts", "conversations"):
            self.b.call(C + read, status=403)
        for op in ("pause", "resume", "retire", "hire", "coop_create", "coop_revoke"):
            self.change(op, status=403)
        self.change("create", "ticket", status=403)
        self.send(status=403)
        self.assertFalse(self.o.writes)

    def test_send_double_tap_restart_and_private_checkpoint(self):
        body = self.payload(agent="eve", text="private-text")
        def submit(_):
            return self.b.call(C + "send", body, status=202)
        with ThreadPoolExecutor(2) as pool:
            a, b = pool.map(submit, range(2))
        self.assertEqual(a, b)
        self.assertEqual(len(self.o.posts), 1)
        agent, claim, payload = self.o.posts[0]
        self.assertEqual(agent, "eve")
        self.assertRegex(claim, "^[a-f0-9]{32}$")
        self.assertEqual(set(payload), {"kind", "payload"})
        self.assertEqual(payload["kind"], "Message")
        self.b.call(C + "send", dict(body, agent="alice"), status=409)
        self.close()
        self.start()
        self.assertEqual(submit(None), a)
        self.assertEqual(len(self.o.posts), 1)
        state, = Path(self.tmp.name).rglob("*.json")
        self.assertEqual(state.stat().st_mode & 0o777, 0o600)
        self.assertFalse(any(v in state.read_text() for v in ("private-text", self.o.token)))

    def test_unknown_admission_and_reservation_are_never_replayed(self):
        for fault, status in (("lost_202", 503), ("unknown_outcome", 503), ("409", 409)):
            body = self.payload(agent="bob", text=fault)
            self.o.faults.append(fault)
            result = self.b.call(C + "send", body, status=status)
            self.assertEqual(result["error"]["code"], "admission_unknown")
            self.b.call(C + "send", body, status=409)
        self.assertEqual(len(self.o.posts), 3)
        self.assertEqual({r["phase"] for r in self.snapshot()["turns"]}, {"admission_unknown"})

    def test_mixed_feed_separate_from_verified_chat_and_delivery(self):
        stream = self.stream()
        tid = self.send("bob")["turn_id"]
        sid = next(iter(self.o.admissions.values()))[2]["stream_id"]
        self.o.reply("alice", "unverified", sid, feed_only=True)
        self.o.reply("bob", "x" * 17000, sid)
        events = [frame(stream) for _ in range(3)]
        chats = [d for _, k, d in events if k == "message" and "turn_id" in d]
        self.assertEqual([(m["turn_id"], len(m["text"])) for m in chats], [(tid, 17000)])
        self.assertNotIn("unverified", str(chats))
        page = self.b.call(C + "conversations?limit=1")
        self.assertEqual(page["messages"][0]["text"], "unverified")
        page = self.b.call(C + "conversations?after=" + page["next_cursor"])
        msg = page["messages"][0]
        self.assertEqual(len(msg["text"]), 16384)
        self.assertEqual(set(msg), {"from", "to", "ts", "stream_id", "correlation_id", "in_reply_to", "text"})
        self.b.call(C + "delivery?stream_id=" + msg["stream_id"])
        self.b.call(C + "delivery?stream_id=" + key(), status=403)
        self.assertEqual(self.b.call(C + "delivery?turn_id=" + tid)["state"], "delivered")
        self.assertEqual(len(self.b.call(C + "history?agent=bob")["turns"]), 2)

    def test_live_follow_stop_and_terminal_without_final(self):
        stream = self.stream()
        tid = self.send()["turn_id"]
        sid = next(iter(self.o.admissions.values()))[2]["stream_id"]
        self.o.run("eve", key(), "assistant.delta", 1, text="foreign")
        self.o.run("eve", sid, "assistant.delta", 1, text="draft")
        self.o.run("eve", sid, "assistant.delta", 1, text="duplicate")
        self.o.run("eve", sid, "tool.started", 2, tool="Read", call_id="abc", args="hidden")
        self.assertEqual(frame(stream)[2]["text"], "draft")
        tool = frame(stream)[2]
        self.assertEqual(tool["tool"], "Read")
        self.assertNotIn("args", tool)
        self.b.call(C + "stop", dict(turn_id=key()), status=403)
        self.b.call(C + "stop", dict(turn_id=tid), status=202)
        self.b.call(C + "stop", dict(turn_id=tid), status=409)
        self.assertEqual(self.o.writes[-1][1], f"/agents/eve/runs/{sid}/cancel")
        self.o.run("eve", sid, "run.completed", 3, text="not authoritative")
        event = frame(stream)[2]
        self.assertEqual(event["phase"], "reply_unavailable")
        self.assertNotIn("text", event)
        self.o.reply("eve", "full answer", sid)
        wait(lambda: self.snapshot()["turns"][-1]["phase"] == "answered")

    def test_private_context_history_pagination_and_stale_cursor(self):
        self.send()
        ctx = self.o.posts[-1][2]["payload"]["context"]
        self.o.add_history("eve", "foreign", "user", "hidden")
        for n in range(5):
            self.o.add_history("eve", ctx, "user", str(n))
        url = C + "history?agent=eve&limit=2"
        first = self.b.call(url)
        self.assertEqual([r["content"] for r in first["turns"]], ["3", "4"])
        before = first["next_cursor"]
        self.assertEqual(self.b.call(url + "&before=" + before)["turns"][0]["content"], "1")
        self.b.call(C + "history?agent=bob&before=" + before, status=409)
        self.b.call(url + "&context=foreign", status=400)
        self.o.add_history("eve", ctx, "assistant", "new")
        self.b.call(url + "&before=" + before, status=409)

    def test_event_resume_presence_alert_and_stale_browser_cursor(self):
        stream = self.stream()
        self.o.presence("alice", "working")
        pos, kind, event = frame(stream)
        self.assertEqual((kind, event["presence"]["state"]), ("presence", "working"))
        stream.close()
        aid = self.o.alert("alice")
        wait(lambda: self.snapshot()["cursor"] != pos)
        stream = self.stream(headers={"Last-Event-ID": pos})
        self.assertEqual(until(stream, "alert")[-1][2]["alert_id"], aid)
        self.assertEqual(self.b.call(C + "alerts?limit=1")["alerts"][0]["alert_id"], aid)
        self.assertEqual(frame(self.stream("a"*24 + ":0"))[1], "reset")

    def test_410_uses_first_watermark_and_restores_owned_run(self):
        self.send()
        sid = next(iter(self.o.admissions.values()))[2]["stream_id"]
        self.o.presence("alice", "working")
        wait(lambda: self.s.connection.after is not None)
        stream = self.stream()
        self.o.publish("/agents/eve/runs", event="run", agent="eve", stream_id=sid,
                       type="assistant.delta", sequence=1, text="retained")
        def during(o):
            o.presence("bob", "working")
        self.o.on_resync = during
        self.o.disconnect(stale=True)
        until(stream, "reset")
        wait(lambda: len(self.o.streams) >= 4)
        self.assertIn(("/events/stream", "1-0"), self.o.streams)
        self.assertEqual(self.snapshot()["turns"][-1]["draft"], "retained")
        self.assertEqual(len(self.o.posts), 1)
        self.assertTrue(any(p.startswith("/deliveries/") for _, p in self.o.calls))

    def test_410_null_watermark_omits_resume(self):
        self.o.null_watermark = True
        self.o.disconnect(stale=True)
        wait(lambda: len(self.o.streams) >= 3)
        self.assertEqual(self.o.stream_requests[-1], ("/events/stream", None, None))
        self.assertTrue(any(p.startswith("/messages?") for _, p in self.o.calls))

    def test_create_queue_then_note_hold_reopen_cancel(self):
        new = self.change("create", "ticket", agent="bob", title="Task", description="Check", priority="urgent")
        self.assertEqual(new["phase"], "queued")
        self.assertEqual(self.b.call(C + "delivery?turn_id=" + new["turn_id"])["state"], "queued")
        self.o.materialize_tickets()
        self.assertEqual(len(self.b.call(C + "board")["agents"]), 3)
        board = self.b.call(C + "board?agent=bob")["agents"][0]
        self.assertEqual(board["todo"][0]["priority"], "urgent")
        args = dict(agent="bob", ticket_id=new["ticket_id"])
        self.change("note", "ticket", 400, **args, text="x"*2001)
        self.change("hold", "ticket", 400, **args, authority="no")
        for action, extra, state in (("note", dict(text="note"), "todo"), ("hold", dict(reason="wait"), "hold"),
                                     ("reopen", dict(todo=True), "todo"), ("cancel", {}, "done")):
            result = self.change(action, "ticket", 200, **args, **extra)
            self.assertEqual(result["state"], state)
            self.assertEqual(result["ticket"]["notes"][0]["text"], "note")
        self.change("cancel", "ticket", 409, **args)

    def test_ticket_projection_allowlists_bounded_metadata_in_all_lanes_and_write(self):
        outcomes = ("completed", "passed", "failed", "cancelled")
        stamp = "2026-12-23T00:10:00.000Z"
        board = self.o.boards["bob"]
        for lane, outcome in zip(("todo", "doing", "hold", "done"), outcomes):
            item = dict(id=key(), status=lane, title=lane, description="detail", priority="normal",
                        outcome=outcome, created_ts=stamp, started_ts=stamp, held_ts=stamp,
                        done_ts=stamp, created_by="operator", related=["r" * 140] * 10,
                        authority="private", internal="secret", notes=[])
            board[lane].append(item)
        projected = self.b.call(C + "board?agent=bob")["agents"][0]
        for lane, outcome in zip(("todo", "doing", "hold", "done"), outcomes):
            item = projected[lane][0]
            self.assertEqual(item["outcome"], outcome)
            self.assertEqual([item[k] for k in ("created_ts", "started_ts", "held_ts", "done_ts")], [stamp] * 4)
            self.assertEqual(item["created_by"], "operator")
            self.assertEqual(len(item["related"]), 8)
            self.assertTrue(all(len(value) == 120 for value in item["related"]))
            self.assertNotIn("authority", item)
            self.assertNotIn("internal", item)

        legacy = dict(id=key(), status="done", title="legacy", description="", notes=[],
                      outcome="unknown", created_ts="not a date", started_ts="2026-02-31T00:00:00Z",
                      held_ts=stamp, done_ts="2026-12-23T00:10:00", created_by={"name": "x"},
                      related=["ok", 7, None, "x" * 121])
        board["done"].append(legacy)
        got = self.b.call(C + "board?agent=bob")["agents"][0]["done"][-1]
        self.assertIsNone(got["outcome"])
        self.assertEqual([got[k] for k in ("created_ts", "started_ts", "held_ts", "done_ts")],
                         [None, None, stamp, None])
        self.assertIsNone(got["created_by"])
        self.assertEqual(got["related"], ["ok", "x" * 120])

        created = self.change("create", "ticket", agent="bob", title="write", description="detail")
        self.o.materialize_tickets()
        ticket = self.o.boards["bob"]["todo"][-1]
        ticket.update(outcome="passed", created_ts=stamp, started_ts=stamp, held_ts=stamp,
                      done_ts=stamp, created_by="writer", related=["one"], authority="hidden")
        result = self.change("note", "ticket", 200, agent="bob", ticket_id=created["ticket_id"], text="checked")
        self.assertEqual(result["ticket"]["outcome"], "passed")
        self.assertEqual(result["ticket"]["created_by"], "writer")
        self.assertNotIn("authority", result["ticket"])

    def test_lost_create_does_not_duplicate_unmaterialized_ticket(self):
        data = self.payload(action="create", confirmed=True, agent="alice", title="Task", description="Test")
        self.o.faults.append("lost_202")
        error = self.b.call(C + "ticket", data, status=503)["error"]
        self.assertEqual(error["code"], "admission_unknown")
        self.assertEqual(error["ticket_id"], self.o.pending_tickets[0]["id"])
        self.b.call(C + "ticket", data, status=409)
        self.b.call(C + "ticket", dict(data, dedup_key=key()), status=409)
        self.assertEqual(len(self.o.pending_tickets), 1)
        self.o.materialize_tickets()
        self.assertEqual(self.b.call(C + "board?agent=alice")["agents"][0]["todo"][0]["id"], error["ticket_id"])

    def test_admin_current_grants_confirmation_and_queued_hire_retire(self):
        common = dict(agent="charlie", cli="claude")
        for extra in (dict(cli="bad"), dict(port_type="api"), dict(provider="x"), dict(account="x"),
                      dict(profile="x"), dict(cwd="/"), dict(effort="max"), dict(model="unlisted"),
                      dict(port_type="tmux", model="local-model")):
            self.change("hire", status=400, **(common | extra))
        body = self.payload(action="hire", confirmed=True, **common, model="local-model", effort="high")
        self.b.call(C + "admin", dict(body, confirmed=False), status=400)
        self.assertFalse(self.o.writes)
        self.assertEqual(self.b.call(C + "admin", body, status=202)["phase"], "queued")
        self.b.call(C + "admin", body, status=409)
        self.assertEqual(self.o.agents["charlie"]["port_type"], "headless")
        self.change("retire", agent="charlie", typed_name=" charlie", status=400)
        self.change("retire", agent="charlie", typed_name="charlie")
        self.assertNotIn("charlie", self.o.agents)
        self.assertEqual(len(self.o.writes), 2)
        stale = self.payload(action="hire", confirmed=True, **common)
        self.o.grants.remove("agents_admin")
        self.b.call(C + "admin", stale, status=403)
        self.assertEqual(len(self.o.writes), 2)

    def test_configured_api_missing_and_conflicting_lead(self):
        for who in ("host", "all", "api", "alice", "relay", "other"):
            self.change("retire", agent=who, typed_name=who, status=403)
        self.o.lead = "bob"
        self.change("retire", agent="eve", typed_name="eve", status=403)
        self.close()
        self.start()
        self.change("retire", agent="bob", typed_name="bob", status=403)
        self.assertTrue(any("retire" in t["actions"] for t in self.snapshot()["agents"]))
        for self.o.lead in (None, "missing", "api"):
            self.assertFalse(any("retire" in t["actions"] for t in self.snapshot()["agents"]))
            self.change("retire", agent="bob", typed_name="bob", status=403)
        self.assertFalse(self.o.writes)

    def test_pause_resume_and_conflict_no_automatic_replay(self):
        for action, paused in (("pause", True), ("resume", False)):
            self.change(action, agent="bob")
            target = next(t for t in self.snapshot()["agents"] if t["name"] == "bob")
            self.assertEqual(target["paused"], paused)
            dest, claim, body = self.o.posts[-1]
            self.assertEqual(dest, "host")
            self.assertTrue(claim)
            self.assertEqual(body["kind"], "PauseAgent" if paused else "ResumeAgent")
        self.o.faults.append("409")
        result = self.change("pause", agent="bob", status=409)
        self.assertEqual(result["error"]["code"], "admission_unknown")
        self.assertEqual(len(self.o.posts), 3)

    def test_coop_token_is_single_response_only(self):
        body = self.payload(action="coop_create", participant="partner", confirmed=True)
        output = io.StringIO()
        with redirect_stderr(output), redirect_stdout(output):
            with self.b.open(C + "admin", body) as response:
                self.assertEqual(response.status, 201)
                self.assertEqual(response.headers["Cache-Control"], "no-store")
                created = json.loads(response.read())
            token = created.pop("token")
            self.assertTrue(token.startswith("coop." + created["id"] + "."))
            duplicate = self.b.call(C + "admin", body, status=409)
            meta = self.b.call(C + "coops")
            self.assertEqual(meta["coops"], [created])
            revoked = self.change("coop_revoke", status=200, token_id=created["id"])
            self.assertTrue(revoked["revoked"])
            self.assertEqual(self.b.call(C + "coops"), {"coops": []})
            self.close()
            self.start("alice")
            again = self.b.call(C + "admin", body, status=409)
        private = [p.read_text() for p in Path(self.tmp.name).rglob("*.json")]
        public = [str(x) for x in (self.snapshot(), meta, duplicate, again, self.o.calls, output.getvalue())]
        self.assertFalse(any(token in s for s in private + public))
        self.assertEqual(len(self.o.writes), 2)

    def test_lost_coop_secret_fails_closed(self):
        self.o.faults.append("lost_201")
        data = self.payload(action="coop_create", participant="partner", confirmed=True)
        result = self.b.call(C + "admin", data, status=503)
        self.assertEqual(result["error"]["code"], "admission_unknown")
        self.b.call(C + "admin", data, status=409)
        self.assertEqual(len(self.o.writes), 1)
        self.assertNotIn("token", self.b.call(C + "coops")["coops"][0])

    def test_immediate_reply_and_run_before_202(self):
        self.o.faults.append("early_reply")
        self.send("bob")
        wait(lambda: self.snapshot()["turns"][0]["phase"] == "answered")
        self.o.faults.append("early_run")
        self.send()
        wait(lambda: self.snapshot()["turns"][-1].get("draft") == "early")

    def test_isolated_launch_ready_lead_and_clean_shutdown(self):
        self.close()
        env = environment(self.tmp.name, self.o.url, self.o.token)
        env["H_UI_WEB_OFFICE_LEAD"] = "alice"
        code = ("import sys,runpy;sys.path.insert(0,sys.argv[1]);"
                "runpy.run_module('h_ui.surfaces.web',run_name='__main__')")
        with subprocess.Popen([sys.executable, "-I", "-c", code, str(Path(__file__).resolve().parents[1])],
                              env=env, cwd=self.tmp.name, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as child:
            try:
                self.assertTrue(select.select([child.stdout], [], [], 5)[0])
                self.assertTrue(child.stdout.readline() == b"READY\n")
                b = Browser(env["H_UI_WEB_BIND"])
                b.login(env["H_UI_WEB_LAUNCH_TOKEN"])
                snap = b.call(C + "snapshot")
                self.assertEqual({a["name"] for a in snap["agents"] if "retire" in a["actions"]}, {"bob", "eve"})
                with b.open(C + "admin", dict(action="coop_create", participant="partner",
                            confirmed=True, revision=snap["revision"], dedup_key=key())) as r:
                    self.assertEqual(r.status, 201)
                    self.assertTrue("token" in json.loads(r.read()))
                child.terminate()
                out, err = child.communicate(timeout=4)
                self.assertEqual(child.returncode, 0)
                self.assertFalse(out or err)
            finally:
                if child.poll() is None:
                    child.kill()

    def test_invalid_lead_hire_null_and_disallowed_model(self):
        self.close()
        self.start("not a colleague")
        self.change("retire", agent="eve", typed_name="eve", status=403)
        self.change("hire", agent=None, cli="claude", status=403)
        self.o.agents["eve"]["capabilities"]["tuning"]["model"] = dict(mode="none", choices=["unused"])
        self.change("hire", agent="charlie", cli="claude", model="unused", status=400)
        self.assertFalse(self.o.writes)

    def test_state_failure_prevents_writes(self):
        file = self.s.connection.journal.path
        file.unlink()
        file.symlink_to("no-such-state")
        self.assertEqual(self.send(status=503)["error"]["code"], "state_failed")
        self.assertFalse(self.o.writes)

    def test_stop_grant_is_rechecked_and_non_live_target_refused(self):
        tmux = self.send("bob")
        live = self.send()
        self.b.call(C + "stop", dict(turn_id=tmux["turn_id"]), status=403)
        self.o.target_grants["headless"].remove("cancel")
        self.b.call(C + "stop", dict(turn_id=live["turn_id"]), status=403)
        self.assertEqual(len(self.o.writes), 2)

    def test_restart_reconstructs_draft_without_replaying_send(self):
        self.send()
        sid = next(iter(self.o.admissions.values()))[2]["stream_id"]
        self.o.run("eve", sid, "assistant.delta", 1, text="retained")
        wait(lambda: self.snapshot()["turns"][0].get("draft") == "retained")
        self.change("pause", agent="bob")  # checkpoint while draft is live
        self.close()
        self.start("alice")
        wait(lambda: self.snapshot()["turns"][0].get("draft") == "retained")
        self.assertEqual(len([p for p in self.o.posts if p[0] == "eve"]), 1)
        self.assertFalse(any("retained" in p.read_text() for p in Path(self.tmp.name).rglob("*.json")))

    def test_port_swap_is_grant_gated_confirmed_and_idempotent(self):
        self.o.grants.add("agents_switch_port")
        self.s.connection.refresh()
        before = self.snapshot()
        eve = next(agent for agent in before["agents"] if agent["name"] == "eve")
        self.assertIn("switch_port", before["actions"])
        self.assertIn("switch_port", eve["actions"])
        invalid_tmux = dict(revision=before["revision"], dedup_key=key(), confirmed=True,
                            action="switch_port", agent="eve", port_type="tmux", model="local-model")
        self.b.call(C + "swap", invalid_tmux, status=400)
        data = dict(revision=before["revision"], dedup_key=key(), confirmed=True,
                    action="switch_port", agent="eve", port_type="tmux")
        accepted = self.b.call(C + "swap", data, status=202)
        repeated = self.b.call(C + "swap", data, status=202)
        self.assertEqual(accepted["stream_id"], repeated["stream_id"])
        self.assertEqual(len(self.o.switch_posts), 1)
        agent, body, backend_key = self.o.switch_posts[0]
        self.assertEqual((agent, body), ("eve", {"port_type": "tmux"}))
        self.assertTrue(backend_key)
        row = next(turn for turn in self.snapshot()["turns"] if turn["turn_id"] == accepted["turn_id"])
        self.assertEqual((row["op"], row["from_port"], row["to_port"]), ("switch_port", "headless", "tmux"))
        custody = self.b.call(C + "delivery?turn_id=" + accepted["turn_id"])
        self.assertEqual(custody["state"], "delivered")
        wait(lambda: next(a for a in self.snapshot()["agents"] if a["name"] == "eve")["port_type"] == "tmux")

    def test_port_swap_headless_options_failures_and_grant_denial(self):
        self.o.grants.add("agents_switch_port")
        self.o.agents["bob"]["capabilities"]["tuning"]["model"] = {"mode": "allowed", "choices": ["local-model"]}
        self.o.agents["bob"]["capabilities"]["tuning"]["efforts"] = ["low", "medium", "high"]
        self.s.connection.refresh()
        before = self.snapshot()
        invalid_model = dict(revision=before["revision"], dedup_key=key(), confirmed=True,
                             action="switch_port", agent="bob", port_type="headless", model="not-advertised")
        self.b.call(C + "swap", invalid_model, status=400)
        data = dict(revision=before["revision"], dedup_key=key(), confirmed=True,
                    action="switch_port", agent="bob", port_type="headless", model="local-model", effort="high")
        accepted = self.b.call(C + "swap", data, status=202)
        self.assertEqual(self.o.switch_posts[-1][1], {"port_type": "headless", "model": "local-model", "effort": "high"})
        self.assertEqual(self.b.call(C + "delivery?turn_id=" + accepted["turn_id"])["state"], "delivered")
        alice = next(agent for agent in self.snapshot()["agents"] if agent["name"] == "alice")
        self.assertEqual(alice["switch_models"], ["local-model"])
        self.assertEqual(alice["switch_efforts"], ["high", "low", "medium"])

        self.o.grants.remove("agents_switch_port")
        self.s.connection.refresh()
        denied = dict(revision=self.snapshot()["revision"], dedup_key=key(), confirmed=True,
                      action="switch_port", agent="eve", port_type="headless")
        self.b.call(C + "swap", denied, status=403)
        self.assertEqual(len(self.o.switch_posts), 1)

    def test_successful_tmux_to_headless_swap_refreshes_live_capabilities(self):
        self.o.grants.add("agents_switch_port")
        self.s.connection.refresh()
        before = self.snapshot()
        accepted = self.b.call(C + "swap", dict(revision=before["revision"], dedup_key=key(),
                    confirmed=True, action="switch_port", agent="alice", port_type="headless"), status=202)
        custody = self.b.call(C + "delivery?turn_id=" + accepted["turn_id"])
        self.assertEqual(custody["state"], "delivered")
        alice = next(agent for agent in self.snapshot()["agents"] if agent["name"] == "alice")
        self.assertEqual(alice["port_type"], "headless")
        self.assertIn("send", alice["actions"])
        self.assertIn("attachments", alice["actions"])

    def test_port_swap_delivery_reasons_are_bounded(self):
        self.o.grants.add("agents_switch_port")
        self.s.connection.refresh()
        self.o.faults.append("swap_drain_timeout")
        data = dict(revision=self.snapshot()["revision"], dedup_key=key(), confirmed=True,
                    action="switch_port", agent="eve", port_type="tmux")
        accepted = self.b.call(C + "swap", data, status=202)
        custody = self.b.call(C + "delivery?turn_id=" + accepted["turn_id"])
        self.assertEqual((custody["state"], custody["reason"]), ("failed", "drain_timeout"))

    def test_inflight_port_swap_projects_and_locks_colleague_actions(self):
        self.o.grants.add("agents_switch_port")
        stream_id = key()
        self.o.agents["eve"]["switching"] = {"from": "headless", "to": "tmux", "since": "2026-12-25T00:00:00Z", "stream_id": stream_id}
        self.s.connection.refresh()
        eve = next(agent for agent in self.snapshot()["agents"] if agent["name"] == "eve")
        self.assertEqual(eve["switching"], {"from_port": "headless", "to_port": "tmux",
                                             "since": "2026-12-25T00:00:00Z", "stream_id": stream_id})
        self.assertNotIn("send", eve["actions"])
        self.assertNotIn("pause", eve["actions"])
        self.assertNotIn("retire", eve["actions"])
        conflict = dict(revision=self.snapshot()["revision"], dedup_key=key(), confirmed=True,
                        action="switch_port", agent="eve", port_type="tmux")
        self.b.call(C + "swap", conflict, status=409)

    def test_lost_port_swap_admission_is_unknown_and_never_resubmitted(self):
        self.o.grants.add("agents_switch_port")
        self.s.connection.refresh()
        data = dict(revision=self.snapshot()["revision"], dedup_key=key(), confirmed=True,
                    action="switch_port", agent="eve", port_type="tmux")
        self.o.faults.append("lost_202")
        result = self.b.call(C + "swap", data, status=503)["error"]
        self.assertEqual(result["code"], "admission_unknown")
        self.b.call(C + "swap", data, status=409)
        self.assertEqual(len(self.o.switch_posts), 1)
        row = next(turn for turn in self.snapshot()["turns"] if turn["turn_id"] == result["turn_id"])
        self.assertEqual(row["phase"], "admission_unknown")

    def watchdog(self, kind, **fields):
        row = dict(kind=kind, ts="2026-12-23T00:10:00.000Z", v=1, writer="watchdog",
                   severity="omit", message="omit", text="omit", **fields)
        self.o.publish("/alerts", **row)
        self.o.publish("/events", event="alert", **row)

    def test_blocked_alert_rest_sse_dedup_and_legacy_cursor(self):
        stream = self.stream()
        data = dict(agent="alice", since="2026-12-23T00:05:00.000Z", unconsumed_s=300)
        aid = key()
        for identifier in (aid, aid, None, None):
            self.watchdog("blocked", **data, stream_id="1766448300000-0",
                          **({"alert_id": identifier} if identifier else {}))
        expected = [dict(kind="blocked", ts="2026-12-23T00:10:00.000Z", alert_id=i, **data)
                    for i in (aid, None, None)]
        self.assertEqual(self.b.call(C + "alerts")["alerts"], expected)
        self.assertEqual([until(stream, "alert")[-1][2] for _ in expected], expected)

    def test_stalled_alert_only_bounded_ticket_ages_and_tool_name(self):
        stream = self.stream()
        data = dict(agent="alice", ticket="T"*600, doing_age_s=1800, no_activity_s=900, no_output_s=None,
                    last_activity_kind="tool", last_activity_tool="Bash", alert_id=key())
        self.watchdog("stalled", **data, blocked={"stream_id": key()}, unchecked=["output"], args="omit")
        expected = dict(data, ticket="T"*512, kind="stalled", ts="2026-12-23T00:10:00.000Z")
        self.assertEqual(self.b.call(C + "alerts")["alerts"], [expected])
        self.assertEqual(until(stream, "alert")[-1][2], expected)

    def test_credential_alert_account_only_and_present_recovery(self):
        stream = self.stream()
        expected = []
        for status, expiry in (("expiring", "2026-12-23T01:00:00.000Z"), ("present", None)):
            data = dict(cli="claude", account="default", status=status, expires_ts=expiry, alert_id=key())
            self.watchdog("credential", agent="omit", token="omit", **data)
            expected.append(dict(data, kind="credential", ts="2026-12-23T00:10:00.000Z"))
        self.assertEqual(self.b.call(C + "alerts")["alerts"], expected)
        self.assertEqual([until(stream, "alert")[-1][2] for _ in expected], expected)

    def test_sandbox_unknown_alerts_and_agent_cluster_are_projected_safely(self):
        self.o.agents["eve"]["cluster"] = "sandbox-a"
        self.assertEqual(next(a for a in self.snapshot()["agents"] if a["name"] == "eve")["cluster"],
                         "sandbox-a")
        self.o.agents["eve"]["cluster"] = "../private"
        self.assertIsNone(next(a for a in self.snapshot()["agents"] if a["name"] == "eve")["cluster"])

        stream = self.stream()
        sandbox_id, unknown_id = key(), key()
        sandbox = dict(v=1, ts="2026-12-23T00:10:00.000Z", kind="sandbox", status="unreachable",
                       reason="gateway_unavailable", cluster="sandbox-a", agent="eve", alert_id=sandbox_id,
                       cursor="ignored", writer="watchdog", private="must not pass")
        unknown = dict(v=1, ts="2026-12-23T00:11:00.000Z", kind="new_kind", alert_id=unknown_id,
                       cursor="ignored", agent="eve", detail="must not pass")
        self.o.publish("/alerts", **sandbox)
        self.o.publish("/events", event="alert", **sandbox)
        self.o.publish("/alerts", **unknown)
        self.o.publish("/events", event="alert", **unknown)
        self.assertEqual(self.b.call(C + "alerts")["alerts"], [
            dict(kind="sandbox", alert_id=sandbox_id, ts=sandbox["ts"], status="unreachable",
                 reason="gateway_unavailable", agent="eve", cluster="sandbox-a"),
            dict(kind="new_kind", alert_id=unknown_id, ts=unknown["ts"]),
        ])
        pushed = [until(stream, "alert")[-1][2] for _ in range(2)]
        self.assertEqual(pushed, self.b.call(C + "alerts")["alerts"])
