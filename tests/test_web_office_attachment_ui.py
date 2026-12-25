"""Office attachment UI guards for ownership and message controls."""
from pathlib import Path
import unittest


ROOT = Path(__file__).resolve().parents[1]


class WebOfficeAttachmentUi(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.views = (ROOT / "web-ui/src/office/OfficeViews.tsx").read_text(encoding="utf-8")
        cls.chat = (ROOT / "web-ui/src/office/OfficeChatView.tsx").read_text(encoding="utf-8")
        cls.composer_css = (ROOT / "web-ui/src/styles/composer.css").read_text(encoding="utf-8")
        cls.office = (ROOT / "web-ui/src/office/OfficeApp.tsx").read_text(encoding="utf-8")
        cls.office_css = (ROOT / "web-ui/src/styles/office.css").read_text(encoding="utf-8")

    def test_thread_custody_is_not_duplicated_and_errors_are_warned(self):
        self.assertNotIn("onLookupStream(th.messages[0].stream_id)", self.views)
        self.assertIn("onLookupStream(th.latest.stream_id)", self.views)
        self.assertIn("onLookupStream(reply.stream_id)", self.views)
        self.assertEqual(self.views.count("turn-callout callout-warn attachment-error-callout"), 2)

    def test_draft_staged_alias_and_async_send_stay_with_their_colleague(self):
        self.assertIn("draftsByAgent", self.chat)
        self.assertIn("stagedByAgent", self.chat)
        self.assertIn("updateStaged(agentName", self.chat)
        self.assertIn("props.onSendAttachment(agentName,", self.chat)
        self.assertIn("props.onSend(text, agentName)", self.chat)

    def test_dropzone_limit_uses_the_composer_limit(self):
        self.assertIn("const maxFileMiB = () => Math.ceil(maxBytes() / (1024 * 1024));", self.chat)
        self.assertIn("Max {maxFileMiB()} MiB each", self.chat)
        self.assertNotIn("Max 10 MiB each", self.chat)

    def test_switching_locks_composer_with_status_and_progress(self):
        self.assertIn("Switching ${props.agent.switching.from_port} → ${props.agent.switching.to_port}", self.chat)
        self.assertIn("— sending locked", self.chat)
        self.assertIn("Boolean(props.agent.switching || (isWorking() && props.activeTurn))", self.chat)
        self.assertIn("off-port-transition-inline", self.chat)

    def test_swap_conflict_closes_confirmation_before_showing_banner(self):
        conflict = self.office.index('if (res.status === 409 && res.error?.code !== "stale_revision")')
        close_modal = self.office.index("setPortSwapModal(null);", conflict)
        show_banner = self.office.index('setBanner({ tone: "warn", text: "Port switch conflict.', close_modal)
        self.assertLess(close_modal, show_banner)

    def test_swap_confirmation_explains_defaults_and_live_pane_loss(self):
        self.assertIn("Any omitted model or effort is cleared to the provider default.", self.office)
        self.assertIn("Keystrokes typed but not sent and any pending permission prompt will be lost.", self.office)

    def test_mobile_switch_header_and_stage_status_are_visible(self):
        self.assertIn("props.isMobile", self.chat)
        self.assertIn("${sw().from_port}→${sw().to_port} ${switchElapsed(sw().since, switchTick())}s", self.chat)
        self.assertIn("off-port-transition-inline", self.chat)
        self.assertIn("Switching ${props.agent.switching.from_port} → ${props.agent.switching.to_port}", self.chat)
        self.assertIn('props.agent.switching ? "locked"', self.chat)

    def test_swap_button_is_centered_and_touch_sized(self):
        self.assertIn("align-items: center; justify-content: center;", self.office_css)
        self.assertIn(".off-roster-swap { flex-basis: 44px; width: 44px; height: 44px;", self.office_css)

    def test_attachment_popover_uses_the_outer_composer_as_its_anchor(self):
        self.assertIn(".composer-integrated-shell:has(.cq-attach-popover) {\n  position: relative;", self.composer_css)
        self.assertIn(".composer-integrated-shell:has(.cq-attach-popover) .composer-quick-row {\n  position: static;", self.composer_css)


if __name__ == "__main__":
    unittest.main()
