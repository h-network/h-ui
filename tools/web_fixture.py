"""Local scripted single-serve fixture for the Web demo and contract suite only."""
from contextlib import contextmanager
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile


@contextmanager
def scripted_agent(*, attachment_demo=False):
    """Yield the pinned test fixture with .url and .token. No real vendors."""
    if attachment_demo:
        # This in-repository fixture adds local attachment routes and terminal/history
        # metadata so the demo can visit the approved UI states without a real service.
        from tests.test_telegram_surface import BACKEND_TOKEN, _ConfigurableExpandedServer

        server = _ConfigurableExpandedServer()
        server.token = BACKEND_TOKEN
        available = "d" * 32
        evicted = "e" * 32
        payload = b"Fixture attachment content.\n"
        server.attachments[available] = ("retained-summary.csv", "text/csv", payload)
        server.attachments["f" * 32] = ("architecture.svg", "image/svg+xml", b"<svg></svg>")
        server.terminal_attachments = [
            {"attachment_id": available, "filename": "retained-summary.csv",
             "mime_type": "text/csv", "size_bytes": len(payload), "direction": "out"},
            {"attachment_id": "f" * 32, "filename": "architecture.svg",
             "mime_type": "image/svg+xml", "size_bytes": 24, "direction": "out"},
        ]
        server.terminal_attachment_error = "too_many_files"
        server.attachment_upload_delay_s = 1.5
        server.attachment_fail_once_filename = "demo-retry-me.bin"
        server.history_pages = [
            {"run_id": "1" * 32, "prompt": "Earlier export", "response": "The file is no longer retained.",
             "completed_at": "2026-12-24T09:00:00Z", "attachments": [
                 {"attachment_id": evicted, "filename": "evicted-export.html", "mime_type": "text/html",
                  "size_bytes": 1536, "direction": "out"}], "attachment_error": "outbox_unavailable"},
            {"run_id": "2" * 32, "prompt": "Review these files", "response": "The CSV is ready. The SVG stays download-only.",
             "completed_at": "2026-12-25T01:00:00Z", "attachments": [
                 {"attachment_id": available, "filename": "retained-summary.csv", "mime_type": "text/csv",
                  "size_bytes": len(payload), "direction": "out"},
                 {"attachment_id": "f" * 32, "filename": "architecture.svg", "mime_type": "image/svg+xml",
                  "size_bytes": 24, "direction": "out"}]},
        ]
        try:
            yield server
        finally:
            server.close()
        return

    source = os.environ.get("H_UI_AGENT_SOURCE")
    if not source:
        raise RuntimeError("Set H_UI_AGENT_SOURCE to a local h-agent 6507f4a checkout.")
    root = Path(source).resolve()
    spec = importlib.util.spec_from_file_location("web_serve_fixture", root / "tests/ci/serve_contract_test.py")
    fixture = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(fixture)
    with tempfile.TemporaryDirectory() as work:
        server = fixture.Contract()
        server.root = Path(work)
        server.bin = server.root / "install/bin"
        server.bin.mkdir(parents=True)
        for item in (root / "h-app").iterdir():
            if item.is_file():
                dest = server.bin / item.name
                shutil.copyfile(item, dest)
                dest.chmod(0o644 if item.suffix == ".py" else 0o755)
        for provider in fixture.PROVIDERS:
            exe = server.bin / provider
            exe.write_text(fixture.RECORDER)
            exe.chmod(0o700)
        (server.bin / "python3").symlink_to(sys.executable)
        try:
            server.setUp()
            server.url = f"http://127.0.0.1:{server.port}"
            yield server
        finally:
            server.doCleanups()
