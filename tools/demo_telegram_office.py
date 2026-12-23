#!/usr/bin/env python3
"""Offline end-to-end PoC demo for `h_ui.surfaces.telegram_office`.

Runs strictly offline using `tools.office_fixture.FakeOffice` + `LoopbackBotApiServer`
+ real `h_ui.office.{Adapter,Controller}` + `OfficeTelegramSurface`, printing a real
recorded Bot API transcript. Zero real Telegram or h-mesh traffic.
"""
from __future__ import annotations

from pathlib import Path
import queue
import sys
import tempfile
import threading
import time
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
if str(ROOT) not in sys.path:
    sys.path.insert(0, str(ROOT))

from h_ui.office import Adapter, Controller
from h_ui.surfaces.telegram.api import TelegramApi
from h_ui.surfaces.telegram_office.surface import OfficeStartGate, OfficeTelegramSurface
from tools.demo_telegram_fixed import LoopbackBotApiServer
from tools.office_fixture import FakeOffice

DEMO_BOT_TOKEN = "424242:OFFLINE_OFFICE_DEMO_TOKEN_NOT_REAL"
DEMO_CHAT_ID = 1001
UNAUTHORIZED_CHAT_ID = 9999


def _fmt_call(method: str, body: dict[str, Any]) -> str:
    if method == "setMyCommands":
        cmds = ", ".join("/" + c["command"] for c in body.get("commands", []))
        return f"  [BOT setMyCommands] {cmds}"
    if method == "sendChatAction":
        return f"  [BOT typing] chat={body.get('chat_id')}"
    if method == "setMessageReaction":
        em = "".join(r.get("emoji", "") for r in body.get("reaction", []))
        return f"  [BOT react {em}] chat={body.get('chat_id')} on msg={body.get('message_id')}"
    if method in ("sendMessage", "editMessageText"):
        tag = "send" if method == "sendMessage" else "edit"
        mode = body.get("parse_mode", "plain")
        rm = body.get("reply_markup") or {}
        extra = ""
        if "inline_keyboard" in rm:
            btns = [b["text"] for row in rm["inline_keyboard"] for b in row]
            extra = f" buttons={btns!r}" if btns else " [buttons cleared]"
        elif "keyboard" in rm:
            extra = f" kb_rows={len(rm['keyboard'])}"
        text = str(body.get("text", "")).replace("\n", " | ")
        return f"  [BOT {tag} msg={body.get('message_id')} ({mode}){extra}] {text}"
    if method == "editMessageReplyMarkup":
        return f"  [BOT clear-buttons msg={body.get('message_id')}]"
    if method == "answerCallbackQuery":
        return f"  [BOT callback ack] {body.get('text', '')!r}"
    return f"  [BOT {method}] {body}"


def run_demo() -> str:
    bot = LoopbackBotApiServer(DEMO_BOT_TOKEN)
    with FakeOffice() as office, tempfile.TemporaryDirectory() as tmp:
        stop = threading.Event()
        events: queue.Queue[Any] = queue.Queue()
        gate = OfficeStartGate()
        api = TelegramApi(DEMO_BOT_TOKEN, stop, api_base=bot.url)
        adapter = Adapter(office.url, office.token)
        controller = Controller(
            adapter,
            chat_id=str(DEMO_CHAT_ID),
            bot_id=api.bot_id,
            state_dir=Path(tmp) / "office",
            emit=events.put,
            timeout_s=5.0,
            before_submit=gate.wait,
        )
        surface = OfficeTelegramSurface(
            api, controller, DEMO_CHAT_ID, events, stop, start_gate=gate, edit_interval=0.05, typing_interval=0.0
        )
        poll_th = threading.Thread(target=surface.run_polling, kwargs={"poll_timeout": 1}, daemon=True)
        poll_th.start()

        lines: list[str] = ["=== h_ui.surfaces.telegram_office Offline PoC Transcript ==="]
        uid = 0
        mid = 500

        def send_user(chat_id: int, text: str) -> int:
            nonlocal uid, mid
            uid += 1
            mid += 1
            bot.updates.put({
                "update_id": uid,
                "message": {"message_id": mid, "chat": {"id": chat_id, "type": "private"}, "from": {"id": chat_id}, "text": text},
            })
            return mid

        def tap(msg_rec: dict[str, Any], label_sub: str) -> None:
            nonlocal uid
            uid += 1
            for row in (msg_rec.get("reply_markup") or {}).get("inline_keyboard", []):
                for btn in row:
                    if label_sub in btn["text"]:
                        bot.updates.put({
                            "update_id": uid,
                            "callback_query": {
                                "id": f"cb-{uid}",
                                "from": {"id": DEMO_CHAT_ID},
                                "message": {"chat": {"id": DEMO_CHAT_ID, "type": "private"}, "message_id": msg_rec["message_id"]},
                                "data": btn["callback_data"],
                            },
                        })
                        return
            raise AssertionError(f"button {label_sub!r} not found in {msg_rec!r}")

        def dump(since: int) -> None:
            for m, b in bot.calls[since:]:
                lines.append(_fmt_call(m, b))

        try:
            bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5.0)
            lines.append("\n--- 0. Startup ---")
            dump(0)

            lines.append(f"\n--- 1. Unauthorized chat ({UNAUTHORIZED_CHAT_ID}) ---")
            s1 = bot.count()
            send_user(UNAUTHORIZED_CHAT_ID, "hello")
            time.sleep(0.15)
            lines.append("  (ignored silently: 0 Bot API calls)" if bot.count() == s1 else "")

            lines.append("\n--- 2. /overview + select alice ---")
            s2 = bot.count()
            send_user(DEMO_CHAT_ID, "/overview")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "alice" in c[1].get("text", ""), since=s2, timeout=5.0)
            send_user(DEMO_CHAT_ID, "/agents alice")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Selected agent: alice." in c[1].get("text", ""), since=s2, timeout=5.0)
            surface.wait_idle(timeout=5.0)
            dump(s2)

            lines.append("\n--- 3. tmux turn: thinking -> 👀 -> Activity (names only) -> first verified reply + later/unsolicited standalone ---")
            s3 = bot.count()
            send_user(DEMO_CHAT_ID, "Check OSPF status")
            bot.wait_for(lambda c: c[0] == "setMessageReaction", since=s3, timeout=5.0)
            sid1 = office.admissions[office.posts[-1][1]][2]["stream_id"]
            office.activity("alice", "Bash")
            time.sleep(0.15)
            office.activity("alice", kind="output")
            time.sleep(0.15)
            office.reply("alice", "Area 0 neighbors are FULL.", in_reply_to=sid1)
            bot.wait_for(lambda c: c[0] in ("sendMessage", "editMessageText") and "Area 0 neighbors are FULL." in c[1].get("text", ""), since=s3, timeout=5.0)
            office.reply("alice", "Second late update from alice.", in_reply_to=sid1)
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Second late update from alice." in c[1].get("text", ""), since=s3, timeout=5.0)
            office.reply("bob", "Unsolicited note from bob.")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Unsolicited note from bob." in c[1].get("text", ""), since=s3, timeout=5.0)
            surface.wait_idle(timeout=5.0)
            dump(s3)

            lines.append("\n--- 4. Lost 202 -> explicit Retry safely (same key) + 410 resync + alert + /usage + confirmed Pause ---")
            s4 = bot.count()
            office.faults.append("lost_202")
            send_user(DEMO_CHAT_ID, "Lost 202 test")
            _, retry_msg = bot.wait_for(
                lambda c: c[0] == "sendMessage" and "Retry safely" in str(c[1].get("reply_markup", "")),
                since=s4,
                timeout=5.0,
            )
            tap(retry_msg, "Retry safely")
            bot.wait_for(lambda c: c[0] == "setMessageReaction", since=s4, timeout=5.0)
            sid2 = office.admissions[office.posts[-1][1]][2]["stream_id"]
            office.reply("alice", "Recovered without duplicate!", in_reply_to=sid2)
            bot.wait_for(lambda c: c[0] in ("sendMessage", "editMessageText") and "Recovered without duplicate!" in c[1].get("text", ""), since=s4, timeout=5.0)

            office.disconnect(stale=True)
            office.alert("bob", kind="stalled")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "stalled" in c[1].get("text", ""), since=s4, timeout=5.0)

            send_user(DEMO_CHAT_ID, "/usage")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "$1.2500" in c[1].get("text", ""), since=s4, timeout=5.0)

            send_user(DEMO_CHAT_ID, "/lifecycle")
            _, lc_pick = bot.wait_for(lambda c: c[0] == "sendMessage" and "Lifecycle" in c[1].get("text", ""), since=s4, timeout=5.0)
            tap(lc_pick, "alice")
            _, lc_act = bot.wait_for(lambda c: c[0] == "sendMessage" and "Choose lifecycle action for alice" in c[1].get("text", ""), since=s4, timeout=5.0)
            tap(lc_act, "Pause")
            _, lc_conf = bot.wait_for(lambda c: c[0] == "sendMessage" and "Confirm: Pause agent alice?" in c[1].get("text", ""), since=s4, timeout=5.0)
            tap(lc_conf, "Confirm Pause")
            bot.wait_for(lambda c: c[0] == "sendMessage" and "Pause queued for alice." in c[1].get("text", ""), since=s4, timeout=5.0)
            surface.wait_idle(timeout=5.0)
            dump(s4)
        finally:
            surface.stop(timeout_s=2.0)
            poll_th.join(timeout=2.0)
            bot.close()

    return "\n".join(lines)


def main() -> int:
    print(run_demo())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
