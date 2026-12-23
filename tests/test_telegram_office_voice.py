"""Offline tests for optional local voice replies in `h_ui.surfaces.telegram_office`."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import queue
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from unittest import mock

from h_ui.office import Adapter, Alert, Controller, Event, Snapshot
from h_ui.surfaces.telegram.api import TelegramApi, TelegramError
from h_ui.surfaces.telegram.voice import VoiceReplies
from h_ui.surfaces.telegram_office import __main__ as office_main
from h_ui.surfaces.telegram_office.surface import OfficeStartGate, OfficeTelegramSurface
from tools.office_fixture import FakeOffice

REPO_ROOT = Path(__file__).resolve().parent.parent
FAKE_BOT_TOKEN = "888333:OFFICE_VOICE_TEST_TOKEN"


class _LoopbackVoiceBotServer:
    """Loopback Bot API server supporting both JSON methods and multipart `sendVoice`."""

    def __init__(self, bot_token: str) -> None:
        self.bot_token = bot_token
        self.updates: queue.Queue[dict] = queue.Queue()
        self.calls: list[tuple[str, dict]] = []
        self._cond = threading.Condition()
        self._msg_seq = 100
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format, *_args) -> None:
                return

            def _reply(self, code: int, payload: dict) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_POST(self) -> None:
                length = int(self.headers.get("Content-Length", "0"))
                raw = self.rfile.read(length) if length else b"{}"
                prefix = f"/bot{outer.bot_token}/"
                if not self.path.startswith(prefix):
                    self._reply(401, {"ok": False, "error_code": 401})
                    return
                method = self.path[len(prefix) :]
                if method == "sendVoice":
                    with outer._cond:
                        outer.calls.append((method, {"raw": raw, "content_type": self.headers.get("Content-Type", "")}))
                        outer._cond.notify_all()
                    self._reply(200, {"ok": True, "result": {"message_id": 999}})
                    return
                body = json.loads(raw.decode("utf-8"))
                if method == "getUpdates":
                    try:
                        batch = [outer.updates.get(timeout=0.05)]
                    except queue.Empty:
                        batch = []
                    self._reply(200, {"ok": True, "result": batch})
                    return
                if method == "sendMessage":
                    with outer._cond:
                        outer._msg_seq += 1
                        mid = outer._msg_seq
                        outer.calls.append((method, dict(body, message_id=mid)))
                        outer._cond.notify_all()
                    self._reply(200, {"ok": True, "result": {"message_id": mid}})
                    return
                with outer._cond:
                    outer.calls.append((method, dict(body)))
                    outer._cond.notify_all()
                self._reply(200, {"ok": True, "result": True})

        class QuietServer(ThreadingHTTPServer):
            allow_reuse_address = True

            def handle_error(self, request, client_address) -> None:
                return

        self._httpd = QuietServer(("127.0.0.1", 0), Handler)
        self.url = f"http://127.0.0.1:{self._httpd.server_address[1]}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def count(self) -> int:
        with self._cond:
            return len(self.calls)

    def wait_for(self, predicate, *, since: int = 0, timeout: float = 5.0):
        deadline = time.monotonic() + timeout
        with self._cond:
            while True:
                for item in self.calls[since:]:
                    if predicate(item):
                        return item
                rem = deadline - time.monotonic()
                if rem <= 0:
                    raise AssertionError(f"Timed out waiting for Bot API call; seen={self.calls[since:]!r}")
                self._cond.wait(timeout=min(0.1, rem))

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2.0)


class OfficeVoiceTests(unittest.TestCase):
    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.helper = self.root / "voice_helper.py"

    def _write_helper(self, code: str) -> None:
        self.helper.write_text(code, encoding="utf-8")
        self.helper.chmod(0o600)

    def test_only_delivered_first_reply_is_spoken_all_other_events_silent(self) -> None:
        calls: list[str] = []
        api = mock.Mock()
        voice = mock.Mock()
        api.send_message.side_effect = lambda chat, text, **kw: calls.append("text:" + text) or {"message_id": 1}
        voice.submit.side_effect = lambda text: calls.append("voice:" + text)
        ctrl = mock.Mock()
        ctrl.snapshot.return_value = Snapshot(
            "demo/private", 1, (), None, frozenset({"agents_read"}), True, None, None
        )
        surface = OfficeTelegramSurface(api, ctrl, 42, queue.Queue(), voice=voice)
        self.addCleanup(surface.stop)

        # Silent events: alert, snapshot (presence), message (unsolicited/late/after supersession),
        # ended (timeout/superseded/dismissed), rejected, uncertain, empty reply, failed text delivery.
        surface._handle_event(Event("alert", alert=Alert("a1", "stalled", "alice", "2026-12-21T00:00:00Z")))
        surface._handle_event(Event("snapshot", snapshot=ctrl.snapshot.return_value))
        surface._handle_event(Event("message", agent="bob", text="Unsolicited note"))
        surface._handle_event(Event("message", agent="alice", text="Late reply after supersession"))
        surface._handle_event(Event("ended", turn_id="t1", code="superseded", text="Superseded."))
        surface._handle_event(Event("ended", turn_id="t2", code="timeout", text="Stopped waiting."))
        surface._handle_event(Event("rejected", turn_id="t3", code="conflict", text="Rejected."))
        surface._handle_event(Event("uncertain", turn_id="t4", code="lost", text="Uncertain.", can_retry=False))
        surface._handle_event(Event("reply", turn_id="t5", agent="alice", text="   "))

        # Valid reply whose text delivery fails must stay silent.
        api.send_message.side_effect = TelegramError(403)
        surface._handle_event(Event("reply", turn_id="t6", agent="alice", text="Dropped reply"))

        # Valid reply whose text delivery succeeds MUST speak raw reply text AFTER text delivery.
        api.send_message.side_effect = lambda chat, text, **kw: calls.append("text:" + text) or {"message_id": 2}
        surface._handle_event(Event("reply", turn_id="t7", agent="alice", text="Verified final answer."))

        voice.submit.assert_called_once_with("Verified final answer.")
        self.assertIn(
            ["text:alice: Verified final answer.", "voice:Verified final answer."],
            [calls[i : i + 2] for i in range(len(calls) - 1)],
        )

    def test_voice_changes_during_text_delivery_cannot_revive_muted_reply(self):
        api, voice = mock.Mock(), mock.Mock(enabled=False)
        voice.enable.side_effect = lambda value: setattr(voice, "enabled", value)
        surface = OfficeTelegramSurface(api, mock.Mock(), 42, queue.Queue(), voice=voice)
        self.addCleanup(surface.stop)

        def deliver(chat, text, **kw):
            if text == "muted":
                surface._handle_message(mock.Mock(payload={"text": "/voice on"}, update_id=1))
            elif text == "interrupted":
                surface._handle_message(mock.Mock(payload={"text": "/voice off"}, update_id=2))
                surface._handle_message(mock.Mock(payload={"text": "/voice on"}, update_id=3))
            return {"message_id": 1}

        api.send_message.side_effect = deliver
        for text in ("muted", "interrupted", "current"):
            surface._handle_event(Event("reply", text=text))
        voice.submit.assert_called_once_with("current")

    def test_end_to_end_voice_scope_supersession_commands_and_mute_toggle(self) -> None:
        self._write_helper(
            "import sys\n"
            "data = sys.stdin.buffer.read()\n"
            "sys.stdout.buffer.write(b'OggS---OpusHead:' + data)\n"
        )
        bot = _LoopbackVoiceBotServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot.close)
        with FakeOffice() as office:
            stop = threading.Event()
            events: queue.Queue = queue.Queue()
            gate = OfficeStartGate()
            api = TelegramApi(FAKE_BOT_TOKEN, stop, api_base=bot.url)
            voice = VoiceReplies(str(self.helper), str(self.root), api, 42, stop)
            adapter = Adapter(office.url, office.token)
            controller = Controller(
                adapter,
                chat_id="42",
                bot_id=api.bot_id,
                state_dir=self.root / "state",
                emit=events.put,
                timeout_s=5.0,
                before_submit=gate.wait,
            )
            surface = OfficeTelegramSurface(
                api, controller, 42, events, stop, start_gate=gate, voice=voice, edit_interval=0.05, typing_interval=0.0
            )
            th = threading.Thread(target=surface.run_polling, kwargs={"poll_timeout": 1}, daemon=True)
            th.start()
            self.addCleanup(lambda: (surface.stop(timeout_s=2.0), th.join(timeout=2.0)))

            # /voice registered when voice is configured.
            _, cmds = bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)
            self.assertIn("voice", [c["command"] for c in cmds["commands"]])

            uid = 0

            def put(text: str) -> None:
                nonlocal uid
                uid += 1
                bot.updates.put({
                    "update_id": uid,
                    "message": {"message_id": 3000 + uid, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": text},
                })

            def tap(msg_rec: dict, label_sub: str) -> None:
                nonlocal uid
                uid += 1
                for row in (msg_rec.get("reply_markup") or {}).get("inline_keyboard", []):
                    for btn in row:
                        if label_sub in btn["text"]:
                            bot.updates.put({
                                "update_id": uid,
                                "callback_query": {
                                    "id": f"cb-{uid}",
                                    "from": {"id": 42},
                                    "message": {"chat": {"id": 42, "type": "private"}, "message_id": msg_rec["message_id"]},
                                    "data": btn["callback_data"],
                                },
                            })
                            return
                raise AssertionError(f"button {label_sub!r} missing")

            # Commands, presence, alerts, usage, lifecycle confirm, unsolicited -> ALL SILENT.
            s0 = bot.count()
            put("/agents alice")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Selected agent: alice." in c[1].get("text", ""), since=s0, timeout=5.0)
            put("/usage")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "$1.2500" in c[1].get("text", ""), since=s0, timeout=5.0)
            office.presence("alice", "working")
            office.alert("bob", kind="stalled")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "stalled" in c[1].get("text", ""), since=s0, timeout=5.0)
            office.reply("bob", "Unsolicited bob message")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Unsolicited bob message" in c[1].get("text", ""), since=s0, timeout=5.0)
            put("/lifecycle")
            _, pick = bot.wait_for(lambda c: c[0] == "sendMessage" and "Lifecycle" in c[1].get("text", ""), since=s0, timeout=5.0)
            tap(pick, "bob")
            _, act = bot.wait_for(lambda c: c[0] == "sendMessage" and "Choose lifecycle action for bob" in c[1].get("text", ""), since=s0, timeout=5.0)
            tap(act, "Pause")
            _, conf = bot.wait_for(lambda c: c[0] == "sendMessage" and "Confirm: Pause agent bob?" in c[1].get("text", ""), since=s0, timeout=5.0)
            tap(conf, "Confirm Pause")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Pause queued for bob." in c[1].get("text", ""), since=s0, timeout=5.0)
            voice._pending.join()
            self.assertEqual([c for c in bot.calls if c[0] == "sendVoice"], [])

            # Supersession: prompt 1 is superseded by prompt 2.
            # Late reply to prompt 1 stays SILENT; verified first reply to prompt 2 IS SPOKEN after text!
            s_sup = bot.count()
            put("First superseded prompt")
            bot.wait_for(lambda c: c[0] == "setMessageReaction", since=s_sup, timeout=5.0)
            sid1 = office.admissions[office.posts[-1][1]][2]["stream_id"]
            s_p2 = bot.count()
            put("Second active prompt")
            bot.wait_for(lambda c: c[0] == "setMessageReaction", since=s_p2, timeout=5.0)
            sid2 = office.admissions[office.posts[-1][1]][2]["stream_id"]

            # Reply to superseded prompt 1 arrives -> standalone text, ZERO voice!
            office.reply("alice", "Superseded late reply", in_reply_to=sid1)
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Superseded late reply" in c[1].get("text", ""), since=s_p2, timeout=5.0)
            voice._pending.join()
            self.assertEqual([c for c in bot.calls if c[0] == "sendVoice"], [])

            # Verified first reply to active prompt 2 -> text FIRST, then ONE sendVoice!
            office.reply("alice", "Spoken second answer", in_reply_to=sid2)
            bot.wait_for(lambda c: c[0] == "sendVoice", since=s_p2, timeout=5.0)
            voice._pending.join()
            calls_after = bot.calls[s_p2:]
            text_idx = next(i for i, c in enumerate(calls_after) if c[0] in ("sendMessage", "editMessageText") and "Spoken second answer" in c[1].get("text", ""))
            voice_idx = next(i for i, c in enumerate(calls_after) if c[0] == "sendVoice")
            self.assertLess(text_idx, voice_idx)
            self.assertIn(b"OggS---OpusHead:Spoken second answer", calls_after[voice_idx][1]["raw"])

            # /voice off mutes subsequent verified replies until /voice on.
            s_mute = bot.count()
            put("/voice off")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Voice replies are off." in c[1].get("text", ""), since=s_mute, timeout=5.0)
            put("Muted question")
            bot.wait_for(lambda c: c[0] == "setMessageReaction", since=s_mute, timeout=5.0)
            sid3 = office.admissions[office.posts[-1][1]][2]["stream_id"]
            office.reply("alice", "Muted answer", in_reply_to=sid3)
            bot.wait_for(lambda c: c[0] in ("sendMessage", "editMessageText") and "Muted answer" in c[1].get("text", ""), since=s_mute, timeout=5.0)
            voice._pending.join()
            self.assertEqual([c for c in bot.calls[s_mute:] if c[0] == "sendVoice"], [])

            # /voice on re-enables speech.
            s_on = bot.count()
            put("/voice on")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Voice replies are on." in c[1].get("text", ""), since=s_on, timeout=5.0)
            put("Unmuted question")
            bot.wait_for(lambda c: c[0] == "setMessageReaction", since=s_on, timeout=5.0)
            sid4 = office.admissions[office.posts[-1][1]][2]["stream_id"]
            office.reply("alice", "Unmuted answer", in_reply_to=sid4)
            bot.wait_for(lambda c: c[0] == "sendVoice", since=s_on, timeout=5.0)
            self.assertIn(b"OggS---OpusHead:Unmuted answer", [c for c in bot.calls[s_on:] if c[0] == "sendVoice"][0][1]["raw"])

    def test_mute_race_and_overflow_discards_pending_speech_and_kills_oversize_helper(self) -> None:
        # 1. Mute race: slow helper starts rendering, user runs /voice off then /voice on ->
        #    in-flight & queued items stay muted and are never uploaded.
        started = self.root / "started"
        self._write_helper(
            "import sys, time\n"
            "text = sys.stdin.buffer.read()\n"
            "open('started', 'w').write('1')\n"
            "if text == b'first-slow':\n"
            "    time.sleep(5)\n"
            "sys.stdout.buffer.write(b'OggS---OpusHead:' + text)\n"
        )
        api = mock.Mock()
        voice = VoiceReplies(str(self.helper), str(self.root), api, 42, threading.Event())
        self.addCleanup(voice.close)
        voice.submit("first-slow")
        voice.submit("queued-before-mute")
        deadline = time.monotonic() + 4.0
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(started.exists())
        voice.enable(False)
        voice.enable(True)
        voice._pending.join()
        api.send_voice.assert_not_called()

        # 2. Queue overflow (>2 waiting while worker busy) drops extra speech without blocking.
        voice.submit("first-slow")
        voice.submit("wait-1")
        voice.submit("wait-2")
        voice.submit("dropped-overflow")  # queue maxsize=2 -> dropped cleanly
        voice.enable(False)
        voice._pending.join()

        # 3. Output over MAX_VOICE_BYTES kills helper and never uploads.
        self._write_helper(
            "import os, sys, time\n"
            "sys.stdin.buffer.read()\n"
            "open('pid', 'w').write(str(os.getpid()))\n"
            "sys.stdout.buffer.write(b'OggS---OpusHead' + bytes(1024))\n"
            "sys.stdout.buffer.flush()\n"
            "time.sleep(30)\n"
        )
        voice2 = VoiceReplies(str(self.helper), str(self.root), api, 42, threading.Event())
        self.addCleanup(voice2.close)
        with mock.patch("h_ui.surfaces.telegram.voice.MAX_VOICE_BYTES", 512):
            with self.assertRaisesRegex(ValueError, "too large"):
                voice2._render("overflow", threading.Event())
        self.assertRaises(ProcessLookupError, os.kill, int((self.root / "pid").read_text()), 0)
        api.send_voice.assert_not_called()

    def test_entrypoint_voice_config_validation_exit_2_and_command_registration(self) -> None:
        self._write_helper("import sys; sys.stdout.buffer.write(b'OggS---OpusHead')\n")
        with FakeOffice() as office:
            base = {
                "PATH": os.environ.get("PATH", ""),
                "PYTHONPATH": str(REPO_ROOT),
                "BACKEND_URL": office.url,
                "BACKEND_TOKEN": office.token,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
                "XDG_STATE_HOME": str(self.root / "xdg"),
            }
            sym_helper = self.root / "sym_helper.py"
            sym_helper.symlink_to(self.helper)
            sym_dir = self.root / "sym_dir"
            sym_dir.symlink_to(self.root)
            # Partial, symlinked, non-regular, or invalid voice env -> exit 2 immediately.
            bad_cases = [
                {"TELEGRAM_VOICE_HELPER": str(self.helper)},
                {"TELEGRAM_VOICE_DIR": str(self.root)},
                {"TELEGRAM_VOICE_HELPER": "relative.py", "TELEGRAM_VOICE_DIR": str(self.root)},
                {"TELEGRAM_VOICE_HELPER": str(self.root / "missing.py"), "TELEGRAM_VOICE_DIR": str(self.root)},
                {"TELEGRAM_VOICE_HELPER": str(self.helper), "TELEGRAM_VOICE_DIR": str(self.root / "missing_dir")},
                {"TELEGRAM_VOICE_HELPER": str(self.root), "TELEGRAM_VOICE_DIR": str(self.root)},
                {"TELEGRAM_VOICE_HELPER": str(sym_helper), "TELEGRAM_VOICE_DIR": str(self.root)},
                {"TELEGRAM_VOICE_HELPER": str(self.helper), "TELEGRAM_VOICE_DIR": str(sym_dir)},
            ]
            for extra in bad_cases:
                with self.subTest(extra=extra):
                    r = subprocess.run(
                        [sys.executable, "-s", "-m", "h_ui.surfaces.telegram_office"],
                        env={**base, **extra},
                        capture_output=True,
                        text=True,
                        timeout=5.0,
                        check=False,
                    )
                    self.assertEqual(r.returncode, 2, r.stderr)

            # Without voice env: surface._voice is None and /voice is NOT registered.
            seen_voice: list[object] = []
            with (
                mock.patch.dict(os.environ, base, clear=True),
                mock.patch.object(OfficeTelegramSurface, "run_polling", lambda s, **_kw: seen_voice.append(s._voice)),
                mock.patch.object(TelegramApi, "_open_conn", side_effect=AssertionError("no network")),
            ):
                self.assertEqual(office_main.main(startup_budget_s=2.0), 0)
            self.assertEqual(seen_voice, [None])

            # With readable non-executable (0600) voice helper: surface._voice is a live VoiceReplies instance.
            seen_voice.clear()
            env_voice = {**base, "TELEGRAM_VOICE_HELPER": str(self.helper), "TELEGRAM_VOICE_DIR": str(self.root)}
            with (
                mock.patch.dict(os.environ, env_voice, clear=True),
                mock.patch.object(OfficeTelegramSurface, "run_polling", lambda s, **_kw: seen_voice.append(s._voice)),
                mock.patch.object(TelegramApi, "_open_conn", side_effect=AssertionError("no network")),
            ):
                self.assertEqual(office_main.main(startup_budget_s=2.0), 0)
            self.assertEqual(len(seen_voice), 1)
            self.assertIsInstance(seen_voice[0], VoiceReplies)

    def test_voice_revalidates_symlink_free_at_use_time(self) -> None:
        marker = self.root / "ran"
        target = self.root / "real_helper.py"
        target.write_text(
            f"import pathlib, sys\npathlib.Path({str(marker)!r}).write_text('1')\n"
            "sys.stdout.buffer.write(b'OggS---OpusHead')\n",
            encoding="utf-8",
        )
        target.chmod(0o600)
        self._write_helper("import sys; sys.stdout.buffer.write(b'OggS---OpusHead')\n")
        api = mock.Mock()
        voice = VoiceReplies(str(self.helper), str(self.root), api, 42, threading.Event())
        self.addCleanup(voice.close)

        # Replace helper with a symlink AFTER startup -> must be refused at use time without running it.
        self.helper.unlink()
        self.helper.symlink_to(target)
        voice.submit("should not execute symlink")
        voice._pending.join()
        self.assertFalse(marker.exists())
        api.send_voice.assert_not_called()


    def test_replacing_paths_after_validation_does_not_redirect_voice(self):
        work = self.root / "work"
        work.mkdir()
        self._write_helper("import sys, pathlib\npathlib.Path('used').touch()\n"
                           "sys.stdout.buffer.write(b'OggS---OpusHead-original')\n")
        voice = VoiceReplies(str(self.helper), str(work), mock.Mock(), 42, threading.Event())
        self.addCleanup(voice.close)
        launch = subprocess.Popen

        def replace_then_launch(*args, **kwargs):
            self.helper.rename(self.root / "original.py")
            self._write_helper("raise RuntimeError()")
            work.rename(self.root / "original-dir")
            work.mkdir()
            return launch(*args, **kwargs)

        with mock.patch.object(subprocess, "Popen", side_effect=replace_then_launch):
            self.assertEqual(voice._render("read", threading.Event()), b"OggS---OpusHead-original")
        self.assertTrue((self.root / "original-dir" / "used").exists())
        self.assertFalse((work / "used").exists())


if __name__ == "__main__":
    unittest.main()
