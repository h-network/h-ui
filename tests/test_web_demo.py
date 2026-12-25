"""Offline demo checks. Never bind a LAN address during the suite."""
from contextlib import closing
import http.client
import json
import os
import select
import socket
import ssl
import subprocess
import sys
import tempfile
import unittest

from h_ui.surfaces.web.policy import Config
from tests.test_web_gateway import BASE, Browser, ROOT, SESSION, bind, environment, until
from tools.demo_web import launch_web_demo
from tools.web_demo_server import DemoServer, TLSRequired, demo_address

LAN_BIND = "172.16.1.79:8787"


class DemoPolicy(unittest.TestCase):
    def test_literal_scope_and_product_isolation(self):
        for bad in ("0.0.0.0:8000", "[::]:8000", "localhost:8000", "example.org:8080",
                    "172.16.1.79", "172.16.1.79:7999", "172.16.1.79:9000", "172.16.1.79:08888",
                    "172.16.2.1:8080", "172.16.1.255:8080", "172.16.0.0:8000",
                    "0:8080", "127.0.0.1:0", "[::1%lo]:8080", "127.0.0.1:80/"):
            with self.assertRaises(ValueError):
                with launch_web_demo(demo_bind=bad):
                    self.fail("unsafe bind")
        self.assertEqual(demo_address(LAN_BIND, tls=True), ("172.16.1.79", 8787))
        self.assertEqual(demo_address("[::1]:8000"), ("::1", 8000))
        env = environment("/tmp", "http://127.0.0.1:8765", "test-token")
        env["H_UI_WEB_BIND"] = LAN_BIND
        with self.assertRaises(ValueError):
            Config.load(env)
        with self.assertRaises(ValueError):
            with launch_web_demo(bind=LAN_BIND):
                self.fail("loopback bind enabled LAN")
        result = subprocess.run([sys.executable, "-m", "h_ui.surfaces.web"], cwd=ROOT, env=env,
                                capture_output=True, timeout=5)
        self.assertEqual((result.returncode, result.stdout, result.stderr), (2, b"", b""))

    def test_no_missing_or_blank_child_credentials(self):
        with tempfile.TemporaryDirectory() as work:
            for name in ("BACKEND_TOKEN", "H_UI_WEB_LAUNCH_TOKEN"):
                for bad in (None, ""):
                    env = environment(work, "http://127.0.0.1:8765", "test-token")
                    if bad is None:
                        del env[name]
                    else:
                        env[name] = bad
                    with self.assertRaises((ValueError, KeyError)):
                        Config.for_listener(env, demo_address(LAN_BIND, tls=True))

    def test_lan_requires_tls_before_starting_fixture(self):
        with self.assertRaises(TLSRequired):
            with launch_web_demo(demo_bind=LAN_BIND):
                self.fail("plaintext LAN listener")
        result = subprocess.run([sys.executable, "-s", "tools/demo_web.py", "--demo-bind", LAN_BIND],
                                cwd=ROOT, env={}, capture_output=True, timeout=5)
        self.assertEqual(result.returncode, 2)
        self.assertFalse(result.stdout)
        self.assertIn(b"Non-loopback --demo-bind requires --tls", result.stderr)

    def test_demo_peer_and_read_policy(self):
        server = object.__new__(DemoServer)
        server.lan = True
        self.assertTrue(server.allowed_peer("172.16.0.2"))
        self.assertFalse(server.allowed_peer("172.16.2.1"))
        self.assertFalse(server.allowed_peer("::1"))
        self.assertFalse(server.same_origin_read(None, None))
        self.assertTrue(server.same_origin_read("same-origin", None))

    def test_attachment_demo_exposes_upload_output_and_history_states(self):
        target = bind()
        with launch_web_demo(bind=target, attachment_demo=True) as demo:
            browser = Browser(target)
            browser.login(demo.launch_token)
            initial = browser.snapshot()
            self.assertIn("attachments", initial["snapshot"]["effective_actions"])

            history = browser.call(BASE + "history?limit=5")
            recent = history["exchanges"][0]["attachments"]
            older_page = browser.call(BASE + "history?limit=5&before=" + history["next_cursor"])
            older = older_page["exchanges"][0]["attachments"][0]
            self.assertEqual(len(recent), 2)
            self.assertEqual(older["filename"], "evicted-export.html")
            with browser.open(BASE + "attachments/" + older["attachment_id"]) as response:
                self.assertEqual(response.status, 404, response.read())

            headers = {"Content-Type": "application/octet-stream",
                       "X-H-UI-Filename": "demo-retry-me.bin"}
            failed = browser.open(BASE + "attachments", b"x", method="POST", headers=headers)
            self.assertEqual(failed.status, 503)
            failed.read()
            retried = browser.open(BASE + "attachments", b"x", method="POST", headers=headers)
            self.assertEqual(retried.status, 201)
            staged = json.loads(retried.read())
            before = browser.snapshot()
            sent = browser.call(BASE + "send", {"text": "show the file cards", "revision": before["snapshot"]["revision"],
                                                  "dedup_key": "1234567890abcdef1234567890abcdef",
                                                  "attachment_ids": [staged["attachment_id"]]}, status=202)
            with browser.stream(before["cursor"]) as events:
                terminal = until(events)[-1][2]
            self.assertEqual(terminal["turn_id"], sent["turn_id"])
            self.assertEqual(len(terminal["attachments"]), 2)
            self.assertEqual(terminal["attachment_error"], "too_many_files")

    def test_office_attachment_demo_exposes_conversations_and_file_admission(self):
        target = bind()
        with launch_web_demo(bind=target, attachment_demo=True, office_demo=True) as demo:
            browser = Browser(target)
            browser.login(demo.launch_token)
            snap = browser.call("/api/connections/office/snapshot")
            self.assertIn("attachments", snap["actions"])
            files = browser.call("/api/connections/office/conversations?limit=25")
            self.assertTrue(any(message.get("attachments") for message in files["messages"]))
            item = browser.open("/api/connections/office/attachments", b"demo file", method="POST", headers={
                "Content-Type": "application/octet-stream", "X-H-UI-Filename": "demo.bin",
            })
            self.assertEqual(item.status, 201)
            ref = json.loads(item.read())
            state = browser.call("/api/connections/office/snapshot")
            sent = browser.call("/api/connections/office/attachment", {
                "agent": "alice", "attachment_id": ref["attachment_id"],
                "revision": state["revision"], "dedup_key": "1234567890abcdef1234567890abcdef",
            }, status=202)
            self.assertEqual(sent["phase"], "admitted")

    def test_swap_demo_exposes_grant_inflight_and_failed_delivery_states(self):
        target = bind()
        with launch_web_demo(bind=target, office_demo=True, swap_demo=True) as demo:
            browser = Browser(target)
            browser.login(demo.launch_token)
            snapshot = browser.call("/api/connections/office/snapshot")
            self.assertIn("switch_port", snapshot["actions"])
            switching = [agent for agent in snapshot["agents"] if agent.get("switching")]
            self.assertEqual(len(switching), 3)
            self.assertTrue(all("switch_port" in agent["actions"] for agent in switching))
            expected = {"alice": "drain_timeout", "bob": "invalid_state", "eve": "host_error"}
            for agent in switching:
                result = browser.call("/api/connections/office/delivery?stream_id=" + agent["switching"]["stream_id"])
                self.assertEqual((result["state"], result["reason"]), ("failed", expected[agent["name"]]))
                refreshed = browser.call("/api/connections/office/snapshot")
                current = next(item for item in refreshed["agents"] if item["name"] == agent["name"])
                self.assertEqual(current["port_type"], agent["switching"]["from_port"] if "from_port" in agent["switching"] else agent["port_type"])


@unittest.skipUnless(os.environ.get("H_UI_AGENT_SOURCE"), "requires scripted single-serve")
class ScriptedDemo(unittest.TestCase):
    def test_https_cookie_host_origin_and_launch(self):
        target = bind()
        with launch_web_demo(demo_bind=target, tls=True) as demo:
            self.assertEqual(demo.origin, "https://" + target)
            # Trust only the just-created, disposable loopback certificate.
            cert = ssl.get_server_certificate(("127.0.0.1", int(target.split(":")[1])), timeout=3)
            ctx = ssl.create_default_context(cadata=cert)
            def post(payload, **overrides):
                headers = {"Host": target, "Content-Type": "application/json", "Origin": demo.origin, **overrides}
                with closing(http.client.HTTPSConnection(target, context=ctx, timeout=4)) as c:
                    c.request("POST", SESSION, json.dumps(payload), headers)
                    with c.getresponse() as r:
                        r.read()
                        return r.status, r.getheader("Set-Cookie", "")
            self.assertEqual(post({})[0], 400)
            self.assertEqual(post({"launch_token": ""})[0], 401)
            valid = {"launch_token": demo.launch_token}
            self.assertEqual(post(valid, Origin="http://" + target)[0], 403)
            self.assertEqual(post(valid, Host="localhost")[0], 403)
            status, cookie = post(valid)
            self.assertEqual(status, 200)
            self.assertTrue(all(k in cookie for k in ("Secure", "SameSite=Strict", "HttpOnly")))
            self.assertEqual(post(valid)[0], 401)

    def test_cli_prints_once_timeout_and_sigterm(self):
        for expiry in (True, False):
            target = bind()
            cmd = [sys.executable, "-s", "tools/demo_web.py", "--demo-bind", target]
            if expiry:
                cmd.extend(["--max-minutes", ".005"])
            with subprocess.Popen(cmd, cwd=ROOT, stdout=subprocess.PIPE, stderr=subprocess.PIPE) as proc:
                try:
                    self.assertTrue(select.select([proc.stdout], [], [], 20)[0])
                    first = proc.stdout.readline()
                    self.assertTrue(b"plain HTTP" in first and b"scripted" in first)
                    launch = proc.stdout.readline()
                    self.assertTrue(b"http://" + target.encode() + b"/#launch=" in launch)
                    if not expiry:
                        proc.terminate()
                    out, err = proc.communicate(timeout=10)
                    self.assertEqual(proc.returncode, 0)
                    self.assertFalse(err)
                    self.assertEqual((first + launch + out).count(b"#launch="), 1)
                finally:
                    if proc.poll() is None:
                        proc.terminate()
                        proc.wait(timeout=10)
            with socket.socket() as sock:
                self.assertNotEqual(sock.connect_ex(("127.0.0.1", int(target.split(":")[1]))), 0)
