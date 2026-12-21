"""Private child of tools/demo_web.py. Never imported by the installed client."""
import ipaddress
import os
from pathlib import Path
import re
import signal
import ssl
import subprocess
import tempfile
import threading

from h_ui.surfaces.web.policy import Config, address
from h_ui.surfaces.web.server import COOKIE, SECURITY, Server

LAN = ipaddress.ip_network("172.16.0.0/23")


def demo_address(value):
    """Loopback for local checks, or an explicit host in the approved demo LAN."""
    try:
        return address(value)
    except ValueError:
        pass
    match = re.fullmatch(r"([0-9.]+):(8[0-9]{3})", value)
    if match:
        host = ipaddress.IPv4Address(match[1])
        if host in LAN and host not in (LAN.network_address, LAN.broadcast_address):
            return str(host), int(match[2])
    raise ValueError("Invalid demo bind")


def tls_context(host, root):
    ctx = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    with tempfile.TemporaryDirectory(dir=root) as work:
        cert, key = Path(work) / "cert.pem", Path(work) / "key.pem"
        subprocess.run(["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "1",
                        "-subj", "/CN=h-ui-demo", "-addext", "subjectAltName=IP:" + host,
                        "-out", cert, "-keyout", key], cwd=work, timeout=15, check=True,
                       stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
        ctx.load_cert_chain(cert, key)
    return ctx


class DemoServer(Server):
    def __init__(self, config, tls):
        host = config.bind[0]
        self.lan = ipaddress.ip_address(host) in LAN
        self.tls = tls
        if tls:
            self.scheme = "https"
            self.cookie = COOKIE + "; Secure"
        elif self.lan:
            # Plain HTTP LAN browsers can omit both Origin and Fetch Metadata
            # on GET. Only the exact shell URL can supply this GET fallback.
            self.security = {**SECURITY, "Referrer-Policy": "same-origin"}
        super().__init__(config)
        page, mime = self.assets["/"]
        banner = (b'<div class="demo-banner" role="note"><strong>Demo</strong> &middot; '
                  b'Scripted replies only. No inference or tools. Do not enter sensitive data.</div>')
        self.assets["/"] = page.replace(b"<!--demo-banner-->", banner), mime

    def allowed_peer(self, address):
        if self.lan:
            return ipaddress.ip_address(address) in LAN
        return super().allowed_peer(address)

    def same_origin_read(self, site, handler):
        return super().same_origin_read(site, handler) or (
            self.lan and not self.tls and site is None and handler._one("Referer") == self.origin + "/")

    def get_request(self):
        conn, peer = super().get_request()
        if self.tls:
            # The worker does the handshake under its socket timeout.
            conn = self.tls.wrap_socket(conn, server_side=True, do_handshake_on_connect=False)
        return conn, peer


def serve(bind, tls):
    """Use only the short-lived configuration supplied by the demo supervisor."""
    stopping = threading.Event()
    for sig in (signal.SIGINT, signal.SIGTERM):
        signal.signal(sig, lambda *_: stopping.set())
    try:
        config = Config.for_listener(os.environ, demo_address(bind))
        for name in ("BACKEND_TOKEN", "H_UI_WEB_LAUNCH_TOKEN"):
            os.environ.pop(name, None)
        context = tls_context(config.bind[0], os.environ["XDG_STATE_HOME"]) if tls else None
        server = DemoServer(config, context)
        del config
    except Exception:
        return 2
    try:
        server.session.ready()
        print("READY", flush=True)
        while not stopping.is_set():
            server.handle_request()
            if server.connection.feed.closed:
                return 1
        return 0
    finally:
        server.close()
