"""Local scripted single-serve fixture for the Web demo and contract suite only."""
from contextlib import contextmanager
import importlib.util
import os
from pathlib import Path
import shutil
import sys
import tempfile


@contextmanager
def scripted_agent():
    """Yield the pinned test fixture with .url and .token. No real vendors."""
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
