"""Static security, CSP, and contract-invariant tests for the embedded Web UI assets."""
from __future__ import annotations

from html.parser import HTMLParser
from pathlib import Path
import re
import unittest

STATIC_DIR = Path(__file__).resolve().parent.parent / "h_ui" / "surfaces" / "web" / "static"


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

    def test_css_has_no_external_imports_or_urls(self) -> None:
        css = (STATIC_DIR / "app.css").read_text(encoding="utf-8")
        self.assertNotRegex(css, r"@import\b")
        self.assertNotRegex(css, r"url\(\s*['\"]?https?://")
        self.assertIn("prefers-color-scheme: dark", css)
        self.assertIn("prefers-reduced-motion", css)
        self.assertIn("100dvh", css)

    def test_js_enforces_no_innerhtml_no_storage_csrf_and_full_contract(self) -> None:
        js = (STATIC_DIR / "app.js").read_text(encoding="utf-8")
        # Strip block/line comments before checking forbidden APIs.
        code_only = re.sub(r"/\*.*?\*/", "", js, flags=re.DOTALL)
        code_only = re.sub(r"//.*", "", code_only)
        for forbidden in (
            "innerHTML",
            "outerHTML",
            "insertAdjacentHTML",
            "document.write",
            "localStorage",
            "sessionStorage",
            "indexedDB",
            "eval(",
            "new Function",
        ):
            self.assertNotIn(forbidden, code_only, f"Forbidden pattern {forbidden!r} found in app.js")

        # Required auth, CSRF, launch fragment stripping, SSE events, and recovery paths.
        for required in (
            "#launch=",
            "history.replaceState",
            "/api/session",
            "X-H-UI-CSRF",
            "/api/connections",
            "/snapshot",
            "/send",
            "/stop",
            'applySetting("cli"',
            'applySetting("model"',
            'applySetting("effort"',
            'applySetting("memory"',
            'applySetting("activity"',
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
            'scope === "external"',
            "textContent",
            "crypto.getRandomValues",
            "noopener noreferrer",
        ):
            self.assertIn(required, js, f"Missing expected contract symbol {required!r} in app.js")


if __name__ == "__main__":
    unittest.main()
