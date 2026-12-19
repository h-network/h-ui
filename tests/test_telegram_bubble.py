"""Tests for LiveBubble: 👀 receipt, 12-step HTML Activity (M1) + separate plain answer (M2), Stop, segments."""
from __future__ import annotations

import threading
import time
import unittest

from h_ui.surfaces.telegram.api import TelegramError, utf16_len
from h_ui.surfaces.telegram.bubble import EMPTY_MARKUP, MAX_UNITS, LiveBubble


class _Clock:
    def __init__(self) -> None:
        self.now = 100.0

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _RecordingApi:
    def __init__(self, *, fail_reaction: bool = False) -> None:
        self.calls: list[tuple[str, dict]] = []
        self._next_id = 10
        self._fail_reaction = fail_reaction

    def __call__(self, method: str, body: dict):
        self.calls.append((method, dict(body)))
        if method == "setMessageReaction" and self._fail_reaction:
            raise TelegramError(400)
        if method == "sendMessage":
            self._next_id += 1
            return {"message_id": self._next_id}
        return {}


class TelegramBubbleTests(unittest.TestCase):
    def test_no_tool_run_stays_single_plain_bubble_and_receipt_is_best_effort(self):
        clock = _Clock()
        api = _RecordingApi()
        bubble = LiveBubble(api, 11, "Claude", "stop:1", edit_interval=0.0, typing_interval=0, monotonic=clock)
        mid = bubble.start()
        self.assertEqual(mid, 11)
        self.assertTrue(bubble.react_received(505))
        bubble.on_text_delta("s1", "Hello ")
        bubble.on_text_delta("s1", "world")
        bubble.finish("Hello world", outcome="completed", has_output=True)

        self.assertEqual(len([c for c in api.calls if c[0] == "sendMessage"]), 1)
        self.assertFalse(any("parse_mode" in b for _, b in api.calls))
        self.assertEqual(
            [c for c in api.calls if c[0] == "setMessageReaction"],
            [("setMessageReaction", {"chat_id": 11, "message_id": 505, "reaction": [{"type": "emoji", "emoji": "👀"}]})],
        )
        # Denied reaction returns False without raising.
        api_fail = _RecordingApi(fail_reaction=True)
        b2 = LiveBubble(api_fail, 11, "Claude", "stop:2", edit_interval=0.0, typing_interval=0, monotonic=clock)
        self.assertFalse(b2.react_received(505))
        self.assertFalse(b2.react_received(None))

    def test_tool_run_splits_activity_m1_and_plain_answer_m2_with_call_id_and_sliding_window(self):
        clock = _Clock()
        api = _RecordingApi()
        bubble = LiveBubble(
            api, 11, "Claude", "stop:t", edit_interval=0.0, typing_interval=0, max_tool_lines=3, monotonic=clock
        )
        bubble.start()
        bubble.on_text_delta("s1", "Checking files.")
        bubble.on_progress("tool", call_id="c1", name="Read", state="started")
        act_call, ans_call = api.calls[-2:]
        self.assertEqual(act_call[0], "editMessageText")
        self.assertEqual(act_call[1]["parse_mode"], "HTML")
        self.assertEqual(act_call[1]["reply_markup"], EMPTY_MARKUP)
        self.assertIn("2. ⏳ <code>Read</code>", act_call[1]["text"])
        self.assertEqual(ans_call[0], "sendMessage")
        self.assertEqual(ans_call[1]["text"], "Checking files.")
        self.assertNotIn("parse_mode", ans_call[1])
        self.assertTrue(bubble.owns_message(bubble.message_id))
        self.assertTrue(bubble.owns_message(bubble.answer_message_id))

        # Mismatched call_id never completes Read.
        bubble.on_progress("tool", call_id="c2", name="Edit<tag>&\"x\"\nsecret", state="completed")
        self.assertIn("2. ⏳ <code>Read</code>", api.calls[-1][1]["text"])
        self.assertIn("3. ✓ <code>Edit&lt;tag&gt;&amp;&quot;x&quot; secret</code>", api.calls[-1][1]["text"])

        bubble.on_progress("tool", call_id="c1", name="Read", state="completed")
        bubble.on_progress("tool", call_id="c3", name="Bash", state="started")
        self.assertIn("<i>… 1 earlier steps omitted …</i>", api.calls[-1][1]["text"])

        # Post-tool segment replaces pre-tool commentary in M2 (never concatenates).
        bubble.on_text_delta("s2", "All tests pass.")
        self.assertEqual(api.calls[-1][0], "editMessageText")
        self.assertEqual(api.calls[-1][1]["message_id"], bubble.answer_message_id)
        self.assertEqual(api.calls[-1][1]["text"], "All tests pass.")

        bubble.finish("All <b>tests</b> pass.", outcome="completed", has_output=True)
        final_act, final_ans = api.calls[-2:]
        self.assertEqual(final_act[1]["parse_mode"], "HTML")
        self.assertIn("· completed (5 steps)", final_act[1]["text"])
        self.assertIn("5. ✓ ✍️ <i>output produced</i>", final_act[1]["text"])
        self.assertNotIn("parse_mode", final_ans[1])
        self.assertEqual(final_ans[1]["text"], "All <b>tests</b> pass.")
        self.assertEqual(final_ans[1]["reply_markup"], EMPTY_MARKUP)

    def test_new_segment_id_replaces_agui_reconciled_draft_and_muted_activity_stays_plain(self):
        clock = _Clock()
        api = _RecordingApi()
        bubble = LiveBubble(
            api, 11, "mesh-dev", "stop:ag", show_activity=False, edit_interval=0.0, typing_interval=0, monotonic=clock
        )
        bubble.start()
        bubble.on_progress("tool", call_id="c1", name="Bash", state="started")
        bubble.on_text_delta("m1", "Long draft that will be replaced")
        bubble.on_text_replace("m2", "Authoritative reconciled answer")
        bubble.finish("Authoritative reconciled answer", outcome="completed", has_output=True)
        texts = [b["text"] for m, b in api.calls if m in ("sendMessage", "editMessageText")]
        self.assertFalse(any("Bash" in t or "🛠" in t for t in texts))
        self.assertEqual(texts[-1], "Authoritative reconciled answer")
        self.assertNotIn("Long draft", texts[-1])

    def test_stop_clears_button_off_caller_and_preserves_partial_text(self):
        cleared = threading.Event()
        api_calls: list[tuple[str, dict]] = []
        caller_tid = threading.get_ident()
        clear_tids: list[int] = []

        def api(method: str, body: dict):
            api_calls.append((method, dict(body)))
            if method == "sendMessage":
                return {"message_id": 11}
            if method == "editMessageReplyMarkup":
                clear_tids.append(threading.get_ident())
                cleared.set()
            return {}

        bubble = LiveBubble(api, 11, "Claude", "stop:c", edit_interval=5.0, typing_interval=0)
        bubble.start()
        bubble.on_text_delta("s1", "Partial output")
        bubble.mark_stopping()
        self.assertTrue(cleared.wait(timeout=1.5))
        self.assertNotEqual(clear_tids[0], caller_tid)
        bubble.finish(bubble.cancelled_text(), outcome="cancelled", has_output=False)
        self.assertEqual(api_calls[-1][1]["text"], "Partial output\n\n⏹ Stopped.")

    def test_long_stream_tail_preview_and_lossless_utf16_final_split(self):
        clock = _Clock()
        api = _RecordingApi()
        bubble = LiveBubble(api, 11, "Claude", "stop:long", edit_interval=0.0, typing_interval=0, monotonic=clock)
        bubble.start()
        long_text = "a" * 3995 + "😀TAIL_END" + "b" * 100
        bubble.on_text_delta("s1", long_text)
        live = api.calls[-1][1]["text"]
        self.assertTrue(live.startswith("…"))
        self.assertLessEqual(utf16_len(live), MAX_UNITS)
        bubble.finish(long_text, outcome="completed", has_output=True)
        final_edit, follow_up = api.calls[-2:]
        self.assertEqual(final_edit[0], "editMessageText")
        self.assertEqual(follow_up[0], "sendMessage")
        self.assertEqual(final_edit[1]["text"] + follow_up[1]["text"], long_text)

    def test_cancelled_and_failed_mid_tool_mark_steps_and_no_late_edits(self):
        clock = _Clock()
        api_c = _RecordingApi()
        b_c = LiveBubble(api_c, 11, "Claude", "stop:c", edit_interval=0.0, typing_interval=0, monotonic=clock)
        b_c.start()
        b_c.on_progress("tool", call_id="1", name="Bash", state="started")
        b_c.finish("⏹ Stopped.", outcome="cancelled", has_output=False)
        final_act, final_msg = api_c.calls[-2:]
        self.assertIn("· stopped (2 steps)", final_act[1]["text"])
        self.assertIn("2. ⏹ <code>Bash</code>", final_act[1]["text"])
        self.assertNotIn("output produced", final_act[1]["text"])
        self.assertEqual(final_msg[1]["text"], "⏹ Stopped.")

        api_f = _RecordingApi()
        b_f = LiveBubble(api_f, 11, "Claude", "stop:f", edit_interval=0.0, typing_interval=0, monotonic=clock)
        b_f.start()
        b_f.on_progress("tool", call_id="1", name="Bash", state="started")
        b_f.finish("Run failed · vendor_error", outcome="failed", has_output=False)
        final_act_f, final_msg_f = api_f.calls[-2:]
        self.assertIn("· failed (2 steps)", final_act_f[1]["text"])
        self.assertIn("2. ✗ <code>Bash</code>", final_act_f[1]["text"])
        self.assertEqual(final_msg_f[1]["text"], "Run failed · vendor_error")

    def test_400_edit_broken_falls_back_once_and_ambiguous_final_never_duplicates(self):
        clock = _Clock()
        calls: list[tuple[str, dict]] = []

        def api_400(method: str, body: dict):
            calls.append((method, dict(body)))
            if method == "sendMessage":
                return {"message_id": 11}
            if method == "editMessageText":
                raise TelegramError(400)
            return {}

        b = LiveBubble(api_400, 11, "Claude", "stop:b", edit_interval=0.0, typing_interval=0, monotonic=clock)
        b.start()
        b.on_text_delta("s1", "a")
        b.on_text_delta("s1", "b")
        # Only one failed live edit before pausing live edits.
        self.assertEqual(len([c for c in calls if c[0] == "editMessageText"]), 1)
        b.finish("final text", outcome="completed", has_output=True)
        self.assertEqual([c[0] for c in calls[-2:]], ["editMessageText", "sendMessage"])
        self.assertEqual(calls[-1][1]["text"], "final text")

        # Ambiguous network error (code=None) on final edit must NOT send a duplicate message.
        calls2: list[tuple[str, dict]] = []

        def api_ambig(method: str, body: dict):
            calls2.append((method, dict(body)))
            if method == "sendMessage":
                return {"message_id": 22}
            if method == "editMessageText":
                raise TelegramError(None)
            return {}

        b2 = LiveBubble(api_ambig, 11, "Claude", "stop:a", edit_interval=5.0, typing_interval=0, monotonic=clock)
        b2.start()
        with self.assertRaises(TelegramError):
            b2.finish("authoritative", outcome="completed", has_output=True)
        self.assertEqual(len([c for c in calls2 if c[0] == "sendMessage"]), 1)

    def test_two_thousand_throttled_deltas_stay_fast_and_preserve_final_fidelity(self):
        clock = _Clock()
        api = _RecordingApi()
        bubble = LiveBubble(api, 11, "Claude", "stop:perf", edit_interval=10.0, typing_interval=0, monotonic=clock)
        bubble.start()
        t0 = time.monotonic()
        for i in range(2000):
            bubble.on_text_delta("s1", f"d{i} ")
        self.assertLess(time.monotonic() - t0, 1.0)
        bubble.finish("exact final", outcome="completed", has_output=True)
        self.assertEqual(api.calls[-1][1]["text"], "exact final")


if __name__ == "__main__":
    unittest.main()
