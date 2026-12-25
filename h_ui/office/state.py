"""One private checkpoint per pairing. The surface holds the bot lease."""
import hashlib
import json
import os
from pathlib import Path
import re
import stat
import tempfile
from contextlib import suppress

from . import contract
from .models import OfficeError


def unsafe():
    return OfficeError("state", "Office checkpoint is unsafe or unreadable.")


class State:
    def __init__(self, directory, scope):
        tag = hashlib.sha256(json.dumps(scope).encode()).hexdigest()
        root = Path(directory)
        self.path = root / ("office-" + tag + ".json")
        self.data = dict(version=2, contexts={}, control=None, scope=tag, selected=None, activity=True, revision=0,
                         events=None, messages=None, alerts=None, seen=[], incoming=[], notified=[], sends=[])
        try:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            self._private(root.lstat(), stat.S_IFDIR | 0o700)
            try:
                fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            except FileNotFoundError:
                return
            with os.fdopen(fd, "rb") as f:
                self._private(os.fstat(f.fileno()), stat.S_IFREG | 0o600)
                saved = json.load(f)
            if isinstance(saved, dict) and saved.get("version") == 1:
                saved.update(version=2, contexts={}, control=None)
            self._validate(saved)
            self.data = saved
        except (OSError, ValueError, TypeError, KeyError, RecursionError, OfficeError):
            raise unsafe() from None

    @staticmethod
    def _private(meta, mode):
        if meta.st_uid != os.getuid() or meta.st_mode != mode:
            raise unsafe()

    def _validate(self, saved):
        if (not isinstance(saved, dict) or saved.keys() != self.data.keys()
                or saved["scope"] != self.data["scope"] or saved["version"] != 2
                or type(saved["activity"]) is not bool or type(saved["revision"]) is not int
                or saved["selected"] is not None and not contract.NAME.fullmatch(saved["selected"])):
            raise unsafe()
        contexts = saved["contexts"]
        if not isinstance(contexts, dict) or any(
                not contract.NAME.fullmatch(k) or not re.fullmatch(r"hui-[0-9a-f]{32}", v)
                for k, v in contexts.items()):
            raise unsafe()
        control = saved["control"]
        if control is not None and (
                not isinstance(control, dict) or not contract.NAME.fullmatch(control["agent"])
                or not contract.ID.fullmatch(control["key"])
                or control["stream"] is not None and not contract.ID.fullmatch(control["stream"])
                or control["ticket"] is not None and not contract.ID.fullmatch(control["ticket"])
                or control["action"] not in ("pause", "resume", "hire", "retire", "broadcast", "ticket", "switch_port")):
            raise unsafe()
        for name in ("events", "messages", "alerts"):
            if saved[name] is not None:
                contract.cursor(saved[name])
        for name in ("seen", "incoming", "notified"):
            if not isinstance(saved[name], list) or not all(isinstance(s, str) for s in saved[name]):
                raise unsafe()
        if not isinstance(saved["sends"], list):
            raise unsafe()
        for row in saved["sends"]:
            if (not contract.NAME.fullmatch(row["agent"]) or type(row["prompt"]) is not int
                    or not contract.ID.fullmatch(row["turn"]) or not contract.ID.fullmatch(row["key"])
                    or row["phase"] not in ("pending", "admitted", "answered", "uncertain", "rejected", "failed")):
                raise unsafe()
            if row["phase"] in ("admitted", "answered", "failed"):
                if not all(contract.ID.fullmatch(row[k]) for k in ("stream", "correlation")):
                    raise unsafe()

    def save(self):
        try:
            with tempfile.NamedTemporaryFile(dir=self.path.parent, delete=False) as f:
                tmp = f.name
                f.write(json.dumps(self.data).encode())
                f.flush()
                os.fsync(f.fileno())
            os.replace(tmp, self.path)
            fd = os.open(self.path.parent, os.O_DIRECTORY)
            try:
                os.fsync(fd)
            finally:
                os.close(fd)
        except OSError:
            with suppress(OSError, UnboundLocalError):
                os.unlink(tmp)
            raise unsafe() from None
