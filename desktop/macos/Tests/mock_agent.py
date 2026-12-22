"""Tiny scripted h-agent single-serve /api/v1 for trying the desktop app. Not shipped.

    python3 -I desktop/macos/Tests/mock_agent.py [--port 8765] [--token TOKEN]

Prints READY and the token's presence (never its value). Prompts: "rich" answers with markdown, "slow" runs
for 60 s unless cancelled, "fail" fails, "rich" answers with markdown (list, code, table),
anything else answers "echo: <prompt>".
No inference, no network beyond loopback.
"""
import argparse
import json
import re
import secrets
import threading
import time
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer

SESSION = "mock-session"
CAPS = {
    "mode": "standalone", "session": SESSION, "provider": "claude",
    "providers": {
        "claude": {"installed": True, "available": True, "streaming": "deltas",
                   "efforts": ["", "low", "high"],
                   "model": {"allowed": ["mock-small", "mock-large"], "preferences": [{"model": "mock-small"}]},
                   "accounts": [], "profiles": []},
        "codex": {"installed": True, "available": True, "streaming": "messages", "efforts": [],
                  "model": {"allowed": None, "preferences": []}, "accounts": [], "profiles": []},
        "gemini": {"installed": False, "available": False, "reason": "not_installed"},
    },
    "settings": {"skip_permissions": False, "mcp_injection": False, "capture": False,
                 "idle_compaction": False, "local_endpoint": True, "startup_profile": ""},
    "management": {"enabled": [], "operations": []},
    "limits": {"history": {"turns": {"default": 3, "max": 10},
                           "budget_bytes": {"default": 20000, "max": 100000},
                           "age_seconds": {"default": None, "max": 86400}},
               "prompt_bytes": 100000, "body_bytes": 150000},
}

RICH = """## Workspace summary

The **service** is healthy. Key points:

- Three CLIs are configured (`claude`, `codex`, `gemini`)
- History recall keeps *three* turns
- See [the docs](https://example.org/docs) for details

```python
def greet(name):
    return f"hello {name}"
```

| CLI | Status | Streaming |
| --- | --- | --- |
| claude | available | deltas |
| codex | available | messages |
| gemini | not installed | - |

> Nothing was changed in the workspace.
"""

DIFF = """Updated the shell and the composer.

```diff
diff --git a/desktop/shared/Sources/UI/Agent/PhoneShell.swift b/desktop/shared/Sources/UI/Agent/PhoneShell.swift
--- a/desktop/shared/Sources/UI/Agent/PhoneShell.swift
+++ b/desktop/shared/Sources/UI/Agent/PhoneShell.swift
@@ -14,9 +14,8 @@ struct PhoneMainView: View {
     ToolbarItem(placement: .topBarLeading) {
         Button { model.showStatus = true } label: { Image(systemName: "sidebar.left") }
     }
     ToolbarItem(placement: .principal) { Title(model: model) }
-    ToolbarItem(placement: .topBarTrailing) {
-        Button { model.showHistory = true } label: { Image(systemName: "clock") }
-    }
+    // History moved to the composer quick row
+    // .topBarTrailing stays clear for recovery actions
 }
```

And the row:

```diff
--- a/desktop/shared/Sources/UI/Agent/ComposerChips.swift
+++ b/desktop/shared/Sources/UI/Agent/ComposerChips.swift
@@ -1,3 +1,5 @@
 import SwiftUI
+
+struct ComposerChips: View {}
 // end
```
"""

RUNS = {}
HISTORY = []
LOCK = threading.Lock()


class Run:
    def __init__(self, prompt, provider):
        self.id = secrets.token_hex(16)
        self.provider = provider
        self.prompt = prompt
        self.events = []
        self.status = "running"
        self.cancelled = threading.Event()
        self.condition = threading.Condition()
        threading.Thread(target=self.play, daemon=True).start()

    def emit(self, kind, **fields):
        with self.condition:
            event = {"run_id": self.id, "provider": self.provider, "sequence": len(self.events) + 1,
                     "type": kind, **fields}
            if kind.startswith("run.") and kind != "run.started":
                event["status"] = kind[4:]
                self.status = kind[4:]
            self.events.append(event)
            self.condition.notify_all()

    def play(self):
        self.emit("run.started")
        if self.prompt.strip() == "slow":
            self.emit("assistant.delta", text="Working")
            if self.cancelled.wait(60):
                self.emit("run.cancelled")
                return
        if self.prompt.strip() == "fail":
            self.emit("run.failed", error={"code": "provider_error"})
            return
        if self.prompt.strip() == "long":
            for index, tool in enumerate(["Read gateway.py", "Check CSP rules", "Run stylelint", "Verify contrast"]):
                self.emit("tool.started", tool=tool, call_id=f"t{index}")
                time.sleep(0.6)
                self.emit("tool.completed", tool=tool, call_id=f"t{index}", outcome="error" if index == 2 else "ok")
            text = "".join(f"Paragraph {n}: the quick brown fox jumps over the lazy dog, again and again, to fill the screen.\n\n" for n in range(1, 40))
            for chunk in re.findall(r"[^\n]*\n\n", text):
                if self.cancelled.is_set():
                    self.emit("run.cancelled")
                    return
                self.emit("assistant.delta", text=chunk)
                time.sleep(0.5)
            self.emit("run.completed", response=text, model="mock-small", duration_ms=20000, usage={"input_tokens": 20, "output_tokens": 900})
            return
        answer = RICH if self.prompt.strip() == "rich" else DIFF if self.prompt.strip() == "diff" else "echo: " + self.prompt
        self.emit("tool.started", tool="Read", call_id="call-1")
        time.sleep(0.4)
        self.emit("tool.completed", tool="Read", call_id="call-1", outcome="ok")
        for word in re.findall(r"[^ \n]*\n+|[^ \n]+ ?|\n", answer):
            if self.cancelled.is_set():
                self.emit("run.cancelled")
                return
            self.emit("assistant.delta", text=word)
            time.sleep(0.01 if self.prompt.strip() in ("rich", "diff") else 0.15)
        with LOCK:
            HISTORY.append({"run_id": self.id, "prompt": self.prompt, "response": answer,
                            "completed_at": time.strftime("%Y-%m-%dT%H:%M:%SZ", time.gmtime())})
        self.emit("run.completed", response=answer, model="mock-small", duration_ms=900,
                  usage={"input_tokens": 12, "output_tokens": 7})


class Handler(BaseHTTPRequestHandler):
    token = ""

    def log_message(self, *_):
        pass

    def _send(self, status, data=None):
        raw = json.dumps(data).encode() if data is not None else b""
        self.send_response(status)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(raw)))
        self.end_headers()
        self.wfile.write(raw)

    def _allowed(self):
        if self.headers.get("Authorization") != "Bearer " + self.token:
            self._send(401, {"error": {"code": "unauthorized"}})
            return False
        return True

    def do_GET(self):
        if not self._allowed():
            return
        path, _, query = self.path.partition("?")
        if path == "/api/v1/capabilities":
            return self._send(200, CAPS)
        if path == f"/api/v1/sessions/{SESSION}/history":
            limit = int(re.search(r"limit=(\d+)", query)[1]) if "limit=" in query else 5
            with LOCK:
                saved = list(HISTORY)
            # Like the real agent: a page runs oldest to newest, the first page is the latest and
            # the cursor names the exchanges before it.
            upper = int(re.search(r"before=(\d+)", query)[1]) if "before=" in query else len(saved)
            lower = max(0, upper - limit)
            return self._send(200, {"conversation_id": SESSION, "exchanges": saved[lower:upper],
                                    "has_more": lower > 0, "next_cursor": str(lower) if lower > 0 else None})
        match = re.fullmatch(r"/api/v1/runs/([0-9a-f]{32})(/events)?", path)
        run = RUNS.get(match[1]) if match else None
        if not run:
            return self._send(404, {"error": {"code": "not_found"}})
        if not match[2]:
            body = {"run_id": run.id, "status": run.status}
            if run.status != "running":
                body["result"] = run.events[-1]
            return self._send(200, body)
        after = int(re.search(r"after=(\d+)", query)[1]) if "after=" in query else 0
        self.send_response(200)
        self.send_header("Content-Type", "text/event-stream")
        self.end_headers()
        sent = after
        while True:
            with run.condition:
                run.condition.wait_for(lambda: len(run.events) > sent, 10)
                batch = run.events[sent:]
            for event in batch:
                self.wfile.write(f"id: {event['sequence']}\ndata: {json.dumps(event)}\n\n".encode())
                self.wfile.flush()
                sent = event["sequence"]
                if event["type"] in ("run.completed", "run.cancelled", "run.failed"):
                    return
            if not batch:
                return

    def do_POST(self):
        if not self._allowed():
            return
        length = int(self.headers.get("Content-Length", "0"))
        raw = self.rfile.read(length) if length else b""
        if self.path == "/api/v1/runs":
            body = json.loads(raw)
            if any(r.status == "running" for r in RUNS.values()):
                return self._send(409, {"error": {"code": "busy"}})
            run = Run(body["prompt"], body.get("provider", "claude"))
            RUNS[run.id] = run
            return self._send(202, {"run_id": run.id, "status": "running"})
        match = re.fullmatch(r"/api/v1/runs/([0-9a-f]{32})/cancel", self.path)
        if match and match[1] in RUNS:
            run = RUNS[match[1]]
            if run.status != "running":
                return self._send(409, {"error": {"code": "finished"}})
            run.cancelled.set()
            return self._send(202, {"status": "cancelling"})
        self._send(404, {"error": {"code": "not_found"}})


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("--port", type=int, default=8765)
    parser.add_argument("--token", default="")
    args = parser.parse_args()
    Handler.token = args.token or secrets.token_urlsafe(24)
    server = ThreadingHTTPServer(("127.0.0.1", args.port), Handler)
    print(f"READY http://127.0.0.1:{args.port} token={'set' if Handler.token else 'missing'}", flush=True)
    if not args.token:
        # A generated token is written to a private file, never to the terminal.
        import os
        path = os.path.join(os.environ.get("TMPDIR", "/tmp"), f"mock-agent-{args.port}.token")
        fd = os.open(path, os.O_WRONLY | os.O_CREAT | os.O_TRUNC, 0o600)
        with os.fdopen(fd, "w") as out:
            out.write(Handler.token)
        print("token file:", path, flush=True)
    server.serve_forever()


if __name__ == "__main__":
    main()
