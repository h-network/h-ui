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

    def test_attachment_popover_uses_the_outer_composer_as_its_anchor(self):
        self.assertIn(".composer-integrated-shell:has(.cq-attach-popover) {\n  position: relative;", self.composer_css)
        self.assertIn(".composer-integrated-shell:has(.cq-attach-popover) .composer-quick-row {\n  position: static;", self.composer_css)


if __name__ == "__main__":
    unittest.main()
