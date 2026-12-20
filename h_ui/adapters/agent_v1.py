"""Standalone h-agent jobs, sequence replay and authoritative result recovery."""

from dataclasses import dataclass, replace
import re
import time

from ..core.backend import Accepted, Progress, Rejected, Result, Text, Uncertain
from ..core.tuning import validate_option
from ..core.usage import counters
from ..core.models import (
    Account, BackendSummary, Bound, Limits, Model, PathCaps, Profile,
    TargetCaps, TargetSummary, Tuning, UiError,
)
from ._http import HTTPError, Transport, reference, sse


_API = "/api/v1"
_REASONS = ("not_installed", "local_unsupported", "mcp_unsupported", "account_unavailable")


@dataclass
class Job:
    path: str
    provider: str
    after: int = 0
    reader: object = None


def _result(event):
    kind = event["type"]
    usage = counters(event["usage"]) if isinstance(event.get("usage"), dict) else None
    warnings = ("usage_incomplete",) if event.get("usage_is_incomplete") else ()
    if kind == "run.completed" and isinstance(event.get("response"), str):
        return Result("completed", event["response"], warnings=warnings, usage=usage)
    if kind == "run.cancelled":
        return Result("cancelled", warnings=warnings, usage=usage)
    if kind == "run.failed":
        code = event.get("error", {}).get("code", "")
        if code == "storage_failed":
            return Result("failed", event.get("response"), code, "Could not save this exchange.",
                          ("storage_failed",) + warnings, usage)
        if not re.fullmatch(r"[a-z_]{1,64}", code):
            code = "run_failed"
        return Result("failed", error_code=code, error_text="The run failed.",
                      warnings=warnings, usage=usage)
    raise UiError("Unknown job outcome.")


def _caps(info, limits):
    granularity = {"delta+message": "both", "delta": "delta", "message": "message"}[info["streaming"]]
    path = PathCaps("job", True, granularity, True, True, True, False, "job")
    model = info["model"]
    if "fixed" in model:
        selection = Model("fixed", model["fixed"])
    elif model["allowed"] is None:
        selection = Model("unrestricted", choices=tuple(p["model"] for p in model["preferences"]))
    else:
        selection = Model("allowed", choices=tuple(model["allowed"]))
    profiles = tuple(Profile(p["name"], p["history"]["turns"]) for p in info["profiles"])
    accounts = tuple(Account(a["name"], a["state"]) for a in info["accounts"])
    tuning = Tuning(selection, tuple(info["efforts"]), profiles, False, accounts)
    history = limits["history"]

    def bound(key):
        return Bound(history[key]["default"], history[key]["max"])

    return TargetCaps((path,), path, True, True, True, False, tuning,
                      Limits(limits["prompt_bytes"], bound("turns"), bound("age_seconds"), bound("budget_bytes")))


def _unavailable_reason(info):
    if not isinstance(info, dict):
        return "unknown"
    reason = info.get("reason")
    if info.get("available") is not True or info.get("installed") is not True or "reason" in info:
        return reason if reason in _REASONS else "unknown"
    # A missing optional selector does not invalidate a usable service default.
    accounts = info.get("accounts")
    if not isinstance(accounts, list) or any(
        not isinstance(a, dict) or not isinstance(a.get("name"), str)
        or a.get("state") not in ("prepared", "missing") for a in accounts
    ):
        return "unknown_account_state"
    return None


def _discovery(data, instance_id):
    """Keep disabled providers out of the roster and raw service details out of diagnostics."""
    if not isinstance(data, dict) or not isinstance(data.get("providers"), dict):
        raise UiError("Invalid service capabilities.")
    targets, unavailable = [], []
    for name, info in data["providers"].items():
        if name not in {"claude", "codex", "agy", "grok"}:
            continue
        reason = _unavailable_reason(info)
        if reason:
            unavailable.append((name, reason))
            continue
        try:
            caps = _caps(info, data["limits"])
        except (KeyError, AttributeError, TypeError):
            unavailable.append((name, "unknown"))
            continue
        targets.append(TargetSummary(reference(instance_id, name), name, "cli", "unknown", name,
                                     False, caps, frozenset({"submit", "cancel", "contexts"})))
    return tuple(targets), tuple(unavailable)


def _run_request(target, session, text, opts):
    """Only explicit, validated selectors may be added to the v1 run request."""
    for key, value in opts.items():
        validate_option(target.caps, key, value)
    return {"provider": target.cli, "conversation_id": session, "prompt": text, **opts}


class AgentV1:
    summary = BackendSummary("agent", "1.0.0", True, "backend")

    def __init__(self, config, *, scope="default"):
        if config.kind != "agent":
            raise UiError("Expected a standalone backend.")
        self.http = Transport(config)
        self.instance_id = reference("agent", config.url, scope)

    def list_targets(self):
        data = self.http.json("GET", _API + "/capabilities")
        targets, unavailable = _discovery(data, self.instance_id)
        self.summary = replace(self.summary, unavailable_clis=unavailable)
        return targets

    def submit(self, target, path_id, session, text, opts, cancel_signal):
        if path_id != "job" or not isinstance(opts, dict) or "submit" not in target.grants:
            return Rejected("invalid_request", "Unsupported turn options.")
        try:
            body = _run_request(target, session, text, opts)
        except UiError:
            return Rejected("invalid_request", "Unsupported turn options.")
        if cancel_signal.stopped.is_set():
            return Rejected("cancelled", "Stopped before submission.")
        try:
            reply = self.http.json("POST", _API + "/runs", body)
            run_id = reply.get("run_id")
            if isinstance(run_id, str) and re.fullmatch("[0-9a-f]{32}", run_id):
                return Accepted(Job(f"{_API}/runs/{run_id}", target.cli))
        except HTTPError as exc:
            if 400 <= exc.status < 500:
                return Rejected("busy" if exc.status == 429 else "rejected", str(exc))
        except UiError:
            pass
        return Uncertain()

    def cancel(self, job):
        data = self.http.json("POST", job.path + "/cancel")
        return "already_terminal" if "result" in data else "requested"

    def delete_session(self, session):
        if not isinstance(session, str) or not re.fullmatch(r"hui-[0-9a-f]{32}", session):
            raise UiError("Invalid conversation reference.")
        try:
            result = self.http.json("DELETE", _API + "/sessions/" + session)
        except HTTPError as exc:
            if exc.status == 404:
                return  # Empty sessions have no transcript yet.
            raise
        if result.get("forgotten") != session:
            raise UiError("Could not verify session deletion.")

    def status(self, job):
        data = self.http.json("GET", job.path)
        if data.get("run_id") != job.path.rsplit("/", 1)[1]:
            raise UiError("Unexpected job.")
        if "result" in data:
            if (data["result"].get("run_id") != data["run_id"] or
                    data["result"].get("provider") != job.provider):
                raise UiError("Unexpected terminal job.")
            return _result(data["result"])
        return Result("running" if data.get("status") in {"queued", "running", "cancelling"} else "uncertain")

    def _read(self, job):
        with self.http.request("GET", f"{job.path}/events?after={job.after}", stream=True) as stream:
            job.reader = stream
            try:
                yield from sse(stream.response)
            finally:
                job.reader = None

    def events(self, job):
        gap = False
        retries = segment = 0
        calls = {}
        while retries < 5:
            if not gap:
                try:
                    for cursor, name, event in self._read(job):
                        if name == "gap" or event.get("error") == "replay_gap":
                            gap = True
                            break
                        seq = event.get("sequence")
                        if (event.get("run_id") != job.path.rsplit("/", 1)[1] or
                                event.get("provider") != job.provider or type(seq) is not int or
                                cursor != str(seq)):
                            raise UiError("Unexpected event.")
                        if seq <= job.after:
                            continue
                        if seq != job.after + 1:
                            gap = True
                            break
                        kind = event["type"]
                        job.after, retries = seq, 0
                        if kind == "run.started":
                            yield Progress("input")
                        elif kind in ("assistant.delta", "assistant.message"):
                            yield Text(str(segment), event["text"], kind == "assistant.message")
                        elif kind in ("tool.started", "tool.completed"):
                            started = kind == "tool.started"
                            if started:
                                segment += 1
                            key = event.get("call_id")
                            local = calls.setdefault(key, str(len(calls))) if key else None
                            yield Progress("tool", local, event.get("tool"), "started" if started else "completed")
                        elif kind.startswith("run."):
                            yield _result(event)
                            return
                except HTTPError as exc:
                    if exc.status == 404:
                        break
                    gap = exc.status == 410
                except UiError:
                    pass
            try:
                result = self.status(job)
                if result.outcome != "running":
                    yield result
                    return
                if gap:
                    retries = 0
            except HTTPError as exc:
                if exc.status == 404:
                    break
            except UiError:
                pass
            time.sleep(min(0.25 * 2**retries, 2))
            retries += 1
        yield Result("uncertain", error_code="lost_job")

    def close(self, job):
        reader = job.reader
        if reader:
            reader.abort()
