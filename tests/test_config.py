import os
from pathlib import Path
import stat
from tempfile import TemporaryDirectory
import unittest

from h_ui.config import ConfigError, config_path, create_config, load_config


SETTINGS = """# Synthetic values for local file tests
BACKEND_KIND=agent
BACKEND_URL=http://127.0.0.1:8765/
BACKEND_TOKEN=example=only
TELEGRAM_BOT_TOKEN=123:example_only
TELEGRAM_ALLOWED_CHAT_IDS=123, -456,123
"""


class ConfigTests(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory()
        self.addCleanup(directory.cleanup)
        self.root = Path(directory.name)
        self.path = self.root / "h-ui" / "telegram.env"

    def test_create_and_load_default_path(self):
        previous = os.environ.get("XDG_CONFIG_HOME")
        try:
            os.environ["XDG_CONFIG_HOME"] = str(self.root)
            self.assertEqual(config_path(), self.path)
            create_config(SETTINGS)
            config = load_config()
        finally:
            if previous is None:
                del os.environ["XDG_CONFIG_HOME"]
            else:
                os.environ["XDG_CONFIG_HOME"] = previous
        self.assertEqual(stat.S_IMODE(self.path.stat().st_mode), 0o600)
        self.assertEqual(config.backend.kind, "agent")
        self.assertEqual(config.backend.url, "http://127.0.0.1:8765")
        self.assertEqual(config.backend.token, "example=only")
        self.assertEqual(config.telegram.allowed_chat_ids, {123, -456})
        self.assertNotIn("example", repr(config))
        self.assertNotIn("example", repr(config.backend))
        self.assertNotIn("example", repr(config.telegram))

    def test_mesh_prefix_ca_and_literal_values(self):
        text = SETTINGS.replace("=agent", "=mesh").replace(
            "http://127.0.0.1:8765/", "https://office.example/prefix/"
        ).replace("example=only", "${NAME}#literal")
        create_config((text + "BACKEND_CA_FILE=/etc/office.pem\n").replace("\n", "\r\n"), self.path)
        backend = load_config(self.path).backend
        self.assertEqual(backend.kind, "mesh")
        self.assertEqual(backend.url, "https://office.example/prefix")
        self.assertEqual(backend.ca_file, Path("/etc/office.pem"))
        self.assertEqual(backend.token, "${NAME}#literal")

    def test_does_not_replace_existing_config(self):
        create_config(SETTINGS, self.path)
        with self.assertRaises(FileExistsError):
            create_config(SETTINGS.replace("=agent", "=mesh"), self.path)
        self.assertEqual(self.path.read_text(), SETTINGS)

    def test_alerts_are_opt_in_and_limited_to_allowed_private_chats(self):
        office = SETTINGS.replace("=agent", "=mesh")
        for value in ("0", "-456", "124", "123,124", "abc"):
            with self.assertRaises(ConfigError):
                create_config(office + "TELEGRAM_ALERT_CHAT_IDS=" + value, self.path)
        with self.assertRaises(ConfigError):
            create_config(SETTINGS + "TELEGRAM_ALERT_CHAT_IDS=123", self.path)
        create_config(office + "TELEGRAM_ALERT_CHAT_IDS=123", self.path)
        self.assertEqual(load_config(self.path).telegram.alert_chat_ids, {123})

    def test_missing_and_wrong_permissions_fail_closed(self):
        with self.assertRaises(ConfigError):
            load_config(self.path)
        create_config(SETTINGS, self.path)
        for mode in (0o400, 0o640, 0o604, 0o700, 0o644):
            with self.subTest(mode=mode):
                self.path.chmod(mode)
                with self.assertRaises(ConfigError):
                    load_config(self.path)

    def test_symlink_directory_and_fifo_are_rejected(self):
        create_config(SETTINGS, self.path)
        link = self.root / "link"
        link.symlink_to(self.path)
        fifo = self.root / "fifo"
        os.mkfifo(fifo, 0o600)
        for path in (link, self.root, fifo):
            with self.subTest(path=path), self.assertRaises(ConfigError):
                load_config(path)

    @unittest.skipUnless(Path("/proc/self/fd").is_dir(), "requires a process descriptor list")
    def test_invalid_file_type_does_not_leak_descriptors(self):
        descriptors = Path("/proc/self/fd")
        before = len(list(descriptors.iterdir()))
        for _ in range(10):
            with self.assertRaises(ConfigError):
                load_config(self.root)
        self.assertEqual(len(list(descriptors.iterdir())), before)

    def test_invalid_settings_are_never_created(self):
        for text in (
            "", SETTINGS + "UNKNOWN=example\n", SETTINGS + "BACKEND_TOKEN=example\n",
            SETTINGS + "malformed\n", SETTINGS.replace("=agent", "=other"),
            SETTINGS.replace("123:example_only", "example"),
            SETTINGS.replace("example=only", "example value"),
            SETTINGS + "BACKEND_CA_FILE=relative.pem\n",
        ):
            with self.assertRaises(ConfigError) as caught:
                create_config(text, self.path)
            self.assertNotIn("example", str(caught.exception))
            self.assertFalse(self.path.exists())

    def test_missing_or_malformed_allowlist_rejects_entire_file(self):
        create_config(SETTINGS, self.path)
        self.path.write_text(SETTINGS.split("TELEGRAM_ALLOWED_CHAT_IDS")[0])
        with self.assertRaises(ConfigError):
            load_config(self.path)
        for ids in ("", "1,", ",2", "1,,2", "1,wrong", "+1", "٣", "1" * 21):
            self.path.write_text(SETTINGS.replace("123, -456,123", ids))
            with self.subTest(ids=ids), self.assertRaises(ConfigError):
                load_config(self.path)

    def test_url_policy(self):
        for index, url in enumerate(("http://[::1]:8080", "http://localhost", "https://office.example")):
            path = self.root / str(index)
            create_config(SETTINGS.replace("http://127.0.0.1:8765/", url), path)
            self.assertEqual(load_config(path).backend.url, url)

    def test_invalid_urls_do_not_leak_input(self):
        for url in (
            "http://office.example", "ftp://localhost", "https:///empty",
            "https://user:example@localhost", "https://localhost/?example",
            "https://localhost/#example", "https://localhost:example", "http://[::1",
            "http://[::1].example", "https://example:99999", "https://bad host",
        ):
            with self.assertRaises(ConfigError) as caught:
                create_config(SETTINGS.replace("http://127.0.0.1:8765/", url), self.path)
            self.assertNotIn("example", str(caught.exception))

    def test_bad_encoding_is_rejected(self):
        create_config(SETTINGS, self.path)
        self.path.write_bytes(b"\xff")
        with self.assertRaises(ConfigError):
            load_config(self.path)
