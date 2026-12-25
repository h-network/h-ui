"""One-shot operator actions and the safe read side of the paired office."""
from __future__ import annotations

import secrets

from . import contract
from .models import OfficeError, WriteResult


def denied():
    return OfficeError("forbidden", "This office action is unavailable.")


def _line(value):
    return isinstance(value, str) and value.strip() and value.isprintable()


def _limit(value):
    if type(value) is not int or not 1 <= value <= 100:
        raise denied()
    return value


class OfficeControls:
    """Controller operations. Never hold the turn lock over HTTP."""

    def _retirable(self):
        if "agents_admin" not in self.info.grants:
            return ()
        excluded = {self.data["selected"], self.retiring, self.info.lead}
        if self.active:
            excluded.add(self.active["agent"])
        excluded.update(row["agent"] for row in self.data["sends"]
                        if row["phase"] in ("pending", "admitted", "uncertain") and not row.get("terminal"))
        return tuple(a.name for a in self.info.agents if a.name not in excluded and a.switching is None)

    def providers(self):
        self._require("agents_admin")
        self._require("providers")
        return self.api.providers()

    def board(self, agent=None):
        self._require("board_read")
        names = {a.name for a in self.info.agents}
        if agent is not None and agent not in names:
            raise denied()
        return tuple(t for t in self.api.board(agent) if t.agent in names)

    def dead(self, agent, limit=10):
        self._require("agents_read")
        if self.info.role != "operator" or not (self._find(agent) or agent == "host" and agent in self.info.registry):
            raise denied()
        return self.api.dead(agent, _limit(limit))

    def status(self, agent):
        self._require("agents_read")
        if not self._find(agent):
            raise denied()
        return self.api.status(agent)

    def history(self, agent, limit=10):
        with self.lock:
            self._require("agents_read")
            if not getattr(self._find(agent), "can_history", False):
                raise denied()
            context = self.data["contexts"].get(agent)
        if not context:
            return ()
        turns = self.api.history(agent, context, _limit(limit))
        with self.lock:
            if context != self.data["contexts"].get(agent) or not getattr(self._find(agent), "can_history", False):
                raise denied()
        return turns

    def _confirm(self, dedup_key, confirmed, revision, *grants):
        if confirmed is not True or type(revision) is not int:
            raise denied()
        with self.lock:
            if self.is_duplicate(dedup_key):
                return False
            self._check(revision)
            for grant in grants:
                self._require(grant)
            # Even a failed discovery spends this confirmation. Incrementing the
            # revision also invalidates a second tap with a different update ID.
            self._claim(dedup_key)
            self._save(changed=True)
        self._refresh()
        with self.lock:
            for grant in grants:
                self._require(grant)
            self._check(revision + 1)
        return True

    def new_session(self, agent, dedup_key, *, confirmed=False, revision=None):
        if not self._confirm(dedup_key, confirmed, revision, "agents_read"):
            return self.snapshot()
        with self.lock:
            self._check(revision + 1)
            if (not getattr(self._find(agent), "can_new", False)
                    or getattr(self._find(agent), "switching", None) is not None
                    or self.active and self.active["agent"] == agent):
                raise denied()
            self.data["contexts"][agent] = "hui-" + secrets.token_hex(16)
            self._save(changed=True)
            return self.snapshot()

    def _write(self, revision, operation, agent, send, *, verify=None, ticket_id=None):
        # Never persist names of accounts, prompts, ticket content or credentials.
        record = dict(action=operation, agent=agent, key=secrets.token_hex(16), ticket=ticket_id, stream=None)
        with self.lock:
            self._check(revision + 1)
            if self.stopped.is_set():
                raise denied()
            previous = self.data["control"]
            self.data["control"] = record
            self._save()
        try:
            sid = send(record["key"])
        except OfficeError as exc:
            reserved = exc.status == 409 and operation in ("broadcast", "pause", "resume")
            if reserved or exc.status is None or exc.status in (408, 429) or not 400 <= exc.status < 500:
                raise OfficeError("uncertain", "Admission unknown. Check the office before acting again.") from None
            with self.lock:
                if self.data["control"] is record:
                    self.data["control"] = previous
                    self._save()
            if exc.status == 409:
                if operation == "switch_port" and exc.code == "swap_in_progress":
                    raise exc
                raise OfficeError("conflict", "Office state changed. Check the roster or board.", 409) from None
            if exc.status == 403:
                self.presence_refresh.set()
                self.wake.set()
            raise
        with self.lock:
            record["stream"] = sid
            self._save()
        if verify:
            for delay in (0, .1, .25):
                if self.stopped.wait(delay):
                    break
                try:
                    if verify():
                        return WriteResult(sid, "verified", ticket_id)
                except OfficeError:
                    break  # Admitted. Failed readback cannot establish the effect.
        return WriteResult(sid, "queued", ticket_id)

    def hire(self, name, cli, port_type, provider, dedup_key, *, model=None, effort=None,
             confirmed=False, revision=None):
        if (not isinstance(name, str) or not contract.NAME.fullmatch(name) or name.isdigit()
                or name in contract.INFRA or cli not in contract.CLIS or port_type not in (*contract.LIVE, "tmux")
                or effort not in (None, "low", "medium", "high")
                or port_type == "tmux" and (model is not None or effort is not None)):
            raise denied()
        if not self._confirm(dedup_key, confirmed, revision, "agents_admin", "providers"):
            return None
        if name in self.info.registry:
            raise denied()
        choices = [p for p in self.providers() if p.name == provider]
        if len(choices) != 1 or model not in (None, choices[0].model, choices[0].small_model):
            raise denied()
        body = dict(name=name, cli=cli, port_type=port_type, provider=provider)
        if model is not None:
            body["model"] = model
        if effort is not None:
            body["effort"] = effort

        def verified():
            return any(a.name == name and a.port_type == port_type and a.cli == cli and a.provider == provider
                       for a in self._refresh().agents)

        return self._write(revision, "hire", name, lambda key: self.api.hire(body, key), verify=verified)

    def retire(self, agent, typed_name, dedup_key, *, confirmed=False, revision=None):
        if typed_name != agent:
            raise denied()
        if not self._confirm(dedup_key, confirmed, revision, "agents_admin"):
            return None
        with self.lock:
            if agent not in self._retirable() or self.retiring is not None:
                raise denied()
            self.retiring = agent
        try:
            current = self.api.agent(agent)
            if current.get("lead") or current.get("port_type") != getattr(self._find(agent), "port_type", None):
                raise denied()
            return self._write(revision, "retire", agent, lambda key: self.api.retire(agent, key),
                               verify=lambda: agent not in self._refresh().registry)
        finally:
            with self.lock:
                self.retiring = None

    def add_ticket(self, agent, title, description, dedup_key, *, priority=None, confirmed=False, revision=None):
        if (not _line(title) or not isinstance(description, str) or not description.strip()
                or priority is not None and not _line(priority)):
            raise denied()
        if not self._confirm(dedup_key, confirmed, revision, "board_write"):
            return None
        if not self._find(agent):
            raise denied()
        tid = secrets.token_hex(16)
        body = dict(title=title.strip(), description=description.strip(), id=tid)
        if priority is not None:
            body["priority"] = priority.strip()
        def verified():
            return any(t.id == tid for t in self.board(agent))
        return self._write(revision, "ticket", agent, lambda key: self.api.add_ticket(agent, body, key),
                           ticket_id=tid, verify=verified if "board_read" in self.info.grants else None)

    def switch_port(self, agent, port_type, dedup_key, *, model=None, effort=None, confirmed=False, revision=None):
        if (port_type not in ("headless", "tmux") or model is not None and not isinstance(model, str)
                or effort is not None and effort not in ("low", "medium", "high")):
            raise denied()
        if not self._confirm(dedup_key, confirmed, revision, "agents_switch_port"):
            return None
        with self.lock:
            target = self._find(agent)
            if (self.info.role != "operator" or not target or not target.can_switch_port or target.switching is not None
                    or target.port_type == port_type):
                raise denied()
            if port_type == "headless":
                if model is not None and model not in target.switch_models:
                    raise denied()
                if effort is not None and effort not in target.switch_efforts:
                    raise denied()
            elif model is not None or effort is not None:
                raise denied()
            body = {"port_type": port_type}
            if model is not None:
                body["model"] = model
            if effort is not None:
                body["effort"] = effort

        result = self._write(revision, "switch_port", agent,
                             lambda key: self.api.switch_port(agent, port_type, body, key))
        self.presence_refresh.set()
        self.wake.set()
        return result

    def broadcast(self, text, dedup_key, *, confirmed=False, revision=None):
        if not isinstance(text, str) or not text.strip():
            raise denied()
        if not self._confirm(dedup_key, confirmed, revision, "broadcast"):
            return None
        if not self.info.can_broadcast:
            raise denied()
        raw = self.api.envelope({"text": text}, self.info.limit)
        return self._write(revision, "broadcast", "all", lambda key: self.api.submit("all", raw, key)[0])

    def set_paused(self, agent, paused, dedup_key, *, confirmed=False, revision=None):
        if type(paused) is not bool:
            raise denied()
        if not self._confirm(dedup_key, confirmed, revision, "agents_admin"):
            return None
        target = self._find(agent)
        if not self.info.can_pause or not target or target.paused == paused or target.switching is not None:
            raise denied()
        kind = "PauseAgent" if paused else "ResumeAgent"
        raw = self.api.envelope({"kind": kind, "payload": {"agent": agent}}, self.info.limit)
        def verified():
            return any(a.name == agent and a.paused == paused for a in self._refresh().agents)
        return self._write(revision, "pause" if paused else "resume", agent,
                           lambda key: self.api.submit("host", raw, key)[0], verify=verified).stream_id
