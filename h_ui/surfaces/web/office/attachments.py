"""Session-bound file spools for office envelope messages."""
from contextlib import contextmanager
import os
from pathlib import Path
import secrets
import stat
import threading
import time

from h_ui import core

from ..gateway import safe_attachment_filename
from ..policy import Problem
from .api import ID, matches, name, permit


class Attachments:
    def init_attachments(self, config):
        self.attachment_lock = threading.RLock()
        self.attachment_owner = None
        self.attachment_refs = {}
        self.attachment_sources = {}
        self.attachment_bytes = 0
        self.reserved_attachment_bytes = 0
        self.active_uploads = 0
        self.attachment_dir = Path(config.directory) / "uploads" / "office"
        self.attachment_dir.mkdir(mode=0o700, parents=True, exist_ok=True)
        os.chmod(self.attachment_dir, 0o700)
        self._cleanup_attachment_spools()

    def _cleanup_attachment_spools(self):
        for entry in self.attachment_dir.iterdir():
            try:
                info = entry.stat(follow_symlinks=False)
                if (stat.S_ISREG(info.st_mode) and info.st_uid == os.geteuid()
                        and info.st_nlink == 1 and not info.st_mode & 0o077
                        and time.time() - info.st_mtime > 120):
                    entry.unlink()
            except OSError:
                continue

    def bind_session(self, sid):
        with self.attachment_lock:
            self.attachment_owner = sid
            stale = [item for item in self.attachment_refs.values() if item["owner"] != sid]
            for item in stale:
                self.attachment_refs.pop(item["alias"], None)
                self.attachment_bytes -= item["ref"].size_bytes
            self.attachment_sources = {key: alias for key, alias in self.attachment_sources.items()
                                       if key[0] == sid and alias in self.attachment_refs}
        for item in stale:
            self._unlink(item["path"])
        reconcile = getattr(self, "reconcile", None)
        if reconcile is not None:
            reconcile.set()

    def clear_session(self, sid):
        with self.attachment_lock:
            if sid != self.attachment_owner:
                return
            items = [item for item in self.attachment_refs.values() if item["owner"] == sid]
            self.attachment_refs.clear()
            self.attachment_sources.clear()
            self.attachment_bytes = 0
            self.attachment_owner = None
        for item in items:
            self._unlink(item["path"])

    def begin_upload(self, sid):
        self.bind_session(sid)
        with self.attachment_lock:
            if self.active_uploads >= 2:
                raise Problem(429, "upload_busy", "Too many uploads are active.")
            self.active_uploads += 1

    def end_upload(self):
        with self.attachment_lock:
            self.active_uploads = max(0, self.active_uploads - 1)

    def upload_limits(self, sid):
        self.bind_session(sid)
        self.refresh()
        supported = [a.get("attachment_max_bytes") for a in self.roster.agents.values()
                     if "attachments" in a["actions"]]
        if not supported:
            raise Problem(409, "disabled", "Attachments are unavailable.")
        return core.AttachmentLimits(min(supported), 4, 16, 900)

    def upload(self, sid, filename, stream, size_bytes, mime_type):
        limits = self.upload_limits(sid)
        if size_bytes > limits.max_bytes:
            raise Problem(413, "too_large", "File exceeds the attachment size limit.")
        source = Path(stream.name)
        try:
            src_info = source.stat(follow_symlinks=False)
            fd_info = os.fstat(stream.fileno())
        except OSError:
            raise Problem(400, "upload_length", "Upload spool is unavailable.") from None
        if (not stat.S_ISREG(src_info.st_mode) or src_info.st_ino != fd_info.st_ino
                or src_info.st_uid != os.geteuid() or src_info.st_nlink != 1 or src_info.st_size != size_bytes):
            raise Problem(400, "upload_length", "Upload spool is unavailable.")
        self._reserve(sid, size_bytes, limits.max_pending)
        alias = secrets.token_hex(16)
        path = self.attachment_dir / secrets.token_hex(16)
        try:
            os.replace(source, path)
            os.chmod(path, 0o600)
            ref = core.AttachmentRef(alias, safe_attachment_filename(filename), mime_type, size_bytes, "out")
            self._register(sid, ref, path, pending=True, alias=alias)
        except Exception:
            self._release_reservation(size_bytes)
            self._unlink(path)
            raise
        self._release_reservation(size_bytes)
        return {"attachment_id": alias, "filename": ref.filename, "mime_type": ref.mime_type,
                "size_bytes": ref.size_bytes, "direction": ref.direction}

    def _reserve(self, sid, size, max_pending):
        with self.attachment_lock:
            self._expire_attachments()
            pending = sum(1 for item in self.attachment_refs.values()
                          if item["owner"] == sid and item.get("pending"))
            owned_bytes = sum(item["ref"].size_bytes for item in self.attachment_refs.values()
                              if item["owner"] == sid)
            total_bytes = sum(item["ref"].size_bytes for item in self.attachment_refs.values())
            if (pending + self.active_uploads > max_pending
                    or owned_bytes + self.reserved_attachment_bytes + size > 32 * 1024 * 1024
                    or total_bytes + self.reserved_attachment_bytes + size > 128 * 1024 * 1024):
                raise Problem(429, "attachment_quota", "Pending attachment limit reached.")
            self.reserved_attachment_bytes += size

    def _release_reservation(self, size):
        with self.attachment_lock:
            self.reserved_attachment_bytes = max(0, self.reserved_attachment_bytes - size)

    def _register(self, sid, ref, path, *, pending, alias=None, source_stream=None):
        alias = alias or ref.attachment_id
        with self.attachment_lock:
            self.attachment_refs[alias] = {"alias": alias, "owner": sid, "ref": ref, "path": Path(path),
                                           "pending": pending, "claimed": False,
                                           "expires": time.monotonic() + 900}
            if source_stream:
                self.attachment_sources[(sid, source_stream)] = alias
            self.attachment_bytes += ref.size_bytes
        return {"attachment_id": alias, "filename": safe_attachment_filename(ref.filename),
                "mime_type": ref.mime_type, "size_bytes": ref.size_bytes, "direction": ref.direction}

    def _expire_attachments(self):
        now = time.monotonic()
        expired = [item for item in self.attachment_refs.values()
                   if item["expires"] <= now and not item.get("claimed")]
        for item in expired:
            self.attachment_refs.pop(item["alias"], None)
            self.attachment_bytes -= item["ref"].size_bytes
            for key, alias in tuple(self.attachment_sources.items()):
                if alias == item["alias"]:
                    self.attachment_sources.pop(key, None)
        for item in expired:
            self._unlink(item["path"])

    @staticmethod
    def _unlink(path):
        try:
            Path(path).unlink()
        except OSError:
            pass

    def discard(self, sid, alias):
        with self.attachment_lock:
            self._expire_attachments()
            item = self.attachment_refs.get(alias)
            if not item or item["owner"] != sid or not item["pending"]:
                raise Problem(404, "not_found", "Attachment not found.")
            if item.get("claimed"):
                raise Problem(409, "attachment_claimed", "Attachment is already being sent.")
            self.attachment_refs.pop(alias, None)
            self.attachment_bytes -= item["ref"].size_bytes
        self._unlink(item["path"])
        return {"deleted": alias}

    def download(self, sid, alias):
        with self.attachment_lock:
            self._expire_attachments()
            item = self.attachment_refs.get(alias)
            if not item or item["owner"] != sid:
                raise Problem(404, "not_found", "Attachment not found.")
            path, ref = item["path"], item["ref"]

        @contextmanager
        def result():
            try:
                source = open(path, "rb", buffering=0)
            except OSError:
                raise Problem(404, "not_found", "Attachment not found.") from None
            with source:
                info = os.fstat(source.fileno())
                if not stat.S_ISREG(info.st_mode) or info.st_nlink != 1 or info.st_size != ref.size_bytes:
                    raise Problem(404, "not_found", "Attachment not found.")
                yield core.AttachmentDownload(ref.filename, ref.mime_type, ref.size_bytes), iter(lambda: source.read(64 * 1024), b"")
        return result()

    def claim_attachment(self, sid, alias, agent):
        with self.attachment_lock:
            self._expire_attachments()
            item = self.attachment_refs.get(alias)
            permit(item and item["owner"] == sid and item.get("pending") and not item.get("claimed"))
            target = self.target(agent, "attachments")
            item["claimed"] = True
            return item, target

    def finish_attachment(self, item, *, admitted, stream_id=None):
        with self.attachment_lock:
            current = self.attachment_refs.get(item["alias"])
            if current is not item:
                return
            if admitted:
                item["pending"] = False
                item["claimed"] = False
                item["ref"] = core.AttachmentRef(item["alias"], item["ref"].filename,
                                                  item["ref"].mime_type, item["ref"].size_bytes, "in")
                if matches(ID, stream_id):
                    item["stream_id"] = stream_id
                    self.attachment_sources[(item["owner"], stream_id)] = item["alias"]
            else:
                self.attachment_refs.pop(item["alias"], None)
                self.attachment_bytes -= item["ref"].size_bytes
        if not admitted:
            self._unlink(item["path"])

    def inbound_attachment(self, sid, stream_id, item, max_bytes):
        key = (sid, stream_id)
        with self.attachment_lock:
            existing = self.attachment_sources.get(key)
            if existing and existing in self.attachment_refs:
                ref = self.attachment_refs[existing]["ref"]
                return ({"attachment_id": existing, "filename": ref.filename, "mime_type": ref.mime_type,
                         "size_bytes": ref.size_bytes, "direction": ref.direction}, None)
            from h_ui.office.contract import parse_attachment_payload
            attachment, error = parse_attachment_payload(item.get("payload"), max_bytes=max_bytes)
            if attachment is None:
                return None, "invalid_reply_file"
            self._reserve(sid, len(attachment.data), 256)
            alias = secrets.token_hex(16)
            path = self.attachment_dir / secrets.token_hex(16)
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY | getattr(os, "O_NOFOLLOW", 0), 0o600)
                with os.fdopen(fd, "wb", buffering=0) as target:
                    view = memoryview(attachment.data)
                    while view:
                        written = target.write(view)
                        view = view[written:]
                ref = core.AttachmentRef(alias, safe_attachment_filename(attachment.filename), attachment.mime_type,
                                         len(attachment.data), "out")
                result = self._register(sid, ref, path, pending=False, source_stream=stream_id)
            except Exception:
                self._unlink(path)
                self._release_reservation(len(attachment.data))
                raise
            self._release_reservation(len(attachment.data))
            return result, None
