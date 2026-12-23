"""Only final text is eligible for a local voice note."""
import io
import os
from pathlib import Path
import queue
import tempfile
import threading
import time
import unittest
from unittest.mock import Mock, patch

from h_ui.core import ChatSnapshot, ProviderInfo, TurnTerminal
from h_ui.surfaces.telegram import config as tg_voice_config
from h_ui.surfaces.telegram.api import TelegramError
from h_ui.surfaces.telegram.config import load_voice_config, load_voice_max_chars
from h_ui.surfaces.telegram.keyboard import format_help
from h_ui.surfaces.telegram_fixed.config import FixedConfigError
from h_ui.surfaces.telegram.surface import TelegramSurface
from h_ui.surfaces.telegram.voice import VoiceReplies, split_voice_parts


class VoiceTests(unittest.TestCase):
    def test_only_delivered_successful_text_is_spoken(self):
        calls = []
        api, voice = Mock(), Mock()
        api.send_message.side_effect = lambda chat, text, **kw: calls.append(text) or {"message_id": 1}
        voice.submit.side_effect = lambda text: calls.append("spoken " + text)
        surface = TelegramSurface(api, Mock(), 42, queue.Queue(), voice=voice)
        self.addCleanup(surface.stop)
        for outcome in ("cancelled", "uncertain", "failed", "completed"):
            surface._handle_event(TurnTerminal("42", outcome, outcome, final_text="answer",
                                               storage_failed=outcome == "failed"))
        surface._handle_event(TurnTerminal("42", "empty", "completed", final_text="   "))
        api.send_message.side_effect = TelegramError(403)
        surface._handle_event(TurnTerminal("42", "lost", "completed", final_text="lost"))
        voice.submit.assert_called_once_with("answer")
        self.assertIn(["answer", "spoken answer"], [calls[i:i+2] for i in range(len(calls))])

    def setUp(self):
        directory = tempfile.TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.helper = self.root / "renderer.py"
        self.api = Mock()

    def start(self):
        voice = VoiceReplies(str(self.helper), str(self.root), self.api, 42, threading.Event())
        self.addCleanup(voice.close)
        return voice

    def test_worker_stdin_only_and_no_bot_or_backend_credentials(self):
        self.helper.write_text("""
import sys, os
assert len(sys.argv) == 1
assert not any(k in os.environ for k in ("TELEGRAM_BOT_TOKEN", "BACKEND_TOKEN", "AGENT_PROVIDER_TOKEN"))
assert sys.stdin.buffer.read() == b"text; $(ignored)"
sys.stdout.buffer.write(b"OggS---OpusHead")
""")
        with patch.dict(os.environ, TELEGRAM_BOT_TOKEN="fixture", BACKEND_TOKEN="fixture",
                        AGENT_PROVIDER_TOKEN="fixture"):
            voice = self.start()
            voice.enable(False)
            voice.submit("muted")
            voice.enable(True)
            voice.submit("text; $(ignored)")
            voice._pending.join()
        self.api.send_voice.assert_called_once_with(42, b"OggS---OpusHead")

    def test_failure_does_not_stop_later_voice(self):
        self.helper.write_text("print('bad output')")
        voice = self.start()
        voice.submit("one")
        voice._pending.join()
        self.api.send_voice.assert_not_called()
        self.helper.write_text('print("OggS---OpusHead")')
        self.api.send_voice.side_effect = [TelegramError(500), None]
        voice.submit("two")
        voice.submit("three")
        voice._pending.join()
        self.assertEqual(self.api.send_voice.call_count, 2)

    def test_voice_config_requires_both_absolute_paths(self):
        self.assertIsNone(load_voice_config({}))
        self.helper.touch()
        pair = {"TELEGRAM_VOICE_HELPER": str(self.helper), "TELEGRAM_VOICE_DIR": str(self.root)}
        self.assertEqual(load_voice_config(pair), (str(self.helper), str(self.root)))
        for key in pair:
            for value in (None, "", "relative", str(self.root / "missing")):
                env = dict(pair)
                if value is None:
                    del env[key]
                else:
                    env[key] = value
                with self.assertRaises(FixedConfigError):
                    load_voice_config(env)

    def test_output_over_limit_kills_helper_and_does_not_upload(self):
        self.helper.write_text("""
import sys, time, os
sys.stdin.buffer.read()
with open('pid', 'w') as f:
    f.write(str(os.getpid()))
sys.stdout.buffer.write(b'OggS---OpusHead' + bytes(1024))
sys.stdout.buffer.flush()
time.sleep(30)
""")
        voice = self.start()
        self.assertTrue(voice.enabled)
        with patch("h_ui.surfaces.telegram.voice.MAX_VOICE_BYTES", 1024):
            with self.assertRaisesRegex(ValueError, "too large"):
                voice._render("overflow", threading.Event())
        self.assertRaises(ProcessLookupError, os.kill, int((self.root / "pid").read_text()), 0)
        self.api.send_voice.assert_not_called()

    def test_shutdown_interrupts_synthesis(self):
        self.helper.write_text("import time,os\nopen('pid','w').write(str(os.getpid()))\ntime.sleep(30)")
        voice = self.start()
        voice.submit("slow")
        pid = self.root / "pid"
        deadline = time.monotonic() + 4
        while not pid.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        voice.close()
        self.assertFalse(voice._thread.is_alive())
        self.assertRaises(ProcessLookupError, os.kill, int(pid.read_text()), 0)
        self.api.send_voice.assert_not_called()

    def test_load_voice_max_chars_bounds_and_warns_once_without_echo(self):
        self.assertEqual(load_voice_max_chars({}), 600)
        for valid in ("1", "600", "3000"):
            self.assertEqual(load_voice_max_chars({"TELEGRAM_VOICE_MAX_CHARS": valid}), int(valid))

        err = io.StringIO()
        with (
            patch.object(tg_voice_config, "_warned_invalid_max_chars", False),
            patch("sys.stderr", err),
        ):
            for bad in ("SECRET_BAD_9999", "8" * 5000, "", "0", "3001", "-5", " 600", "６００"):
                self.assertEqual(load_voice_max_chars({"TELEGRAM_VOICE_MAX_CHARS": bad}), 600)
        warnings = [line for line in err.getvalue().splitlines() if line.strip()]
        self.assertEqual(len(warnings), 1)
        self.assertNotIn("SECRET_BAD_9999", err.getvalue())
        self.assertIn("600", warnings[0])

    def test_split_voice_parts_sentence_word_nospace_multilingual_and_no_cutoff(self):
        # Sentence boundary preferred; dots inside version/domain are not split.
        text = "See v0.9.0 at example.com now. Next sentence here! Third one?"
        parts = list(split_voice_parts(text, max_chars=34))
        self.assertEqual(parts, ["See v0.9.0 at example.com now.", "Next sentence here! Third one?"])

        # Word boundary when no sentence boundary fits, including exact boundary at max_chars.
        self.assertEqual(list(split_voice_parts("alpha beta gamma", max_chars=5)), ["alpha", "beta", "gamma"])
        self.assertEqual(list(split_voice_parts("alpha beta gamma", max_chars=11)), ["alpha beta", "gamma"])

        # No-space unbroken text hard-splits losslessly.
        unbroken = "A" * 25
        self.assertEqual(list(split_voice_parts(unbroken, max_chars=10)), ["A" * 10, "A" * 10, "A" * 5])

        # Multilingual CJK, Arabic, Cyrillic, emoji without spaces or ASCII punctuation.
        cjk = "第一句话。第二句话！第三句话？第四句话没有标点符号继续说下去🚀✨"
        cjk_parts = list(split_voice_parts(cjk, max_chars=8))
        self.assertTrue(all(1 <= len(p) <= 8 for p in cjk_parts))
        self.assertEqual("".join(cjk_parts), cjk)
        self.assertEqual(cjk_parts[0], "第一句话。")

        # Beyond 12,000 characters AND beyond 6 notes (no artificial cutoff).
        long_reply = " ".join(f"Sentence number {i} has clear spoken words." for i in range(450))
        self.assertGreater(len(long_reply), 18000)
        parts_3000 = list(split_voice_parts(long_reply, max_chars=3000))
        self.assertGreater(len(parts_3000), 6)
        self.assertTrue(all(1 <= len(p) <= 3000 for p in parts_3000))
        self.assertEqual(" ".join(parts_3000), long_reply)

        parts_600 = list(split_voice_parts(long_reply, max_chars=600))
        self.assertGreater(len(parts_600), 25)
        self.assertTrue(all(1 <= len(p) <= 600 for p in parts_600))
        self.assertEqual(" ".join(parts_600), long_reply)

    def test_normal_mode_below_at_above_3000_and_full_old_vs_new_helper_no_credentials(self):
        # Helper verifies zero credentials in env, echoes length + stdin, and appends an
        # excerpt reminder ONLY if input exceeds its configured helper limit.
        self.helper.write_text(
            "import os, sys\n"
            "assert set(os.environ) == {'TELEGRAM_VOICE_DIR', 'LANG'}, os.environ\n"
            "raw = sys.stdin.buffer.read().decode('utf-8')\n"
            "sys.stdout.buffer.write(b'OggS---OpusHead:' + raw.encode('utf-8'))\n",
            encoding="utf-8",
        )
        # 1. Normal ('on') mode passes text verbatim as 1 note below, at, and above 3000 chars.
        with patch.dict(
            os.environ,
            {
                "TELEGRAM_BOT_TOKEN": "secret-bot",
                "BACKEND_TOKEN": "secret-backend",
                "AGENT_PROVIDER_TOKEN": "secret-provider",
                "TELEGRAM_VOICE_MAX_CHARS": "3000",
            },
        ):
            voice = VoiceReplies(str(self.helper), str(self.root), self.api, 42, threading.Event(), pace_s=0.0)
            self.addCleanup(voice.close)
            self.assertEqual(voice.mode, "on")
            for length in (500, 3000, 4200):
                self.api.send_voice.reset_mock()
                text = "a" * length
                voice.submit(text)
                voice._pending.join()
                self.assertEqual(self.api.send_voice.call_count, 1)
                self.assertEqual(self.api.send_voice.call_args[0][1], b"OggS---OpusHead:" + text.encode("utf-8"))

            # 2. Full mode with new helper (TELEGRAM_VOICE_MAX_CHARS=3000) beyond 12,000 chars & 6 notes.
            voice.set_mode("full")
            self.api.send_voice.reset_mock()
            long_text = " ".join(f"Part {i} spoken sentence." for i in range(900))
            self.assertGreater(len(long_text), 18000)
            voice.submit(long_text)
            voice._pending.join()
            notes = [call[0][1].removeprefix(b"OggS---OpusHead:").decode("utf-8") for call in self.api.send_voice.call_args_list]
            self.assertGreater(len(notes), 6)
            self.assertTrue(all(1 <= len(n) <= 3000 for n in notes))
            self.assertEqual(" ".join(notes), long_text)

        # 3. Full mode with older helper (TELEGRAM_VOICE_MAX_CHARS unset -> 600 default).
        env_old = {k: v for k, v in os.environ.items() if k != "TELEGRAM_VOICE_MAX_CHARS"}
        with patch.dict(os.environ, env_old, clear=True):
            self.api.send_voice.reset_mock()
            pair = load_voice_config({"TELEGRAM_VOICE_HELPER": str(self.helper), "TELEGRAM_VOICE_DIR": str(self.root)})
            assert pair is not None
            voice_old = VoiceReplies(*pair, self.api, 42, threading.Event(), pace_s=0.0)
            self.addCleanup(voice_old.close)
            voice_old.set_mode("full")
            text_old = " ".join(f"Old helper sentence {i}." for i in range(60))
            self.assertGreater(len(text_old), 1200)
            voice_old.submit(text_old)
            voice_old._pending.join()
            notes_old = [call[0][1].removeprefix(b"OggS---OpusHead:").decode("utf-8") for call in self.api.send_voice.call_args_list]
            self.assertGreaterEqual(len(notes_old), 3)
            self.assertTrue(all(1 <= len(n) <= 600 for n in notes_old))
            self.assertEqual(" ".join(notes_old), text_old)

    def test_ordered_delivery_across_replies_mode_capture_and_series_failure_isolation(self):
        started = self.root / "reply1_started"
        self.helper.write_text(
            "import pathlib, sys\n"
            "data = sys.stdin.buffer.read()\n"
            "if b'First part' in data:\n"
            f"    pathlib.Path({str(started)!r}).write_text('1')\n"
            "if b'FAIL_PART' in data:\n"
            "    sys.exit(1)\n"
            "sys.stdout.buffer.write(b'OggS---OpusHead:' + data)\n",
            encoding="utf-8",
        )
        voice = VoiceReplies(str(self.helper), str(self.root), self.api, 42, threading.Event(), max_chars=20, pace_s=0.05)
        self.addCleanup(voice.close)

        # Reply 1 submitted in full (3 parts, paced). Once dequeued (active), two more replies
        # (Reply 2 in on mode, Reply 3 in full mode) fit cleanly in the 2-reply queue, proving
        # individual full-mode notes never occupy the 2-reply queue and ordering is preserved.
        t0 = time.monotonic()
        voice.set_mode("full")
        voice.submit("First part here. Second part here. Third part here.")
        deadline = time.monotonic() + 4.0
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.01)
        self.assertTrue(started.exists())
        voice.set_mode("on")
        voice.submit("Second reply in on mode stays one single note even over twenty chars.")
        voice.set_mode("full")
        voice.submit("Reply three A. Reply three B.")
        voice._pending.join()
        # 3 parts in Reply 1 (2 inter-note paces) + 2 parts in Reply 3 (1 inter-note pace) >= 0.15s.
        self.assertGreaterEqual(time.monotonic() - t0, 0.12)

        spoken = [call[0][1].removeprefix(b"OggS---OpusHead:").decode("utf-8") for call in self.api.send_voice.call_args_list]
        self.assertEqual(
            spoken,
            [
                "First part here.",
                "Second part here.",
                "Third part here.",
                "Second reply in on mode stays one single note even over twenty chars.",
                "Reply three A.",
                "Reply three B.",
            ],
        )

        # Failure in part 2 stops reply 1's series, keeps text intact, and lets reply 2 proceed.
        self.api.send_voice.reset_mock()
        voice.set_mode("full")
        voice.submit("Good part one. FAIL_PART two. Never part three.")
        voice.submit("Next reply works.")
        voice._pending.join()
        spoken2 = [call[0][1].removeprefix(b"OggS---OpusHead:").decode("utf-8") for call in self.api.send_voice.call_args_list]
        self.assertEqual(spoken2, ["Good part one.", "Next reply works."])

    def test_voice_off_mid_part_and_during_429_backoff_and_bounded_retry_policy(self):
        started = self.root / "part2_started"
        self.helper.write_text(
            "import pathlib, sys, time\n"
            "data = sys.stdin.buffer.read()\n"
            f"if b'SLOW_TWO' in data:\n"
            f"    pathlib.Path({str(started)!r}).write_text('1')\n"
            "    time.sleep(10)\n"
            "sys.stdout.buffer.write(b'OggS---OpusHead:' + data)\n",
            encoding="utf-8",
        )
        # 1. /voice off mid-part cancels synthesis + remaining parts + queued reply, never resurrected on re-enable.
        voice = VoiceReplies(str(self.helper), str(self.root), self.api, 42, threading.Event(), max_chars=20, pace_s=0.0)
        self.addCleanup(voice.close)
        voice.set_mode("full")
        voice.submit("Part one ok. SLOW_TWO stalls. Part three skipped.")
        voice.submit("Queued reply skipped.")
        deadline = time.monotonic() + 4.0
        while not started.exists() and time.monotonic() < deadline:
            time.sleep(0.02)
        self.assertTrue(started.exists())
        voice.set_mode("off")
        voice.set_mode("full")  # Re-enable quickly -> old series & queued reply must stay muted.
        voice._pending.join()
        spoken = [call[0][1].removeprefix(b"OggS---OpusHead:").decode("utf-8") for call in self.api.send_voice.call_args_list]
        self.assertEqual(spoken, ["Part one ok."])

        # 2. Explicit 429 retry_after=1 retries ONCE and continues the series.
        self.api.send_voice.reset_mock()
        self.api.send_voice.side_effect = [TelegramError(429, retry_after=1), None, None]
        voice.submit("Retry part one. Retry part two.")
        voice._pending.join()
        self.assertEqual(self.api.send_voice.call_count, 3)

        # 3. Uncertain delivery (code=None) or over-bound 429 (retry_after=61) is NEVER retried.
        for err in (TelegramError(None), TelegramError(429, retry_after=61), TelegramError(500)):
            self.api.send_voice.reset_mock()
            self.api.send_voice.side_effect = [err, None]
            voice.submit("Single note no retry. Second skipped.")
            voice._pending.join()
            self.assertEqual(self.api.send_voice.call_count, 1)

        # 4. /voice off during a long 429 backoff interrupts immediately with zero retry.
        entered_429 = threading.Event()

        def hit_429(_chat, _audio):
            entered_429.set()
            raise TelegramError(429, retry_after=30)

        self.api.send_voice.reset_mock()
        self.api.send_voice.side_effect = hit_429
        t0 = time.monotonic()
        voice.submit("Backoff part one. Backoff part two.")
        self.assertTrue(entered_429.wait(timeout=3.0))
        time.sleep(0.05)
        voice.set_mode("off")
        voice._pending.join()
        self.assertLess(time.monotonic() - t0, 3.0)
        self.assertEqual(self.api.send_voice.call_count, 1)

    def test_surface_voice_commands_help_hints_cancel_preservation_and_office_unchanged(self):
        self.helper.write_text("import sys; sys.stdout.buffer.write(b'OggS---OpusHead:' + sys.stdin.buffer.read())\n", encoding="utf-8")
        snap = ChatSnapshot(
            chat_id="42",
            revision=1,
            startup_session="ospf",
            default_provider="claude",
            selected_provider="claude",
            providers=(ProviderInfo("claude", True, True, None),),
            effective_actions=frozenset({"activity"}),
            activity_enabled=True,
            active_turn_id=None,
            tuning=None,
            history_limits=None,
            settings=None,
        )
        ctrl = Mock()
        ctrl.dispatch.return_value = snap
        ctrl.recovery = None
        api = Mock()
        api.send_message.return_value = {"message_id": 1}
        stop = threading.Event()
        voice = VoiceReplies(str(self.helper), str(self.root), api, 42, stop, max_chars=25, pace_s=0.0)
        surface = TelegramSurface(api, ctrl, 42, queue.Queue(), stop, voice=voice)
        self.addCleanup(surface.stop)

        def send_cmd(text: str, uid: int) -> str:
            api.send_message.reset_mock()
            surface._process_update(
                surface._access.authorize({
                    "update_id": uid,
                    "message": {"message_id": 100 + uid, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": text},
                })
            )
            return api.send_message.call_args[0][1]

        # Starts in on; /voice reports mode; /voice full mentions Edge -> Microsoft and offline Bryce stays local.
        self.assertIn("Voice replies are on (normal excerpt)", send_cmd("/voice", 1))
        full_reply = send_cmd("/voice full", 2)
        self.assertIn("Edge sends all spoken text to Microsoft", full_reply)
        self.assertIn("offline Bryce stays local", full_reply)
        self.assertEqual(voice.mode, "full")
        self.assertIn("Voice replies are full", send_cmd("/voice", 3))
        self.assertIn("Unknown voice mode", send_cmd("/voice bogus", 4))
        self.assertEqual(voice.mode, "full")

        # /cancel keeps cancelling agent work only — does NOT mute voice!
        send_cmd("/cancel", 5)
        self.assertEqual(voice.mode, "full")

        # /voice off mutes, /voice on restores excerpt mode.
        self.assertIn("Voice replies set to off", send_cmd("/voice off", 6))
        self.assertEqual(voice.mode, "off")
        self.assertIn("Voice replies set to on", send_cmd("/voice on", 7))
        self.assertEqual(voice.mode, "on")

        # Help & command hints advertise on/full/off when configured, omitted when unconfigured.
        self.assertIn("/voice [on|full|off]", format_help(snap, voice_enabled=True))
        self.assertNotIn("/voice", format_help(snap, voice_enabled=False))
        stop.set()
        surface.run_polling(poll_timeout=1)
        registered = api.set_my_commands.call_args[0][0]
        voice_cmd = next(c for c in registered if c["command"] == "voice")
        self.assertIn("on, full, or off", voice_cmd["description"])

        # Unconfigured surface preserves unknown-command behavior for /voice.
        api_no_voice = Mock()
        api_no_voice.send_message.return_value = {"message_id": 2}
        surface_no_voice = TelegramSurface(api_no_voice, ctrl, 42, queue.Queue(), threading.Event(), voice=None)
        self.addCleanup(surface_no_voice.stop)
        surface_no_voice._process_update(
            surface_no_voice._access.authorize({
                "update_id": 99,
                "message": {"message_id": 199, "chat": {"id": 42, "type": "private"}, "from": {"id": 42}, "text": "/voice full"},
            })
        )
        self.assertIn("Unknown command", api_no_voice.send_message.call_args[0][1])

        # Office client completely ignores TELEGRAM_VOICE_MAX_CHARS (no warning, no error).
        from h_ui.surfaces.telegram_office.config import load_office_config
        err = io.StringIO()
        with (
            patch.object(tg_voice_config, "_warned_invalid_max_chars", False),
            patch("sys.stderr", err),
        ):
            cfg = load_office_config({
                "BACKEND_URL": "http://127.0.0.1:8080",
                "BACKEND_TOKEN": "tok-12345678",
                "TELEGRAM_BOT_TOKEN": "12345:abcdefghij",
                "TELEGRAM_ALLOWED_CHAT_IDS": "42",
                "XDG_STATE_HOME": str(self.root),
                "TELEGRAM_VOICE_HELPER": str(self.helper),
                "TELEGRAM_VOICE_DIR": str(self.root),
                "TELEGRAM_VOICE_MAX_CHARS": "INVALID_OFFICE_IGNORED",
            })
            self.assertEqual(cfg.voice_helper, self.helper)
        self.assertEqual(err.getvalue(), "")

    def test_mute_then_unmute_during_delivery_cannot_revive_old_reply(self):
        self.helper.write_text("import sys; sys.stdout.buffer.write(b'OggS---OpusHead:' + sys.stdin.buffer.read())\n", encoding="utf-8")
        api = Mock()
        stop = threading.Event()
        voice = VoiceReplies(str(self.helper), str(self.root), api, 42, stop, max_chars=600, pace_s=0.0)
        surface = TelegramSurface(api, Mock(), 42, queue.Queue(), stop, voice=voice)
        self.addCleanup(surface.stop)

        def deliver_with_fast_off_on(_chat, text, **_kw):
            if text == "Must stay silent":
                surface._handle_voice("off")
                surface._handle_voice("on")
            return {"message_id": 10}

        api.send_message.side_effect = deliver_with_fast_off_on
        surface._handle_event(TurnTerminal("42", "t1", "completed", final_text="Must stay silent"))
        voice._pending.join()
        api.send_voice.assert_not_called()

        # Verify submit runs while surface._lock is held (no unlock gap between epoch check and submit).
        lock_held: list[bool] = []
        orig_submit = voice.submit

        def spy_submit(text: str) -> None:
            acquired_other = []
            t = threading.Thread(target=lambda: acquired_other.append(surface._lock.acquire(blocking=False)))
            t.start()
            t.join()
            lock_held.append(acquired_other == [False])
            orig_submit(text)

        voice.submit = spy_submit
        api.send_message.side_effect = lambda *_a, **_kw: {"message_id": 11}
        surface._handle_event(TurnTerminal("42", "t2", "completed", final_text="Spoken under lock"))
        voice._pending.join()
        self.assertEqual(lock_held, [True])
        api.send_voice.assert_called_once()
