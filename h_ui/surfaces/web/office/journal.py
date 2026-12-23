"""Private, bounded claim journal. Neither requests nor responses are serialized."""
import hashlib
import json
import os
import stat
import tempfile

from ..policy import Problem
from .api import ID, matches, name


class Journal:
    def __init__(self, config, office):
        scope = json.dumps([config.backend, office]).encode()
        root = config.directory / "office"
        self.path = root / (hashlib.sha256(scope).hexdigest() + ".json")
        self.rows, self.contexts, self.revision = [], {}, 0
        try:
            root.mkdir(mode=0o700, parents=True, exist_ok=True)
            meta = root.lstat()
            if not stat.S_ISDIR(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o077:
                raise ValueError
            fd = os.open(self.path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
            with os.fdopen(fd, "rb") as f:
                meta = os.fstat(fd)
                if (not stat.S_ISREG(meta.st_mode) or meta.st_uid != os.geteuid() or meta.st_mode & 0o077
                        or meta.st_size > 1024**2):
                    raise ValueError
                data = json.load(f)
            self.rows, self.contexts, self.revision = data["rows"], data["contexts"], data["revision"]
            if (data["version"] != 1 or len(self.rows) > 512 or type(self.revision) is not int
                    or any(not name(k) or not matches(ID, v) for k, v in self.contexts.items())):
                raise ValueError
            for row in self.rows:
                if (not matches(ID, row["key"]) or not matches(ID, row["turn_id"])
                        or "stream" in row and not matches(ID, row["stream"])
                        or "agent" in row and not name(row["agent"])):
                    raise ValueError
                # Draft text is memory-only. Rebuild it from retained live
                # frames on restart instead of discarding the earlier deltas.
                row.pop("sequence", None)
                if row["phase"] == "pending":
                    row["phase"] = "admission_unknown"
        except FileNotFoundError:
            pass
        except (OSError, KeyError, TypeError, AttributeError, RecursionError):
            raise ValueError("Invalid office state.") from None
        self.save(changed=True)

    def save(self, *, changed=False):
        if changed:
            self.revision += 1
        tmp = None
        try:
            if self.path.is_symlink():
                raise OSError
            with tempfile.NamedTemporaryFile(dir=self.path.parent, mode="w", delete=False) as out:
                tmp = out.name
                json.dump(dict(version=1, revision=self.revision, rows=self.rows, contexts=self.contexts), out)
                out.flush()
                os.fsync(out.fileno())
            os.replace(tmp, self.path)
        except OSError:
            if tmp:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
            raise Problem(503, "state_failed", "Private office state unavailable.") from None
