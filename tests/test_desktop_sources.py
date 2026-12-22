"""Static guards for the native desktop app sources. Swift itself is built and tested on a Mac."""
from pathlib import Path
import plistlib
import re
import unittest
import xml.etree.ElementTree as ET

from h_ui.surfaces.web.gateway import READS, WRITES
from h_ui.surfaces.web.server import ASSETS

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "desktop/shared/Sources"
MACOS = ROOT / "desktop/macos"


def code(path):
    """Source without comment lines, so guards look at code only."""
    return "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith("//"))


def sources():
    return {p: code(p) for p in [*SHARED.glob("*.swift"), *(MACOS / "Sources").glob("*.swift")]}


class DesktopSourceTests(unittest.TestCase):
    def test_native_gateway_serves_the_same_actions_as_the_python_gateway(self):
        text = (SHARED / "AppGateway.swift").read_text()

        def names(variable):
            match = re.search(rf"{variable}[^=]*= (.*)", text)
            return set(re.findall(r'"([a-z]+)"', match[1]))

        self.assertEqual(names("reads"), READS)
        self.assertEqual(names("choices") | {"send", "stop", "check"}, WRITES)
        routes = set(re.findall(r'\("(/[^"]*)", "([a-z.]+)"', text))
        self.assertEqual({(path, name) for path, (name, _) in ASSETS.items()}, {(p, n) for p, n in routes})

    def test_wrapper_opens_no_listener_and_keeps_secrets_in_the_keychain(self):
        for path, text in sources().items():
            self.assertNotRegex(text, r"NWListener|listen\(|bind\(|HTTPServer", path.name)
            self.assertNotRegex(text, r"UserDefaults[.(]", path.name)
            self.assertNotIn("NSAllowsArbitraryLoads", text, path.name)
        bearer = [p.name for p, t in sources().items() if "Bearer " in t]
        self.assertEqual(bearer, ["Backend.swift"])

    def test_webview_is_limited_to_the_app_scheme(self):
        text = (SHARED / "Origin.swift").read_text()
        self.assertIn('static let prefix = "hui://app/"', text)
        session = (SHARED / "WebSession.swift").read_text()
        self.assertIn("nonPersistent()", session)
        self.assertIn("setURLSchemeHandler", session)
        self.assertNotIn("WKScriptMessageHandler", session)
        self.assertNotIn("addScriptMessageHandler", session)

    def test_response_headers_match_the_python_gateway(self):
        from h_ui.surfaces.web.server import SECURITY
        text = (SHARED / "AppGateway.swift").read_text()
        for name, value in SECURITY.items():
            self.assertIn(f'"{name}": ', text)
        csp = SECURITY["Content-Security-Policy"]
        self.assertIn(csp.split("; ")[0], text)
        self.assertIn("frame-ancestors 'none'", text)

    def test_bundle_metadata_and_logo_are_well_formed(self):
        info = plistlib.loads((MACOS / "Resources/Info.plist").read_bytes())
        self.assertEqual(info["CFBundleExecutable"], "H-UI")
        self.assertEqual(info["CFBundleIconFile"], "AppIcon")
        self.assertNotIn("NSAllowsArbitraryLoads", info.get("NSAppTransportSecurity", {}))
        svg = ET.parse(MACOS / "Resources/pill-logo.svg").getroot()
        self.assertTrue(svg.tag.endswith("svg"))

    def test_build_script_bundles_only_the_packaged_front_end(self):
        script = (MACOS / "build.sh").read_text()
        for name in ("index.html", "app.js", "app.css"):
            self.assertTrue((ROOT / "h_ui/surfaces/web/static" / name).is_file())
        self.assertIn("index.html app.js app.css", script)
        self.assertNotIn("notarytool", script)
        self.assertNotIn("--sign -", script.replace("codesign --force --sign - ", ""))


if __name__ == "__main__":
    unittest.main()
