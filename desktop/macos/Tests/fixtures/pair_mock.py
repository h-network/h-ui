# SPDX-License-Identifier: PolyForm-Noncommercial-1.0.0
"""Disposable loopback fixture for native pairing. No h-agent install required."""
import argparse
import hashlib
from http.server import BaseHTTPRequestHandler, HTTPServer
import json
from pathlib import Path
import re
import secrets
import ssl
import subprocess
import tempfile
import time


class Fixture(BaseHTTPRequestHandler):
    timeout = 5

    def log_message(self, *args):
        pass

    def reply(self, status, value):
        if isinstance(value, str):
            value = {"error": {"code": value}}
        body = json.dumps(value).encode()
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Cache-Control", "no-store")
        self.end_headers()
        self.wfile.write(body)

    def do_POST(self):
        if self.path == "/__revoke" and self.server.backend == "mesh":
            # Fixture only: what the host does when it revokes the device. The token stops working.
            self.server.revoked = True
            return self.reply(200, {"revoked": True})
        if self.path != "/api/v1/pair":
            return self.reply(404, "not_found")
        try:
            n = int(self.headers.get("Content-Length", "0"))
            if not 0 < n <= 1024:
                raise ValueError
            data = json.loads(self.rfile.read(n))
            if not isinstance(data, dict) or data.keys() != {"code", "name"}:
                raise ValueError
            name, code = data["name"], data["code"]
            if not re.fullmatch(r"[ -~]{1,64}", name) or name.strip() != name:
                raise ValueError
            if not re.fullmatch(r"[A-HJ-NP-Z2-9]{5}-?[A-HJ-NP-Z2-9]{5}", code, re.A | re.I):
                raise ValueError
        except (ValueError, TypeError):
            return self.reply(400, "invalid_request")
        state = self.server
        if state.scenario == "throttled" or state.misses >= 5:
            return self.reply(429, "pairing_throttled")
        if code.upper().replace("-", "") != state.code:
            state.misses += 1
            return self.reply(401, "invalid_code")
        if state.scenario in ("expired", "used") or state.token or time.monotonic() >= state.expiry:
            return self.reply(410, "code_spent")
        state.token = secrets.token_urlsafe(32)
        state.device_id, state.device_name = secrets.token_hex(8), name
        self.reply(201, dict(device_id=state.device_id, name=name, token=state.token))

    def do_GET(self):
        if self.path == "/healthz":
            return self.reply(200, {"ok": True})
        if not self.server.token or self.headers.get("Authorization") != "Bearer " + self.server.token:
            return self.reply(401, "unauthorized")
        if self.server.backend == "mesh":
            return self.mesh()
        if self.path != "/api/v1/capabilities":
            return self.reply(404, "not_found")
        self.reply(200, dict(mode="standalone", session="fixture", provider="claude",
                             providers={"claude": dict(installed=True, available=True, streaming="delta+message",
                                                       model={"allowed": None, "preferences": []},
                                                       efforts=["", "low"], profiles=[], accounts=[])},
                             limits=dict(prompt_bytes=65536, body_bytes=131072),
                             management=dict(enabled=[], operations=[], host_only=[])))


    def mesh(self):
        """What a paired DEVICE sees on an h-mesh office (un-prefixed routes, least privilege)."""
        if self.server.revoked:
            return self.reply(401, {"detail": "Unauthorized"})
        if self.path == "/capabilities":
            return self.reply(200, dict(
                backend="mesh", api_version="2.0", office="fixture/office", instance_id="fixture/office", session_scope="target",
                caller=dict(role="device", participant=None, kinds=["Message", "AddTicket", "Attachment", "PauseAgent", "ResumeAgent"]),
                grants=dict(office_grants=["overview", "agents_read", "board_read", "board_write", "documents", "usage", "alerts",
                                           "messages_feed", "events_stream", "deliveries", "terminal_watch"],
                            target_grants_by_port_type=dict(headless=["submit", "cancel"])),
                limits=dict(prompt_bytes=1048576, envelope_bytes=1048576)))
        if self.path == "/whoami":
            return self.reply(200, dict(office="fixture/office", participant=None, kind="device",
                                        device_id=self.server.device_id, device_name=self.server.device_name, kinds=["Message"], api=1))
        if self.path == "/agents":
            return self.reply(200, dict(agents=["lead"], events_cursor=None, agent_details=[
                dict(agent="lead", port_type="headless", cli="claude", model=None, presence=dict(state="idle"), paused=False)]))
        return self.reply(404, "not_found")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--scenario", choices=["ok", "expired", "used", "throttled"], default="ok")
    parser.add_argument("--backend", choices=["agent", "mesh"], default="agent")
    args = parser.parse_args()
    with tempfile.TemporaryDirectory() as tmp, HTTPServer(("127.0.0.1", 0), Fixture) as server:
        cert, key = Path(tmp) / "cert.pem", Path(tmp) / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=localhost", "-addext", "subjectAltName=IP:127.0.0.1",
                        "-keyout", key, "-out", cert], check=True, stderr=subprocess.DEVNULL)
        tls = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
        tls.load_cert_chain(cert, key)
        server.socket = tls.wrap_socket(server.socket, server_side=True)
        pin = hashlib.sha256(ssl.PEM_cert_to_DER_cert(cert.read_text())).hexdigest()
        server.scenario = args.scenario
        server.backend = args.backend
        server.revoked = False
        server.device_id = ""
        server.device_name = ""
        server.code = "".join(secrets.choice("ABCDEFGHJKLMNPQRSTUVWXYZ23456789") for _ in range(10))
        server.expiry = time.monotonic() + 120
        server.token = None
        server.misses = 0
        print(json.dumps(dict(v=1, url=f"https://127.0.0.1:{server.server_port}",
                              cert_sha256=pin, code=server.code)), flush=True)
        try:
            server.serve_forever()
        except KeyboardInterrupt:
            pass


if __name__ == "__main__":
    main()
