"""Tests for the env-only office Telegram surface (`h_ui.surfaces.telegram_office`)."""
from __future__ import annotations

from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
import json
import os
from pathlib import Path
import signal
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

from h_ui.config import ConfigError
from h_ui.surfaces.telegram_office import load_office_config, run_office
from tools.demo_telegram_fixed import LoopbackBotApiServer

REPO_ROOT = Path(__file__).resolve().parent.parent
FAKE_BOT_TOKEN = "888999:OFFICE_LOOPBACK_TEST_TOKEN"
BACKEND_TOKEN = "office-loopback-backend-secret-token"


def _free_loopback_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


class _LoopbackMeshOfficeServer:
    """Real loopback HTTP server implementing the read-side h-mesh v2 office API."""

    def __init__(
        self,
        *,
        port: int = 0,
        caps_status: int = 200,
        transient_503_count: int = 0,
    ) -> None:
        self.caps_status = caps_status
        self.transient_503_remaining = transient_503_count
        self.caps_requests = 0
        self._lock = threading.Lock()
        outer = self

        class Handler(BaseHTTPRequestHandler):
            protocol_version = "HTTP/1.1"

            def log_message(self, _format, *_args):
                return

            def _reply(self, code: int, payload: dict) -> None:
                raw = json.dumps(payload).encode("utf-8")
                self.send_response(code)
                self.send_header("Content-Type", "application/json")
                self.send_header("Content-Length", str(len(raw)))
                self.end_headers()
                self.wfile.write(raw)

            def do_GET(self):
                if self.path == "/capabilities":
                    with outer._lock:
                        outer.caps_requests += 1
                        if outer.transient_503_remaining > 0:
                            outer.transient_503_remaining -= 1
                            self._reply(503, {"error": "starting"})
                            return
                        status = outer.caps_status
                    if status != 200:
                        self._reply(status, {"error": "rejected"})
                        return
                if self.headers.get("Authorization") != f"Bearer {BACKEND_TOKEN}":
                    self._reply(401, {"error": "unauthorized"})
                    return
                if self.path == "/capabilities":
                    self._reply(
                        200,
                        {
                            "backend": "mesh",
                            "api_version": "2.0",
                            "session_scope": "target",
                            "caller": {"role": "operator", "participant": None, "kinds": ["*"]},
                            "grants": {
                                "office_grants": ["agents_read", "overview", "board_read", "usage"],
                                "target_grants_by_port_type": {
                                    "headless": ["submit", "cancel", "contexts", "activity_stream"],
                                    "openshell": ["submit", "cancel", "contexts", "activity_stream"],
                                    "tmux": ["submit", "activity_stream"],
                                },
                            },
                            "limits": {"prompt_bytes": 1048576},
                        },
                    )
                    return
                if self.path == "/agents":
                    self._reply(
                        200,
                        {
                            "agent_details": [
                                {
                                    "agent": "hl-claude",
                                    "port_type": "headless",
                                    "presence": {"state": "idle"},
                                    "paused": False,
                                    "capabilities": {
                                        "selected_path": "ag_ui",
                                        "paths": [
                                            {
                                                "path_id": "ag_ui",
                                                "supports_streaming": True,
                                                "text_granularity": "delta",
                                                "supports_activity": True,
                                                "supports_cancel": True,
                                                "supports_reattach": False,
                                                "supports_feed_resume": False,
                                                "status_lookup": "delivery",
                                            }
                                        ],
                                        "supports_history": True,
                                        "supports_named_sessions": False,
                                        "supports_new_session": True,
                                        "supports_attachments": True,
                                    },
                                }
                            ]
                        },
                    )
                    return
                if self.path == "/board":
                    self._reply(
                        200,
                        {
                            "agents": [
                                {
                                    "agent": "hl-claude",
                                    "doing": [],
                                    "todo": [],
                                    "hold": [],
                                    "done": [],
                                }
                            ]
                        },
                    )
                    return
                self._reply(404, {"error": "not_found"})

        class QuietServer(ThreadingHTTPServer):
            allow_reuse_address = True

            def handle_error(self, request, client_address) -> None:
                return

        self._httpd = QuietServer(("127.0.0.1", port), Handler)
        self.port = self._httpd.server_address[1]
        self.url = f"http://127.0.0.1:{self.port}"
        self._thread = threading.Thread(target=self._httpd.serve_forever, daemon=True)
        self._thread.start()

    def close(self) -> None:
        self._httpd.shutdown()
        self._httpd.server_close()
        self._thread.join(timeout=2.0)


class OfficeConfigTests(unittest.TestCase):
    def _base_env(self) -> dict[str, str]:
        return {
            "BACKEND_KIND": "mesh",
            "BACKEND_URL": "http://127.0.0.1:8080/",
            "BACKEND_TOKEN": BACKEND_TOKEN,
            "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
            "TELEGRAM_ALLOWED_CHAT_IDS": "1001, 2002",
        }

    def test_valid_env_configs_and_secret_redaction(self) -> None:
        for url in ("http://127.0.0.1:8080/", "http://[::1]:8080", "http://localhost:8080"):
            cfg = load_office_config(dict(self._base_env(), BACKEND_URL=url))
            self.assertEqual(cfg.config.backend.kind, "mesh")
            self.assertEqual(cfg.config.backend.url, url.rstrip("/"))
            self.assertIsNone(cfg.config.backend.ca_file)
            self.assertEqual(cfg.config.telegram.allowed_chat_ids, frozenset({1001, 2002}))
            self.assertEqual(cfg.scope, "default")
            self.assertIsNone(cfg.telegram_api_base)
            self.assertNotIn(BACKEND_TOKEN, repr(cfg))
            self.assertNotIn(FAKE_BOT_TOKEN, repr(cfg))

        # HTTPS with absolute BACKEND_CA_FILE, alerts, scope, XDG_STATE_HOME, loopback TELEGRAM_API_BASE.
        env = dict(
            self._base_env(),
            BACKEND_URL="https://172.16.1.34:8080/",
            BACKEND_CA_FILE="/etc/h-mesh/ca.pem",
            TELEGRAM_ALERT_CHAT_IDS="1001",
            H_UI_SCOPE="hui/poc",
            XDG_STATE_HOME="/tmp/hui-office-state",
            TELEGRAM_API_BASE="http://[::1]:9000/",
        )
        cfg2 = load_office_config(env)
        self.assertEqual(cfg2.config.backend.url, "https://172.16.1.34:8080")
        self.assertEqual(cfg2.config.backend.ca_file, Path("/etc/h-mesh/ca.pem"))
        self.assertEqual(cfg2.config.telegram.alert_chat_ids, frozenset({1001}))
        self.assertEqual(cfg2.scope, "hui/poc")
        self.assertEqual(cfg2.state_dir, Path("/tmp/hui-office-state/h-ui"))
        self.assertEqual(cfg2.telegram_api_base, "http://[::1]:9000")

        # Empty optional env vars are treated as omitted.
        env3 = dict(
            self._base_env(),
            BACKEND_CA_FILE="",
            TELEGRAM_ALERT_CHAT_IDS="",
            H_UI_SCOPE="",
            TELEGRAM_API_BASE="",
        )
        cfg3 = load_office_config(env3)
        self.assertIsNone(cfg3.config.backend.ca_file)
        self.assertEqual(cfg3.config.telegram.alert_chat_ids, frozenset())
        self.assertEqual(cfg3.scope, "default")
        self.assertIsNone(cfg3.telegram_api_base)

    def test_rejects_invalid_env_negative_chat_ids_and_non_loopback_http(self) -> None:
        bad_cases = [
            {"BACKEND_KIND": "agent"},
            {"BACKEND_KIND": "other"},
            {"BACKEND_KIND": ""},
            {"BACKEND_URL": "http://172.16.1.34:8080"},
            {"BACKEND_URL": "http://user:pass@127.0.0.1:8080"},
            {"BACKEND_URL": "https://172.16.1.34:8080?x=1"},
            {"BACKEND_CA_FILE": "relative/ca.pem"},
            {"BACKEND_TOKEN": "token with spaces"},
            {"BACKEND_TOKEN": "tok\nBACKEND_KIND=mesh"},
            {"TELEGRAM_BOT_TOKEN": "invalid"},
            {"TELEGRAM_ALLOWED_CHAT_IDS": "-100123"},
            {"TELEGRAM_ALLOWED_CHAT_IDS": "1001,-100123"},
            {"TELEGRAM_ALLOWED_CHAT_IDS": "0"},
            {"TELEGRAM_ALLOWED_CHAT_IDS": "1001,0"},
            {"TELEGRAM_ALLOWED_CHAT_IDS": ""},
            {"TELEGRAM_ALERT_CHAT_IDS": "9999"},
            {"TELEGRAM_ALERT_CHAT_IDS": "-1001"},
            {"H_UI_SCOPE": "bad scope"},
            {"TELEGRAM_API_BASE": "https://api.telegram.org"},
            {"TELEGRAM_API_BASE": "http://10.0.0.5:8081"},
        ]
        for override in bad_cases:
            env = dict(self._base_env(), **override)
            with self.subTest(override=override), self.assertRaises(ConfigError) as caught:
                load_office_config(env)
            self.assertNotIn(BACKEND_TOKEN, str(caught.exception))
            self.assertNotIn(FAKE_BOT_TOKEN, str(caught.exception))


class OfficeRunnerAndSubprocessTests(unittest.TestCase):
    def test_isolated_import_check_has_zero_side_effects(self) -> None:
        code = (
            "import importlib.util, sys, threading\n"
            f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
            "spec = importlib.util.find_spec('h_ui.surfaces.telegram_office')\n"
            "assert spec is not None\n"
            "import h_ui.surfaces.telegram_office as mod\n"
            "assert threading.active_count() == 1\n"
            "assert hasattr(mod, 'load_office_config')\n"
            "assert hasattr(mod, 'run_office')\n"
        )
        res = subprocess.run(
            [sys.executable, "-I", "-c", code],
            env={},
            stdin=subprocess.DEVNULL,
            capture_output=True,
            text=True,
            timeout=5.0,
            check=False,
        )
        self.assertEqual(res.returncode, 0, res.stderr)

    def test_startup_retry_recovers_from_connection_refused_and_503(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Start with an unbound port (ConnectionRefused), then start the server after 0.25s.
            port = _free_loopback_port()
            bot_srv = LoopbackBotApiServer(FAKE_BOT_TOKEN)
            self.addCleanup(bot_srv.close)
            stop = threading.Event()
            started_srv: list[_LoopbackMeshOfficeServer] = []

            def _delayed_start() -> None:
                time.sleep(0.25)
                started_srv.append(_LoopbackMeshOfficeServer(port=port, transient_503_count=1))

            starter = threading.Thread(target=_delayed_start, daemon=True)
            starter.start()
            self.addCleanup(lambda: (starter.join(timeout=2.0), [s.close() for s in started_srv]))

            env = {
                "BACKEND_KIND": "mesh",
                "BACKEND_URL": f"http://127.0.0.1:{port}",
                "BACKEND_TOKEN": BACKEND_TOKEN,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "1001",
                "H_UI_SCOPE": "retry-test",
                "XDG_STATE_HOME": tmp,
                "TELEGRAM_API_BASE": bot_srv.url,
            }
            rc_holder: list[int] = []

            def _run() -> None:
                rc_holder.append(
                    run_office(
                        env,
                        startup_timeout=5.0,
                        initial_backoff=0.05,
                        max_backoff=0.1,
                        poll_timeout=1,
                        install_signals=False,
                        stop_event=stop,
                    )
                )

            runner = threading.Thread(target=_run, daemon=True)
            runner.start()
            try:
                bot_srv.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
                self.assertEqual(len(started_srv), 1)
                self.assertGreaterEqual(started_srv[0].caps_requests, 2)
            finally:
                stop.set()
                runner.join(timeout=5.0)
            self.assertEqual(rc_holder, [0])

    def test_startup_timeout_auth_401_and_bad_ca_exit_2(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            # 1. Persistent ConnectionRefused times out -> exit 2.
            dead_port = _free_loopback_port()
            env1 = {
                "BACKEND_KIND": "mesh",
                "BACKEND_URL": f"http://127.0.0.1:{dead_port}",
                "BACKEND_TOKEN": BACKEND_TOKEN,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "1001",
                "XDG_STATE_HOME": tmp,
            }
            t0 = time.monotonic()
            rc1 = run_office(
                env1,
                startup_timeout=0.35,
                initial_backoff=0.05,
                max_backoff=0.1,
                install_signals=False,
            )
            self.assertEqual(rc1, 2)
            self.assertGreaterEqual(time.monotonic() - t0, 0.25)

            # 2. HTTP 401 is non-transient -> exits 2 immediately (exactly 1 attempt).
            unauth_srv = _LoopbackMeshOfficeServer(caps_status=401)
            self.addCleanup(unauth_srv.close)
            env2 = dict(env1, BACKEND_URL=unauth_srv.url)
            t1 = time.monotonic()
            rc2 = run_office(env2, startup_timeout=10.0, initial_backoff=0.05, install_signals=False)
            self.assertEqual(rc2, 2)
            self.assertEqual(unauth_srv.caps_requests, 1)
            self.assertLess(time.monotonic() - t1, 2.0)

            # 3. Missing BACKEND_CA_FILE on HTTPS exits 2 immediately.
            env3 = dict(
                env1,
                BACKEND_URL="https://127.0.0.1:8443",
                BACKEND_CA_FILE=str(Path(tmp) / "missing-ca.pem"),
            )
            rc3 = run_office(env3, startup_timeout=10.0, install_signals=False)
            self.assertEqual(rc3, 2)

    def test_subprocess_execve_style_exit_codes_overview_and_sigterm(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            def run_sub(env: dict[str, str], *, extra_args: list[str] | None = None, timeout: float = 5.0):
                cmd = [
                    sys.executable,
                    "-I",
                    "-u",
                    "-c",
                    (
                        "import runpy, sys\n"
                        f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
                        "runpy.run_module('h_ui.surfaces.telegram_office', run_name='__main__', alter_sys=True)\n"
                    ),
                    *(extra_args or []),
                ]
                return subprocess.run(
                    cmd,
                    env=env,
                    stdin=subprocess.DEVNULL,
                    capture_output=True,
                    text=True,
                    timeout=timeout,
                    check=False,
                )

            # 1. Negative chat ID rejected -> exit 2, no secrets in stderr.
            res_bad = run_sub(
                {
                    "PATH": os.environ.get("PATH", ""),
                    "BACKEND_KIND": "mesh",
                    "BACKEND_URL": "http://127.0.0.1:8080",
                    "BACKEND_TOKEN": BACKEND_TOKEN,
                    "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                    "TELEGRAM_ALLOWED_CHAT_IDS": "-100123",
                    "XDG_STATE_HOME": tmp,
                }
            )
            self.assertEqual(res_bad.returncode, 2)
            self.assertNotIn(BACKEND_TOKEN, res_bad.stderr)
            self.assertNotIn(FAKE_BOT_TOKEN, res_bad.stderr)

            # 2. Telegram 401 on startup -> prompt exit 1, no secrets in stderr.
            mesh_srv = _LoopbackMeshOfficeServer()
            self.addCleanup(mesh_srv.close)
            bad_bot = LoopbackBotApiServer(FAKE_BOT_TOKEN, fail_method={"setMyCommands": (401, "Unauthorized")})
            self.addCleanup(bad_bot.close)
            t0 = time.monotonic()
            res_tg = run_sub(
                {
                    "PATH": os.environ.get("PATH", ""),
                    "BACKEND_KIND": "mesh",
                    "BACKEND_URL": mesh_srv.url,
                    "BACKEND_TOKEN": BACKEND_TOKEN,
                    "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                    "TELEGRAM_ALLOWED_CHAT_IDS": "1001",
                    "XDG_STATE_HOME": tmp,
                    "TELEGRAM_API_BASE": bad_bot.url,
                }
            )
            self.assertEqual(res_tg.returncode, 1)
            self.assertLess(time.monotonic() - t0, 4.0)
            self.assertNotIn(BACKEND_TOKEN, res_tg.stderr)
            self.assertNotIn(FAKE_BOT_TOKEN, res_tg.stderr)

            # 3. Full loopback office flow via `python3 -I -u -m h_ui.surfaces.telegram_office`
            #    (ignoring extra argv, stdin=/dev/null), unauthorized chat ignored, /overview answered,
            #    and SIGTERM stops promptly with exit 0.
            ok_bot = LoopbackBotApiServer(FAKE_BOT_TOKEN)
            self.addCleanup(ok_bot.close)
            env_ok = {
                "PATH": os.environ.get("PATH", ""),
                "BACKEND_KIND": "mesh",
                "BACKEND_URL": mesh_srv.url,
                "BACKEND_TOKEN": BACKEND_TOKEN,
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "1001",
                "H_UI_SCOPE": "office-subproc",
                "XDG_STATE_HOME": tmp,
                "TELEGRAM_API_BASE": ok_bot.url,
            }
            # Direct `-m h_ui.surfaces.telegram_office` with PYTHONPATH (no -I) AND `-I` via site-path:
            # here we verify `-I -u` boot matching os.execve (empty stdin, ignores extra argv).
            boot = (
                "import runpy, sys\n"
                f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
                "runpy.run_module('h_ui.surfaces.telegram_office', run_name='__main__', alter_sys=True)\n"
            )
            with subprocess.Popen(
                [sys.executable, "-I", "-u", "-c", boot, "--ignored-extra-arg"],
                env=env_ok,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as proc:
                try:
                    ok_bot.wait_for(lambda item: item[0] == "setMyCommands", timeout=5.0)
                    # Unauthorized chat silently ignored.
                    s0 = ok_bot.count()
                    ok_bot.updates.put(
                        {
                            "update_id": 1,
                            "message": {
                                "message_id": 10,
                                "chat": {"id": 9999, "type": "private"},
                                "from": {"id": 9999},
                                "text": "/overview",
                            },
                        }
                    )
                    time.sleep(0.15)
                    self.assertEqual(ok_bot.count(), s0)

                    # Authorized chat /overview reaches real loopback mesh_v2.
                    ok_bot.updates.put(
                        {
                            "update_id": 2,
                            "message": {
                                "message_id": 11,
                                "chat": {"id": 1001, "type": "private"},
                                "from": {"id": 1001},
                                "text": "/overview",
                            },
                        }
                    )
                    ok_bot.wait_for(
                        lambda item: item[0] == "sendMessage" and "hl-claude" in item[1].get("text", ""),
                        since=s0,
                        timeout=5.0,
                    )
                    t1 = time.monotonic()
                    proc.send_signal(signal.SIGTERM)
                    out, err = proc.communicate(timeout=5.0)
                    self.assertEqual(proc.returncode, 0, err)
                    self.assertLess(time.monotonic() - t1, 3.0)
                    self.assertIn("h-ui telegram_office", out)
                    self.assertNotIn(BACKEND_TOKEN, out + err)
                    self.assertNotIn(FAKE_BOT_TOKEN, out + err)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate(timeout=2.0)

            # 4. SIGTERM during startup backoff exits 0 promptly (never waits 30s).
            dead_port = _free_loopback_port()
            env_wait = dict(env_ok, BACKEND_URL=f"http://127.0.0.1:{dead_port}")
            with subprocess.Popen(
                [sys.executable, "-I", "-u", "-c", boot],
                env=env_wait,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as proc_wait:
                try:
                    assert proc_wait.stderr is not None
                    first_line = proc_wait.stderr.readline()
                    self.assertIn("waiting for backend", first_line)
                    t2 = time.monotonic()
                    proc_wait.send_signal(signal.SIGTERM)
                    _o, err2 = proc_wait.communicate(timeout=5.0)
                    self.assertEqual(proc_wait.returncode, 0, err2)
                    self.assertLess(time.monotonic() - t2, 2.0)
                finally:
                    if proc_wait.poll() is None:
                        proc_wait.kill()
                        proc_wait.communicate(timeout=2.0)

            # 5. Direct `-m h_ui.surfaces.telegram_office` (with PYTHONPATH, empty argv, stdin=/dev/null)
            #    verifies __main__.py directly on bad config -> exit 2.
            res_mod = subprocess.run(
                [sys.executable, "-s", "-u", "-m", "h_ui.surfaces.telegram_office"],
                env=dict(env_ok, PYTHONPATH=str(REPO_ROOT), BACKEND_KIND="agent"),
                stdin=subprocess.DEVNULL,
                capture_output=True,
                text=True,
                timeout=5.0,
                check=False,
            )
            self.assertEqual(res_mod.returncode, 2)
            self.assertNotIn(BACKEND_TOKEN, res_mod.stderr)
            self.assertNotIn(FAKE_BOT_TOKEN, res_mod.stderr)


class TelegramOfficeLiveReadOnlyTests(unittest.TestCase):
    @unittest.skipUnless(
        os.getenv("H_UI_TEST_MESH_URL") and os.getenv("H_UI_TEST_MESH_TOKEN"),
        "requires opt-in H_UI_TEST_MESH_URL / H_UI_TEST_MESH_TOKEN",
    )
    def test_optional_live_mesh_office_readonly(self) -> None:
        """Read-only live verification against an h-mesh office (zero writes, zero real Telegram)."""
        bot_srv = LoopbackBotApiServer(FAKE_BOT_TOKEN)
        self.addCleanup(bot_srv.close)
        with tempfile.TemporaryDirectory() as tmp:
            env = {
                "PATH": os.environ.get("PATH", ""),
                "BACKEND_KIND": "mesh",
                "BACKEND_URL": os.environ["H_UI_TEST_MESH_URL"],
                "BACKEND_TOKEN": os.environ["H_UI_TEST_MESH_TOKEN"],
                "TELEGRAM_BOT_TOKEN": FAKE_BOT_TOKEN,
                "TELEGRAM_ALLOWED_CHAT_IDS": "1001",
                "H_UI_SCOPE": "live-readonly-check",
                "XDG_STATE_HOME": tmp,
                "TELEGRAM_API_BASE": bot_srv.url,
            }
            ca = os.getenv("H_UI_TEST_MESH_CA")
            if ca:
                env["BACKEND_CA_FILE"] = ca

            boot = (
                "import runpy, sys\n"
                f"sys.path.insert(0, {str(REPO_ROOT)!r})\n"
                "runpy.run_module('h_ui.surfaces.telegram_office', run_name='__main__', alter_sys=True)\n"
            )
            with subprocess.Popen(
                [sys.executable, "-I", "-u", "-c", boot],
                env=env,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            ) as proc:
                try:
                    bot_srv.wait_for(lambda item: item[0] == "setMyCommands", timeout=15.0)
                    # Unauthorized chat silently ignored.
                    s0 = bot_srv.count()
                    bot_srv.updates.put(
                        {
                            "update_id": 1,
                            "message": {
                                "message_id": 100,
                                "chat": {"id": 9999, "type": "private"},
                                "from": {"id": 9999},
                                "text": "/overview",
                            },
                        }
                    )
                    time.sleep(0.2)
                    self.assertEqual(bot_srv.count(), s0)

                    # Read-only /overview, /board, /usage (zero writes, zero inference).
                    uid = 1
                    for cmd, expected in (
                        ("/overview", "hl-claude"),
                        ("/board all", "hl-claude"),
                        ("/usage", "Office usage"),
                    ):
                        uid += 1
                        since = bot_srv.count()
                        bot_srv.updates.put(
                            {
                                "update_id": uid,
                                "message": {
                                    "message_id": 100 + uid,
                                    "chat": {"id": 1001, "type": "private"},
                                    "from": {"id": 1001},
                                    "text": cmd,
                                },
                            }
                        )
                        bot_srv.wait_for(
                            lambda item, exp=expected: item[0] == "sendMessage"
                            and exp.lower() in item[1].get("text", "").lower(),
                            since=since,
                            timeout=10.0,
                        )

                    t0 = time.monotonic()
                    proc.send_signal(signal.SIGTERM)
                    out, err = proc.communicate(timeout=5.0)
                    self.assertEqual(proc.returncode, 0, err)
                    self.assertLess(time.monotonic() - t0, 3.0)
                    self.assertNotIn(os.environ["H_UI_TEST_MESH_TOKEN"], out + err)
                    self.assertNotIn(FAKE_BOT_TOKEN, out + err)
                finally:
                    if proc.poll() is None:
                        proc.kill()
                        proc.communicate(timeout=2.0)


if __name__ == "__main__":
    unittest.main()
