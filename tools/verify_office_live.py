"""Opt-in disposable office checks. Only the Bot API is simulated."""
from __future__ import annotations

import argparse
from contextlib import contextmanager
import hashlib
import os
from pathlib import Path
import queue
import secrets
import shlex
import ssl
import subprocess
import sys
import tempfile
import threading
import time

from h_ui.office import Adapter, Controller, OfficeError
from h_ui.surfaces.telegram.api import TelegramApi
from h_ui.surfaces.telegram_office.surface import OfficeStartGate, OfficeTelegramSurface
from tools.demo_telegram_fixed import LoopbackBotApiServer

CHAT = 1001
FILE_BYTES = 10 * 1024 * 1024
LAB = os.environ.get("H_UI_TEST_OFFICE_URL", "").rstrip("/")


def check(ok, label):
    print("PASS" if ok else "FAIL", label, flush=True)
    if not ok:
        raise AssertionError


def wait(predicate, seconds=10):
    until = time.monotonic() + seconds
    while time.monotonic() < until:
        if predicate():
            return True
        time.sleep(.05)
    return False


def credentials(root, device):
    cert = root / "api.crt"
    auth = root / ("device.env" if device else "operator.env")
    if root.stat().st_mode & 0o077 or auth.stat().st_mode & 0o077:
        raise ValueError
    pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
    if not secrets.compare_digest(pin, (root / "pin.txt").read_text().strip()):
        raise ValueError
    env = dict(s.split("=", 1) for s in shlex.split(auth.read_text(), comments=True) if "=" in s)
    if not LAB.startswith("https://") or env["API_URL"].rstrip("/") != LAB:
        raise ValueError
    return env["DEVICE_TOKEN" if device else "API_TOKEN"], str(cert)


class Observed(Adapter):
    """Count actual responses without retaining request bodies, headers or URLs."""
    def __init__(self, *args, **kwargs):
        self.opened, self.errors, self.events = [], [], []
        super().__init__(*args, **kwargs)

    @contextmanager
    def _open(self, path, **kwargs):
        route = path.partition("?")[0]
        try:
            with super()._open(path, **kwargs) as result:
                self.opened.append(route)
                yield result
        except OfficeError as exc:
            self.errors.append((route, exc.status))
            raise

    def stream(self, path, after, **options):
        for kind, item in super().stream(path, after, **options):
            self.events.append(kind)
            yield kind, item


def update(uid, body, who=CHAT, kind="private"):
    return {"update_id": uid, "message": {"chat": {"id": who, "type": kind},
            "from": {"id": who}, "message_id": uid, "text": body}}


class Lab:
    def __init__(self, root, *, device=False, timeout=60, stale=False, replay=False):
        token, cert = credentials(root, device)
        self.api = Observed(LAB, token, cert, participant="api" if device else "telegram")
        self.tmp = tempfile.TemporaryDirectory()
        self.stop, self.events = threading.Event(), []
        self.uid = 100
        self.bot_token = "127001:" + secrets.token_urlsafe(24)
        self.bot = LoopbackBotApiServer(self.bot_token)
        transport = TelegramApi(self.bot_token, self.stop, api_base=self.bot.url)
        q, gate = queue.Queue(), OfficeStartGate()

        def emit(event):
            self.events.append(event)
            q.put(event)

        self.core = Controller(self.api, chat_id=str(CHAT), bot_id=transport.bot_id,
                               state_dir=Path(self.tmp.name) / "office", timeout_s=timeout,
                               emit=emit, before_submit=gate.wait)
        if replay:
            self.core.data["alerts"] = "0-0"
        if stale:
            self.core.data["events"] = "1-0"  # Earlier than any retained event in this office.
            self.core.first_snapshot = False
        self.surface = OfficeTelegramSurface(transport, self.core, CHAT, q, self.stop, start_gate=gate,
                                             edit_interval=.1, typing_interval=0)
        self.thread = threading.Thread(target=self.surface.run_polling, kwargs={"poll_timeout": 1}, daemon=True)

    def __enter__(self):
        snap = self.core.snapshot()
        ports = {a.name: a.port_type for a in snap.agents}
        expected = {"lead": "headless", "reviewer": "headless", "coder": "headless", "pane": "tmux"}
        check(ports in (expected, dict(expected, pane2="tmux")), "expected disposable roster")
        check(snap.selected_agent == snap.lead == "pane" and "pane" not in snap.retirable, "lead landing")
        self.thread.start()
        self.bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=5)
        return self

    def __exit__(self, *args):
        self.surface.stop(timeout_s=3)
        self.thread.join(3)
        self.bot.close()
        self.tmp.cleanup()
        print("OBSERVED", {k: self.api.events.count(k) for k in set(self.api.events)},
              "HTTP statuses", [code for _, code in self.api.errors if code], flush=True)

    def send(self, body):
        self.uid += 1
        self.bot.updates.put(update(self.uid, body))
        return self.uid

    def tap(self, record, label):
        rows = record["reply_markup"]["inline_keyboard"]
        button = next(b for row in rows for b in row if label in b["text"])
        self.uid += 1
        self.bot.updates.put({"update_id": self.uid, "callback_query": {
            "id": str(self.uid), "from": {"id": CHAT}, "data": button["callback_data"],
            "message": {"message_id": record["message_id"], "chat": {"id": CHAT, "type": "private"}}}})

    def output(self, fragment, since=0, seconds=10):
        return self.bot.wait_for(lambda c: c[0] in ("sendMessage", "editMessageText")
                                 and fragment in c[1].get("text", ""), since=since, timeout=seconds)[1]

    def receipt(self, mid, timeout=15):
        self.bot.wait_for(lambda c: c[0] == "setMessageReaction" and c[1]["message_id"] == mid,
                          timeout=timeout)
        check(sum(m == "setMessageReaction" and b["message_id"] == mid for m, b in self.bot.calls) == 1,
              "one prompt receipt")

    def command(self, cmd, match):
        since = self.bot.count()
        self.send(cmd)
        result = self.output(match, since)
        check(True, cmd)
        return result

    def stop_button(self):
        return self.bot.wait_for(lambda c: c[0] == "sendMessage"
                                 and "Stop" in str(c[1].get("reply_markup", {})))[1]

    def stale_stop(self, bubble, expected):
        self.tap(bubble, "Stop")
        self.bot.wait_for(lambda c: c[0] == "answerCallbackQuery"
                          and c[1].get("callback_query_id") == str(self.uid)
                          and c[1].get("text") in ("Expired.", "Already finished."))
        check(sum(p.endswith("/cancel") for p in self.api.opened) == expected, "stale Stop inert")

    def headless(self):
        marker = "HUI-" + secrets.token_hex(4)
        mid = self.send("@coder Reply with exactly " + marker + ". No tools or other actions.")
        self.receipt(mid)
        self.command("/delivery", "Delivery status")
        check(wait(lambda: any(e.kind == "reply" and e.prompt_ref == mid and marker in e.text
                               for e in self.events), 70), "headless verified reply")
        self.output(marker)
        check("run" in self.api.events, "owned run activity stream")
        self.stale_stop(self.stop_button(), 0)

    def pane(self):
        first, second = ("HUI-" + secrets.token_hex(4) for _ in range(2))
        one = self.send("Please reply to this message via the indicated reply command with " + first +
                        " only. No other actions.")
        two = self.send("Please reply to this message via the indicated reply command with " + second +
                        " only. No other actions.")
        self.receipt(one)
        self.receipt(two)
        self.output("Superseded")
        check([e.prompt_ref for e in self.events if e.kind == "accepted"] == [one, two], "FIFO receipts")
        check(wait(lambda: "/agents/pane/activity/stream" in self.api.opened), "newest activity watcher")
        check(wait(lambda: any(e.code == "timeout" and e.prompt_ref == two for e in self.events), 12),
              "bounded wait for silent or late reply")
        check(wait(lambda: "activity" in self.api.events, 5), "activity frames")
        check(not any(e.kind in ("reply", "message") and e.prompt_ref in (one, two)
                      for e in self.events), "no invented reply")
        self.command("/delivery", "Delivery status")

    def late(self):
        check(self.api.agent("pane2")["port_type"] == "tmux", "replying target")
        marker = "HUI-" + secrets.token_hex(4)
        mid = self.send("@pane2 Please use the supplied reply command with its --reply-to option "
                        "to send exactly " + marker + " to telegram. No other actions.")
        self.receipt(mid)
        check(wait(lambda: any(e.code == "timeout" and e.prompt_ref == mid for e in self.events)),
              "closed local wait before reply")
        check(wait(lambda: any(e.kind == "message" and marker in e.text and e.prompt_ref == mid
                               for e in self.events), 130), "late reply associated by verified reference")
        self.output(marker)
        check(self.core.snapshot().selected_agent == "pane", "override leaves lead selected")

    def device(self):
        snap = self.core.snapshot()
        check(snap.role == "device" and not snap.can_broadcast and not snap.retirable and not snap.accounts
              and not snap.office_grants.intersection({"agents_admin", "providers", "broadcast", "coops"}),
              "device projects restricted actions")
        for path in ("/providers", "/coops", "/agents/pane/dead"):
            try:
                self.api._json(path)
            except OfficeError as exc:
                check(exc.status == 403, path + " forbidden by server")
            else:
                raise AssertionError
        self.command("/lifecycle", "not permitted")
        self.command("/dead", "not permitted")
        self.command("/accounts", "unavailable")
        self.command("/board all", "Task Board")
        check(not self.core.data["sends"] and not self.core.data["control"], "no device write")

    def read(self):
        self.command("/overview", "Office Overview")
        self.command("/board", "Task Board")
        self.command("/board all", "Task Board")
        self.command("/alerts", "watchdog alerts")
        self.command("/status", "Queues")
        check(self.core.snapshot().selected_agent == "pane", "nonsticky reads")

    def _delivery(self, mid):
        accepted = [e for e in self.events if e.kind == "accepted" and e.prompt_ref == mid]
        check(len(accepted) == 1 and accepted[0].agent == "pane2", "one admission to pane2")
        return accepted[0].stream_id

    def inbound(self):
        check(self.api.agent("pane2")["paused"] is False, "unpaused upload target")
        self.bot.files["boundary"] = ("docs/inbound.bin", b"X" * FILE_BYTES)
        self.uid += 1
        item = update(self.uid, "")
        del item["message"]["text"]
        item["message"].update(
            document=dict(file_id="boundary", file_name="hui-inbound.bin",
                          file_size=FILE_BYTES, mime_type="application/octet-stream"),
            caption="@pane2 File delivery check only. No action needed. Do not open the file.")
        self.bot.updates.put(item)
        self.receipt(self.uid, timeout=40)
        sid = self._delivery(self.uid)
        check(wait(lambda: self.api.delivery(sid).state == "delivered", 30), "10 MiB upload delivered")
        self.command("/delivery", "Delivery status")
        check(self.core.snapshot().selected_agent == "pane", "upload override left selection intact")

    def outbound(self):
        check(wait(lambda: "/events/stream" in self.api.opened), "ready for reviewer file and following text")
        text = "reviewer: hui-after-file"
        check(wait(lambda: any(m == "sendMessage" and b.get("text") == text for m, b in self.bot.calls),
                   180), "reviewer text received")
        files = [i for i, (method, body) in enumerate(self.bot.calls) if method == "sendDocument"]
        messages = [i for i, (method, body) in enumerate(self.bot.calls)
                    if method == "sendMessage" and body.get("text") == text]
        check(len(files) == len(messages) == 1 and files[0] < messages[0], "one file then one text")
        upload = self.bot.calls[files[0]][1]
        boundary = upload["content_type"].split("boundary=")[1].encode("ascii")
        parts = upload["raw"].split(b"--" + boundary)
        documents = [part for part in parts if b'name="document"' in part]
        check(len(documents) == 1, "one document field")
        header, _, data = documents[0].partition(b"\r\n\r\n")
        check(b'filename="hui-boundary.bin"' in header and b"application/octet-stream" in header,
              "outbound basename and MIME")
        check(data == b"X" * FILE_BYTES + b"\r\n", "all 10 MiB match")
        check(any(e.kind == "attachment" and e.agent == "reviewer" for e in self.events),
              "verified colleague mailbox source")

    @contextmanager
    def _paused(self, agent):
        def paused():
            return self.api.agent(agent).get("paused")

        def change(verb):
            menu = self.command("/lifecycle", "Lifecycle")
            index = self.bot.count()
            self.tap(menu, agent)
            self.tap(self.output("Choose lifecycle action for " + agent, index), verb)
            confirm = self.output("Confirm: " + verb, index)
            check(paused() is (verb == "Resume"), "no effect before confirmation")
            self.tap(confirm, "Confirm " + verb)
            check(wait(lambda: paused() is (verb == "Pause")), verb + " verified")

        check(paused() is False, "initially unpaused")
        try:
            change("Pause")
            yield
        finally:
            if paused():
                change("Resume")
            check(paused() is False, "unpaused after test")

    def lifecycle(self):
        with self._paused("reviewer"):
            pass

    def paused(self):
        agent = "pane2"
        check(self.api.agent(agent)["depths"]["ingress"] == 0, "empty initial ingress")
        ids = []
        tag = secrets.token_hex(4)
        with self._paused(agent):
            for number in (1, 2):
                start = self.bot.count()
                mid = self.send(f"@pane2 Queue check {tag} item {number}. No action needed.")
                self.receipt(mid)
                self.output("queued until resume", since=start)
                ids.append(self._delivery(mid))
            self.output("Superseded")
            check(len(set(ids)) == 2, "independent admissions")
            check(wait(lambda: self.api.agent(agent)["depths"]["ingress"] == 2), "both held in ingress")
            check(all(self.api.delivery(sid).state == "queued" for sid in ids), "both queued while paused")
            forwarded = [row["stream_id"] for row in self.api.pages("/messages")
                         if row.get("source") == "telegram" and row.get("destination") == agent
                         and row.get("stream_id") in ids]
            check(forwarded == ids, "office feed order matches prompt order")
        check(wait(lambda: all(self.api.delivery(sid).state == "delivered" for sid in ids), 40),
              "both delivered after resume")
        check(self.api.agent(agent)["depths"]["ingress"] == 0, "final ingress empty")

    def cancel(self):
        mid = self.send("@coder Write a numbered list of 120 short weather words. Use no tools.")
        self.receipt(mid)
        check(wait(lambda: "run" in self.api.events), "live run in progress")
        bubble = self.stop_button()
        self.tap(bubble, "Stop")
        check(wait(lambda: any(p.endswith("/cancel") for p in self.api.opened)), "server accepted Stop")
        check(wait(lambda: any(e.kind == "ended" and e.code == "cancelled" for e in self.events), 30),
              "terminal cancellation")
        self.stale_stop(bubble, 1)

    def resync(self):
        check(wait(lambda: any(e.code == "resync" for e in self.events)), "completed snapshot recovery")
        check(("/events/stream", 410) in self.api.errors, "expired cursor rejected by office")
        check(wait(lambda: "/events/stream" in self.api.opened), "resumed mixed stream")
        check("/messages" in self.api.opened and "/alerts" in self.api.opened, "feed and alert snapshots")
        check(not self.core.data["sends"], "no replay")
        self.read()

    def restart(self):
        check(wait(lambda: "/events/stream" in self.api.opened), "ready for restart")
        check(wait(lambda: self.api.opened.count("/events/stream") >= 2, 150), "reconnected after restart")
        self.read()

    def alerts(self):
        check(wait(lambda: "/events/stream" in self.api.opened), "ready for watchdog")
        check(wait(lambda: any(e.kind == "alert" for e in self.events), 160), "watchdog push")
        self.output("Alert (")
        self.command("/alerts", "Recent watchdog alerts")


def pairing(root, source):
    """Run the actual pairing and launch helpers, in sequence with one poller."""
    token, cert = credentials(root, False)
    office = Adapter(LAB, token, cert).discover(startup=True).office
    pod, tenant = office.split("/")
    bot_token = "127001:" + secrets.token_urlsafe(24)
    bot = LoopbackBotApiServer(bot_token)

    class PairBot(bot._httpd.RequestHandlerClass):
        def do_GET(self):
            if self.path != f"/bot{bot_token}/getMe":
                self._reply(404, {"ok": False})
                return
            self._reply(200, {"ok": True, "result": {"username": "office_check_bot", "is_bot": True}})

    bot._httpd.RequestHandlerClass = PairBot
    try:
        with tempfile.TemporaryDirectory() as tmp:
            env = dict(HOME=tmp, H_MESH_STATE_DIR=tmp, TELEGRAM_API_BASE=bot.url,
                       POD=pod, TENANT=tenant, LANG="C.UTF-8", PATH=os.environ["PATH"],
                       PYTHONDONTWRITEBYTECODE="1")
            args = [sys.executable, "-u", "-m", "services.telegram_pairing",
                    "--token-stdin", "--timeout", "8", "--poll-step", "1"]
            cwd = source.resolve() / "h-app"
            with subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                  stderr=subprocess.PIPE, text=True) as proc:
                proc.stdin.write(bot_token + "\n")
                proc.stdin.flush()
                line = next((line for line in proc.stdout if line.strip().startswith("/start ")), "")
                check(bool(line), "launcher pairing challenge")
                bot.updates.put(update(1, line.strip(), who=-1, kind="group"))
                bot.updates.put(update(2, "/start wrong", who=CHAT + 1))
                bot.updates.put(update(3, line.strip()))
                check(proc.wait(timeout=12) == 0, "private nonce pairing")
            saved = Path(tmp) / tenant / "env"
            check(saved.stat().st_mode & 0o777 == 0o600, "private pairing file")
            values = dict(s.split("=", 1) for s in shlex.split(saved.read_text(), comments=True) if "=" in s)
            check(values["TELEGRAM_ALLOWED_CHAT_IDS"] == str(CHAT), "only matched chat granted")
            env.update(values, API_URL=LAB, API_TOKEN=token, API_CA_CERT=str(Path(cert).resolve()),
                       H_UI_PATH=str(Path(__file__).resolve().parents[1]))
            with subprocess.Popen([sys.executable, "-u", "-m", "services.telegram_hui"], cwd=cwd, env=env,
                                  stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                try:
                    bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=10)
                    bot.updates.put(update(4, "/overview", who=CHAT+1))
                    bot.updates.put(update(5, "/overview"))
                    bot.wait_for(lambda c: c[0] == "sendMessage" and "Office Overview" in c[1].get("text", ""))
                    check(all(str(b["chat_id"]) == str(CHAT) for _, b in bot.calls if "chat_id" in b),
                          "launched chat access gate and live roster")
                    proc.terminate()
                    out, err = proc.communicate(timeout=6)
                    check(proc.returncode == 0 and not any(x.encode() in out+err for x in (token, bot_token)),
                          "clean isolated shutdown")
                finally:
                    if proc.poll() is None:
                        proc.kill()
    finally:
        bot.close()


def launcher(root, source):
    """Check the host's exported contract and actual isolated child, using a local Bot API."""
    token, cert = credentials(root, False)
    office = Adapter(LAB, token, cert, participant="telegram").discover(startup=True).office
    _launcher_checks(source, LAB, token, str(Path(cert).resolve()), office)


def _launcher_checks(source, url, token, cert, office):
    pod, tenant = office.split("/")
    bot_token = "127001:" + secrets.token_urlsafe(24)
    bot = LoopbackBotApiServer(bot_token)
    try:
        with tempfile.TemporaryDirectory() as tmp:
            helper = Path(tmp, "voice.py")
            helper.write_text("raise SystemExit(1)\n")
            helper.chmod(0o400)
            link = Path(tmp, "link.py")
            link.symlink_to(helper)
            env = dict(HOME=tmp, H_MESH_STATE_DIR=tmp, TELEGRAM_API_BASE=bot.url,
                       POD=pod, TENANT=tenant, LANG="C.UTF-8", PATH=os.environ["PATH"],
                       TELEGRAM_BOT_TOKEN=bot_token, TELEGRAM_CHAT_ID=str(CHAT),
                       API_URL=url, API_TOKEN=token, H_UI_OFFICE_PARTICIPANT="telegram",
                       H_UI_PATH=str(Path(__file__).resolve().parents[1]), NO_ALERT_PUSH="1",
                       TELEGRAM_VOICE_HELPER=str(helper), TELEGRAM_VOICE_DIR=tmp)
            if cert:
                env["API_CA_CERT"] = cert
            cwd = source.resolve() / "h-app"
            args = [sys.executable, "-I", "-B", "-u", "-c",
                    "import sys,runpy; sys.path.insert(0,sys.argv[1]); "
                    "runpy.run_module('services.telegram_hui',run_name='__main__')", str(cwd)]
            probe = """
import os, sys
sys.path.insert(0, sys.argv[1])
from services.telegram_hui import build_hui_env, build_hui_argv
sys.path.insert(0, os.environ["H_UI_PATH"])
from h_ui.surfaces.telegram_office.config import load_office_config
assert "-I" in build_hui_argv(os.environ)
for flag in ("0", "1"):
    child = build_hui_env(dict(os.environ, NO_ALERT_PUSH=flag), pod=os.environ["POD"], tenant=os.environ["TENANT"])
    assert not {"API_TOKEN", "TELEGRAM_ALERT_CHAT_IDS", "NO_ALERT_PUSH"} & child.keys()
    cfg = load_office_config(child)
    assert cfg.alert_push == (flag == "0") and cfg.participant == "telegram"
    assert cfg.scope == os.environ["POD"] + "/" + os.environ["TENANT"]
    assert cfg.allowed_chat_id == int(os.environ["TELEGRAM_CHAT_ID"])
    assert str(cfg.voice_helper) == os.environ["TELEGRAM_VOICE_HELPER"]
    assert str(cfg.voice_dir) == os.environ["TELEGRAM_VOICE_DIR"]
"""
            result = subprocess.run([*args[:5], probe, str(cwd)], cwd=cwd, env=env,
                                    stdin=subprocess.DEVNULL, capture_output=True, timeout=10)
            check(result.returncode == 0, "isolated host export, scope, participant, chat fallback, alert flags and voice")
            for label, bad in (
                ("multiple chats", {"TELEGRAM_ALLOWED_CHAT_IDS": "1001,1002"}),
                ("padded chat", {"TELEGRAM_ALLOWED_CHAT_IDS": " 1001"}),
                ("short bot secret", {"TELEGRAM_BOT_TOKEN": "127001:short"}),
                ("reserved participant", {"H_UI_OFFICE_PARTICIPANT": "host"}),
                ("non-HTTP test endpoint", {"TELEGRAM_API_BASE": bot.url.replace("http:", "https:")}),
                ("empty query", {"TELEGRAM_API_BASE": bot.url + "?"}),
                ("symlink helper", {"TELEGRAM_VOICE_HELPER": str(link)}),
            ):
                result = subprocess.run(args, cwd=cwd, env={**env, **bad}, stdin=subprocess.DEVNULL,
                                        capture_output=True, timeout=8)
                check(result.returncode == 2 and bot.count() == 0 and not any(
                    x.encode() in result.stdout + result.stderr for x in (token, bot_token)),
                    "rejected before polling: " + label)
            with subprocess.Popen(args, cwd=cwd, env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                try:
                    bot.wait_for(lambda c: c[0] == "setMyCommands", timeout=20)
                    bot.updates.put(update(1, "/voice"))
                    bot.updates.put(update(2, "/overview"))
                    for phrase in ("Voice replies are on.", "Office Overview"):
                        bot.wait_for(lambda c: c[0] == "sendMessage" and phrase in c[1].get("text", ""))
                    check(True, "real child accepts 0400 helper and renders roster")
                    proc.terminate()
                    out, err = proc.communicate(timeout=6)
                    check(proc.returncode == 0 and not any(x.encode() in out + err for x in (token, bot_token)),
                          "clean isolated shutdown")
                finally:
                    if proc.poll() is None:
                        proc.kill()
    finally:
        bot.close()


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--bundle", type=Path, required=True)
    parser.add_argument("--source", type=Path)
    parser.add_argument("case", choices=["pairing", "headless", "pane", "late", "device", "read", "lifecycle", "cancel", "resync", "restart", "alerts",
                                         "paused", "inbound", "outbound", "launcher"])
    args = parser.parse_args()
    if args.case in ("pairing", "launcher"):
        if not args.source:
            parser.error("a trusted --source checkout is required")
        return (pairing if args.case == "pairing" else launcher)(args.bundle, args.source)
    with Lab(args.bundle, device=args.case == "device", stale=args.case == "resync", replay=args.case == "alerts",
             timeout={"pane": 3, "late": .3}.get(args.case, 60)) as lab:
        getattr(lab, args.case)()


if __name__ == "__main__":
    try:
        main()
    except Exception as exc:
        # Never print an upstream message, Bot API call log, or URL on failure.
        print("FAILED", type(exc).__name__, getattr(exc, "code", ""), getattr(exc, "status", ""),
              "line", __import__("traceback").extract_tb(exc.__traceback__)[-1].lineno)
        sys.exit(1)
