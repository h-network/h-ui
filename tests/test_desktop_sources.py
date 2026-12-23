"""Static guards for the native desktop app sources. Swift itself is built and tested on a Mac."""
from pathlib import Path
import plistlib
import re
import unittest
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1]
SHARED = ROOT / "desktop/shared/Sources"
MACOS = ROOT / "desktop/macos"


def code(path):
    """Source without comment lines, so guards look at code only."""
    return "\n".join(line for line in path.read_text().splitlines() if not line.lstrip().startswith("//"))


def sources():
    files = [*SHARED.rglob("*.swift"), *(MACOS / "Sources").glob("*.swift")]
    return {p: code(p) for p in files}


class DesktopSourceTests(unittest.TestCase):
    def test_app_is_native_and_loads_no_web_content(self):
        for path, text in sources().items():
            self.assertNotRegex(text, r"WKWebView|WKUserContentController|WKURLSchemeHandler|UIWebView", path.name)
            self.assertNotRegex(text, r"NSAllowsArbitraryLoads", path.name)

    def test_app_opens_no_listener(self):
        for path, text in sources().items():
            self.assertNotRegex(text, r"NWListener|listen\(|bind\(|HTTPServer", path.name)

    def test_secrets_stay_in_the_keychain_and_the_bearer_in_the_backend(self):
        for path, text in sources().items():
            if path.name != "Preferences.swift":
                self.assertNotRegex(text, r"UserDefaults[.(]", path.name)
        # The bearer is written only by the two backends' own clients.
        self.assertEqual(sorted(p.name for p, t in sources().items() if "Bearer " in t), ["Backend.swift", "MeshClient.swift"])
        self.assertNotRegex(code(SHARED / "UI/Kit/Preferences.swift"), r"(?i)token|password|secret|credential")

    def test_modules_depend_one_way(self):
        # Core <- Kit <- Agent: the kit knows nothing of the single-agent scene, so an
        # office scene can sit beside it later and reuse the kit.
        agent_types = {p.stem for p in (SHARED / "UI/Agent").glob("*.swift")} | {"AppModel", "ChatStore", "ConnectionState"}
        for path in (SHARED / "UI/Kit").glob("*.swift"):
            for name in ("AppModel", "ChatStore", "ConversationView", "StatusSidebar", "HistoryInspector"):
                self.assertNotIn(name, code(path), f"{path.name} reaches into the agent scene")
        for path in (SHARED / "Core").glob("*.swift"):
            self.assertNotIn("AppModel", code(path), path.name)
        self.assertTrue(agent_types)

    def test_core_has_no_ui_framework(self):
        for path in (SHARED / "Core").glob("*.swift"):
            self.assertNotRegex(code(path), r"import (SwiftUI|AppKit|UIKit|WebKit)", path.name)

    def test_shared_views_keep_platform_calls_in_one_file(self):
        for path in (SHARED / "UI").rglob("*.swift"):
            # Platform seams: Platform.swift, and the camera scanner, which is iOS-only by nature.
            if path.name not in ("Platform.swift", "QRScanner.swift"):
                self.assertNotRegex(code(path), r"\bNS[A-Z]\w+|\bUI(Application|Pasteboard|Device)\b", path.name)

    def test_notification_preview_is_text_built_in_one_place_and_can_be_switched_off(self):
        # The reply preview is approved (idea 5), but only NotificationText may see reply text, and
        # the operator can turn it off.
        self.assertNotRegex(code(SHARED / "UI/Kit/Platform.swift"), r"finalText|lastAnswer|\.text\b")
        self.assertIn("showPreview", code(SHARED / "UI/Kit/NotificationText.swift"))
        self.assertIn("notificationPreview", code(SHARED / "UI/Kit/Preferences.swift"))

    def test_choice_menus_say_when_a_change_applies(self):
        for name in ("ComposerChips.swift", "QuickControls.swift", "Sidebar.swift"):
            text = (SHARED / "UI/Agent" / name).read_text()
            self.assertRegex(text, r"(?i)applies on (the )?next prompt|apply on the next prompt", name)
        self.assertIn("Filter models", (SHARED / "UI/Agent/QuickControls.swift").read_text())

    def test_bundle_metadata_and_logo_are_well_formed(self):
        info = plistlib.loads((MACOS / "Resources/Info.plist").read_bytes())
        self.assertEqual(info["CFBundleExecutable"], "H-UI")
        self.assertEqual(info["CFBundleIconFile"], "AppIcon")
        self.assertNotIn("NSAllowsArbitraryLoads", info.get("NSAppTransportSecurity", {}))
        self.assertTrue(ET.parse(MACOS / "Resources/pill-logo.svg").getroot().tag.endswith("svg"))

    def test_build_script_signs_ad_hoc_only_and_bundles_no_web_assets(self):
        script = (MACOS / "build.sh").read_text()
        self.assertNotIn("notarytool", script)
        self.assertNotIn("static/", script)
        for line in script.splitlines():
            if "codesign --force" in line and not line.lstrip().startswith("#"):
                self.assertIn("--sign -", line + " ")


if __name__ == "__main__":
    unittest.main()
