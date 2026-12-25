"""Static security, CSP, and contract-invariant tests for the embedded Web UI assets."""
from __future__ import annotations

from html.parser import HTMLParser
import http.client
import json
import os
from pathlib import Path
import re
import secrets
import unittest
from urllib.parse import urlsplit

from tools.demo_web import DemoSession, launch_web_demo

STATIC_DIR = Path(__file__).resolve().parent.parent / "h_ui" / "surfaces" / "web" / "static"
WEB_UI_SRC_DIR = Path(__file__).resolve().parent.parent / "web-ui" / "src"
AGENT_SOURCE = os.environ.get("H_UI_AGENT_SOURCE")


class _StrictCspHtmlChecker(HTMLParser):
    def __init__(self) -> None:
        super().__init__()
        self.inline_scripts: list[str] = []
        self.inline_styles: list[str] = []
        self.event_attrs: list[tuple[str, str]] = []
        self.external_urls: list[str] = []
        self.asset_refs: list[str] = []
        self._in_script = False
        self._script_has_src = False

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        attr_map = dict(attrs)
        if tag == "style":
            self.inline_styles.append("style-tag")
        if tag == "script":
            self._in_script = True
            self._script_has_src = bool(attr_map.get("src"))
            if not self._script_has_src:
                self.inline_scripts.append("script-without-src")
        for key, val in attrs:
            lk = key.lower()
            if lk == "style":
                self.inline_styles.append(f"{tag}[style]")
            if lk.startswith("on"):
                self.event_attrs.append((tag, lk))
            if lk in ("src", "href") and isinstance(val, str):
                if re.match(r"^(?:https?:)?//", val):
                    self.external_urls.append(val)
                else:
                    self.asset_refs.append(val)

    def handle_data(self, data: str) -> None:
        if self._in_script and data.strip():
            self.inline_scripts.append(data.strip()[:40])

    def handle_endtag(self, tag: str) -> None:
        if tag == "script":
            self._in_script = False
            self._script_has_src = False


class WebUiStaticAssetsTests(unittest.TestCase):
    def test_assets_exist_utf8_and_strict_csp_html(self) -> None:
        html_path = STATIC_DIR / "index.html"
        css_path = STATIC_DIR / "app.css"
        js_path = STATIC_DIR / "app.js"
        for p in (html_path, css_path, js_path):
            self.assertTrue(p.is_file(), f"Missing asset: {p}")

        html = html_path.read_text(encoding="utf-8")
        checker = _StrictCspHtmlChecker()
        checker.feed(html)
        self.assertEqual(checker.inline_scripts, [])
        self.assertEqual(checker.inline_styles, [])
        self.assertEqual(checker.event_attrs, [])
        self.assertEqual(checker.external_urls, [])
        self.assertIn("/app.css", checker.asset_refs)
        self.assertIn("/app.js", checker.asset_refs)
        self.assertIn("<!--demo-banner-->", html)
        self.assertIn("<title>H-Network</title>", html)

    def test_css_has_no_external_imports_or_urls(self) -> None:
        css = (STATIC_DIR / "app.css").read_text(encoding="utf-8")
        self.assertNotRegex(css, r"@import\b")
        self.assertNotRegex(css, r"url\(\s*['\"]?https?://")
        self.assertRegex(css, r"prefers-color-scheme:\s*dark")
        self.assertRegex(css, r"prefers-color-scheme:\s*light")
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("100dvh", css)
        self.assertIn(".demo-banner", css)
        self.assertIn(".sr-copy-buf", css)

    def test_js_enforces_no_innerhtml_no_storage_csrf_and_full_contract(self) -> None:
        # 1. Authored source files must never use raw HTML sinks, storage, eval, or unsafe crypto APIs.
        src_files = sorted(
            p for p in WEB_UI_SRC_DIR.rglob("*") if p.suffix in (".ts", ".tsx")
        )
        self.assertTrue(src_files, f"Missing web-ui source files in {WEB_UI_SRC_DIR}")
        combined_src = "\n".join(p.read_text(encoding="utf-8") for p in src_files)
        src_code = re.sub(r"/\*.*?\*/", "", combined_src, flags=re.DOTALL)
        src_code = re.sub(r"//.*", "", src_code)
        for forbidden in (
            "innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "dangerouslySetInnerHTML",
            "document.write",
            "localStorage",
            "sessionStorage",
            "indexedDB",
            "eval(",
            "new Function",
            "crypto.subtle",
            "randomUUID",
            "RoundMascotSvg",
            "mascot-round-btn",
            "OfficeMarkdown",
        ):
            self.assertNotIn(
                forbidden, src_code, f"Forbidden pattern {forbidden!r} found in web-ui/src"
            )

        for src_required in (
            'applySetting(\n                "cli"',
            'applySetting("model"',
            'applySetting("effort"',
            'applySetting("memory"',
            'applySetting("activity"',
            'path === "/api/session" && method === "POST"',
            'ev.scope === "external"',
            'turn.phase === "busy"',
            'turn.phase === "rejected"',
            'Unrecognised alert kind ${al.kind.slice(0, 64)}',
            'Sandbox ready again',
            'off-kv-k">Cluster',
            'X-H-UI-Filename',
            'onStageDrop',
            'onPasteFiles',
            'Upload failed — retry is safe',
            'File is empty',
            'No longer available',
            'last 4 jobs retained',
            'Pending upload expires in 15 min',
            'attachment_error',
            'attachment_ids',
        ):
            self.assertIn(
                src_required, combined_src, f"Missing expected contract symbol {src_required!r} in web-ui/src"
            )

        attachment_rows = (WEB_UI_SRC_DIR / "components" / "AttachmentRows.tsx").read_text(encoding="utf-8")
        self.assertNotIn("<img", attachment_rows, "Received files must stay download-only.")
        app_source = (WEB_UI_SRC_DIR / "App.tsx").read_text(encoding="utf-8")
        self.assertIn('["image/png", "image/jpeg", "image/webp", "image/gif"]', app_source)

        # 2. Compiled static bundle must also stay free of storage, eval, document.write, and unsafe crypto.
        js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        for forbidden in (
            "outerHTML",
            "insertAdjacentHTML",
            "document.write",
            "localStorage",
            "sessionStorage",
            "indexedDB",
            "eval(",
            "new Function",
            "crypto.subtle",
            "randomUUID",
        ):
            self.assertNotIn(forbidden, js, f"Forbidden pattern {forbidden!r} found in app.js")

        # Required runtime auth, CSRF, launch fragment stripping, SSE events, and recovery paths.
        for required in (
            "#launch=",
            "history.replaceState",
            "/api/session",
            "X-H-UI-CSRF",
            "/api/connections",
            "/snapshot",
            "/send",
            "/stop",
            "/usage",
            "/history",
            "/check",
            "/events",
            "TurnStarted",
            "TurnAccepted",
            "TurnBusy",
            "TurnRejected",
            "TurnStopping",
            "TurnProgress",
            "TurnTextDelta",
            "TurnTextReplace",
            "TurnTerminal",
            "StateChanged",
            '"reset"',
            "storage_failed",
            "can_check_status",
            "crypto.getRandomValues",
            'execCommand("copy")',
            "sr-copy-buf",
            "noopener noreferrer",
        ):
            self.assertIn(required, js, f"Missing expected contract symbol {required!r} in app.js")

    def test_demo_session_redacts_credentials_in_repr_and_str(self) -> None:
        secret = "super-secret-launch-token-value"
        session = DemoSession(
            bind="127.0.0.1:8787",
            origin="http://127.0.0.1:8787",
            launch_token=secret,
            launch_url=f"http://127.0.0.1:8787/#launch={secret}",
            process=None,  # type: ignore[arg-type]
        )
        self.assertNotIn(secret, repr(session))
        self.assertNotIn(secret, str(session))
        self.assertNotIn("#launch=", repr(session))
        self.assertNotIn("#launch=", str(session))

    @unittest.skipUnless(AGENT_SOURCE, "set H_UI_AGENT_SOURCE to h-agent single-serve 6507f4a")
    def test_optional_demo_web_end_to_end_assets_auth_stream_and_logout(self) -> None:
        with launch_web_demo() as demo:
            parts = urlsplit(demo.origin)
            host_header = demo.bind

            def req(method: str, path: str, body: dict | None = None, *, cookie: str | None = None, csrf: str | None = None):
                conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=5.0)
                headers = {"Host": host_header, "Origin": demo.origin, "Sec-Fetch-Site": "same-origin"}
                if cookie:
                    headers["Cookie"] = cookie
                if csrf:
                    headers["X-H-UI-CSRF"] = csrf
                raw = b""
                if body is not None:
                    raw = json.dumps(body).encode("utf-8")
                    headers["Content-Type"] = "application/json"
                try:
                    conn.request(method, path, raw if body is not None else None, headers)
                    resp = conn.getresponse()
                    data = resp.read()
                    return resp.status, dict(resp.getheaders()), data
                finally:
                    conn.close()

            # 1. Static assets served with strict CSP and matching packaged bytes.
            for asset_path, fname, mime_prefix in (
                ("/", "index.html", "text/html"),
                ("/app.css", "app.css", "text/css"),
                ("/app.js", "app.js", "text/javascript"),
            ):
                st, hdrs, data = req("GET", asset_path)
                self.assertEqual(st, 200)
                self.assertTrue(hdrs.get("Content-Type", "").startswith(mime_prefix))
                self.assertIn("default-src 'self'", hdrs.get("Content-Security-Policy", ""))
                self.assertEqual(hdrs.get("Cache-Control"), "no-store")
                if fname == "index.html":
                    self.assertIn(b"Scripted replies only.", data)
                    data = re.sub(rb'<div class="demo-banner" role="note">.*?</div>',
                                  b"<!--demo-banner-->", data, count=1)
                self.assertEqual(data, (STATIC_DIR / fname).read_bytes())

            # 2. One-time launch token exchange -> HttpOnly SameSite=Strict cookie + CSRF.
            st, hdrs, data = req("POST", "/api/session", {"launch_token": demo.launch_token})
            self.assertEqual(st, 200)
            csrf = json.loads(data)["csrf"]
            set_cookie = hdrs.get("Set-Cookie", "")
            self.assertIn("HttpOnly", set_cookie)
            self.assertIn("SameSite=Strict", set_cookie)
            self.assertIn("Path=/api", set_cookie)
            cookie = set_cookie.split(";", 1)[0]

            # Replay of launch token rejected.
            st_rep, _, _ = req("POST", "/api/session", {"launch_token": demo.launch_token})
            self.assertEqual(st_rep, 401)

            # 3. Connections + snapshot + SSE stream + send prompt + CLI switch + usage + history + logout.
            st, _, data = req("GET", "/api/connections", cookie=cookie)
            self.assertEqual(st, 200)
            conns = json.loads(data)["connections"]
            self.assertEqual(conns, [{"id": "agent", "kind": "h-agent", "label": "h-agent"}])

            st, _, data = req("GET", "/api/connections/agent/snapshot", cookie=cookie)
            self.assertEqual(st, 200)
            snap_payload = json.loads(data)
            rev = snap_payload["snapshot"]["revision"]
            cursor = snap_payload["cursor"]

            # Open SSE stream BEFORE sending prompt.
            sse_conn = http.client.HTTPConnection(parts.hostname, parts.port, timeout=10.0)
            sse_conn.request(
                "GET",
                f"/api/connections/agent/events?after={cursor}",
                headers={"Host": host_header, "Origin": demo.origin, "Sec-Fetch-Site": "same-origin", "Cookie": cookie},
            )
            sse_resp = sse_conn.getresponse()
            self.assertEqual(sse_resp.status, 200)
            try:
                st_send, _, send_data = req(
                    "POST",
                    "/api/connections/agent/send",
                    {"text": "hello web poc", "dedup_key": secrets.token_hex(16), "revision": rev},
                    cookie=cookie,
                    csrf=csrf,
                )
                self.assertEqual(st_send, 202)
                turn_id = json.loads(send_data)["turn_id"]

                seen_events: list[tuple[str, dict]] = []
                ev_name = None
                ev_data = []
                while True:
                    line = sse_resp.readline().decode("utf-8")
                    if not line:
                        break
                    sline = line.rstrip("\r\n")
                    if sline.startswith("event:"):
                        ev_name = sline[6:].strip()
                    elif sline.startswith("data:"):
                        ev_data.append(sline[5:].strip())
                    elif sline == "" and ev_name:
                        payload = json.loads("\n".join(ev_data)) if ev_data else {}
                        seen_events.append((ev_name, payload))
                        if ev_name == "TurnTerminal" and payload.get("turn_id") == turn_id:
                            break
                        ev_name = None
                        ev_data = []

                names = [n for n, _ in seen_events]
                self.assertIn("TurnStarted", names)
                self.assertIn("TurnAccepted", names)
                self.assertIn("TurnTerminal", names)
                term = next(p for n, p in seen_events if n == "TurnTerminal")
                self.assertEqual(term["outcome"], "completed")
                self.assertIn("answer-claude", term["final_text"])
                self.assertNotIn("chat_id", term)
                self.assertNotIn("run_id", term)
            finally:
                sse_conn.close()

            st_u, _, u_data = req("GET", "/api/connections/agent/usage", cookie=cookie)
            self.assertEqual(st_u, 200)
            self.assertEqual(json.loads(u_data)["last_run"]["provider"], "claude")

            st_h, _, h_data = req("GET", "/api/connections/agent/history?limit=5", cookie=cookie)
            self.assertEqual(st_h, 200)
            self.assertTrue(any("hello web poc" in ex["prompt"] for ex in json.loads(h_data)["exchanges"]))

            # DELETE /api/session without CSRF must be rejected; with CSRF succeeds.
            st_no_csrf, _, _ = req("DELETE", "/api/session", cookie=cookie)
            self.assertEqual(st_no_csrf, 403)
            st_out, _, _ = req("DELETE", "/api/session", cookie=cookie, csrf=csrf)
            self.assertEqual(st_out, 204)
            st_after, _, _ = req("GET", "/api/session", cookie=cookie)
            self.assertEqual(st_after, 401)
            self.assertNotIn(demo.launch_token, repr(demo))
            self.assertNotIn("#launch=", str(demo))

        # Verify child stdio pipes are closed after context exit.
        self.assertTrue(demo.process.stdout is None or demo.process.stdout.closed)
        self.assertTrue(demo.process.stderr is None or demo.process.stderr.closed)


if __name__ == "__main__":
    unittest.main()
