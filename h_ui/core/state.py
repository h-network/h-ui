"""Private per-owner indexes. Call under the controller lock, never store transcripts."""

from hashlib import sha256
import json
import os
from pathlib import Path
import secrets
from tempfile import NamedTemporaryFile

from .models import SessionSummary, UiError


class Index:
    def __init__(self, directory: Path, namespace, owner):
        key = sha256(json.dumps([namespace, owner]).encode()).hexdigest()
        self.path = directory / (key + ".json")
        self.data = {"target": None, "activity": True, "recent": [], "sessions": {}}
        try:
            self.data = json.loads(self.path.read_text(encoding="utf-8"))
        except FileNotFoundError:
            pass
        except (OSError, ValueError):
            raise UiError("Cannot load private session state.") from None

    def save(self):
        # A failed checkpoint must not authorize dispatch.
        path = None
        try:
            self.path.parent.mkdir(parents=True, mode=0o700, exist_ok=True)
            with NamedTemporaryFile("w", dir=self.path.parent, delete=False) as out:
                path = Path(out.name)
                json.dump(self.data, out)
                out.flush()
                os.fsync(out.fileno())
            path.replace(self.path)
        except OSError:
            raise UiError("Cannot save private session state.") from None
        finally:
            if path:
                path.unlink(missing_ok=True)

    def claim(self, key):
        if key is None:
            return True
        if key in self.data["recent"]:
            return False
        self.data["recent"] = (self.data["recent"] + [key])[-512:]
        self.save()
        return True

    def sessions(self, scope):
        return self.data["sessions"].get(scope, [])

    def summaries(self, scope):
        return tuple(SessionSummary(item["id"], item["label"], item["active"])
                     for item in self.sessions(scope))

    def active(self, scope):
        return next((item for item in self.sessions(scope) if item["active"]), None)

    def new(self, scope, *, named):
        previous = self.active(scope)
        items = self.sessions(scope) if named else []
        if previous:
            previous["active"] = False
        item = {"id": secrets.token_hex(12), "key": "hui-" + secrets.token_hex(16),
                "label": f"Chat {len(items) + 1}" if named else "Current thread", "active": True}
        self.data["sessions"][scope] = [item, *items]
        self.save()
        return previous

    def select(self, scope, session_id):
        items = self.sessions(scope)
        if not any(item["id"] == session_id for item in items):
            raise UiError("Session unavailable.")
        for item in items:
            item["active"] = item["id"] == session_id
        self.save()
