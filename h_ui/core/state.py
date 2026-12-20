"""Private per-owner indexes. Call under the controller lock, never store transcripts."""

from hashlib import sha256
import json
import os
from pathlib import Path
import re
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
        # Older indexes used list length. Capture the high-water mark before
        # any rename or deletion can remove the only evidence of a number.
        if "last_chat_number" not in self.data:
            items = self.sessions("backend")
            numbers = [int(match[1]) for item in items
                       if (match := re.fullmatch(r"Chat ([0-9]+)", item["label"]))]
            self.data["last_chat_number"] = max([len(items), *numbers])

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
        label = "Current thread"
        if named:
            number = self.data["last_chat_number"] + 1
            labels = {item["label"] for item in items}
            while f"Chat {number}" in labels:
                number += 1
            self.data["last_chat_number"] = number
            label = f"Chat {number}"
        item = {"id": secrets.token_hex(12), "key": "hui-" + secrets.token_hex(16),
                "label": label, "active": True}
        self.data["sessions"][scope] = [item, *items]
        self.save()
        return previous

    def require_active(self, scope, session_id):
        item = self.active(scope)
        if not item or item["id"] != session_id:
            raise UiError("Active session changed. Open Sessions again.")
        return item

    def rename(self, scope, session_id, label):
        item = self.require_active(scope, session_id)
        label = label.strip() if isinstance(label, str) else ""
        if not 1 <= len(label) <= 48 or not label.isprintable():
            raise UiError("Use a name with 1 to 48 printable characters.")
        if any(s["id"] != session_id and s["label"] == label for s in self.sessions(scope)):
            raise UiError("That name is already in use.")
        item["label"] = label
        self.save()

    def remove_active(self, scope, session_id):
        self.sessions(scope).remove(self.require_active(scope, session_id))
        self.save()

    def select(self, scope, session_id):
        items = self.sessions(scope)
        if not any(item["id"] == session_id for item in items):
            raise UiError("Session unavailable.")
        for item in items:
            item["active"] = item["id"] == session_id
        self.save()
