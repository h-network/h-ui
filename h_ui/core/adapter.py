"""Loopback HTTP and complete-record SSE for h-agent single-serve."""
from __future__ import annotations

from contextlib import contextmanager
from dataclasses import asdict, dataclass
import http.client
import json
import re
from urllib.parse import quote, urlencode, urlsplit

from .models import (
    AccountInfo, ControllerError, Exchange, HistoryLimits, HistoryPage,
    HostSettings, ProfileInfo, ProviderInfo, Tuning,
)

_RUN = re.compile(r"[0-9a-f]{32}")
_MODEL = re.compile(r"[A-Za-z0-9][A-Za-z0-9._:/@+-]{0,199}")
_NAME = re.compile(r"[A-Za-z0-9_-][A-Za-z0-9_.-]{0,199}")
_MAX = 5 * 1024 * 1024
_MESSAGES = {
    "busy": "Still working. Use Stop or /cancel before starting another run.",
    "provider_unavailable": "Provider is unavailable. Select another CLI.",
    "model_fixed": "Model is fixed by the backend.",
    "account_missing": "Account is unavailable.",
    "account_conflict": "Account conflicts with the selected provider.",
    "invalid_cursor": "History cursor expired. Run /history again.",
    "history_unavailable": "History is currently unavailable.",
    "exchange_too_large": "Saved exchange is too large to display.",
    "prompt_too_large": "Message exceeds the backend prompt limit.",
    "body_too_large": "Encoded request exceeds the backend body limit.",
    "invalid_prompt": "Send a nonblank text prompt without NUL characters.",
    "invalid_effort": "Choose an advertised effort level.",
    "invalid_model": "Choose a model allowed by the selected CLI.",
    "invalid_history": "Memory setting is outside the advertised limits.",
    "storage_failed": "Could not save this exchange.",
    "runner_failed": "The runner stopped unexpectedly.",
    "auth_required": "The provider requires authentication on the host.",
    "rate_limited": "The provider rate-limited the request.",
    "provider_error": "The provider reported a server error.",
    "missing_vendor": "The CLI executable is unavailable.",
    "invalid_vendor_output": "The CLI returned an invalid result.",
    "launch_failed": "The CLI could not start.",
    "vendor_failed": "The CLI exited unsuccessfully.",
    "vendor_error": "The CLI could not finish this turn.",
    "execution_error": "The run failed during execution.",
    "max_turns": "The run reached its turn limit.",
    "budget_exceeded": "The run reached its budget limit.",
    "refused": "The provider declined to answer.",
    "limit_reached": "The provider reached a usage or turn limit.",
}
_CODES = set(_MESSAGES) | {
    "finished", "invalid_request", "invalid_profile", "invalid_account", "not_found",
    "replay_expired", "invalid_provider", "invalid_session", "run_failed", "cancelled",
    "invalid_response", "invalid_output", "runner_unavailable", "stopping", "startup_timeout",
}


def safe_error(status, data):
    error = data.get("error")
    code = error.get("code") if isinstance(error, dict) else None
    if status == 401:
        return ControllerError("unauthorized", "Backend authentication failed.", status)
    if status == 403:
        return ControllerError("forbidden", "Capability disabled by the backend service.", status)
    if not isinstance(code, str) or code not in _CODES:
        code = f"http_{status}" if status else "run_failed"
    default = "Request rejected by the backend." if status else "The run failed."
    if status == 413:
        default = "Message is too large for the backend limit."
    return ControllerError(code, _MESSAGES.get(code, default), status)


def invalid():
    return ControllerError("invalid_response", "Invalid backend response.")


def _strings(value):
    return tuple(value) if isinstance(value, list) and all(isinstance(s, str) for s in value) else ()


def _provider(name, item, accounts, profiles):
    model = item.get("model", {})
    allowed = model.get("allowed", [])
    efforts = _strings(item.get("efforts"))
    names = {a["name"] for a in item.get("accounts", [])}
    choices = {p["name"] for p in item.get("profiles", [])}
    return ProviderInfo(
        name, item.get("installed") is True, item.get("available") is True,
        item.get("reason"), item.get("streaming", ""),
        efforts if efforts and efforts[0] == "" else (),
        model.get("fixed"), None if allowed is None else _strings(allowed),
        tuple(p["model"] for p in model.get("preferences", []) if isinstance(p.get("model"), str)),
        tuple(AccountInfo(a["name"], a["state"]) for a in accounts
              if a.get("provider") == name and a["name"] in names),
        tuple(ProfileInfo(p["name"], p["local"], p.get("history", {}).get("turns"))
              for p in profiles if p["name"] in choices),
    )


@dataclass(frozen=True)
class Discovery:
    session: str
    provider: str
    providers: tuple[ProviderInfo, ...]
    settings: HostSettings
    history: HistoryLimits
    prompt_bytes: int
    body_bytes: int

    def usable(self, name):
        return next((p for p in self.providers if p.name == name and p.installed and p.available), None)

    def validate(self, provider: str, tuning: Tuning):
        cli = self.usable(provider)
        if not cli:
            raise ControllerError("provider_unavailable", _MESSAGES["provider_unavailable"], 409)
        model = tuning.model
        if model is not None:
            if cli.model_fixed:
                raise ControllerError("model_fixed", _MESSAGES["model_fixed"])
            if (not isinstance(model, str) or not _MODEL.fullmatch(model) or ".." in model
                    or (cli.model_allowed is not None and model not in cli.model_allowed)):
                raise ControllerError("invalid_model", _MESSAGES["invalid_model"])
        if tuning.effort is not None and tuning.effort not in cli.efforts:
            raise ControllerError("invalid_effort", _MESSAGES["invalid_effort"])
        for value, maximum in ((tuning.history_turns, self.history.turns_max),
                               (tuning.history_budget_bytes, self.history.budget_bytes_max)):
            if value is not None and (type(value) is not int or not 0 <= value <= maximum):
                raise ControllerError("invalid_history", _MESSAGES["invalid_history"])
        age = tuning.history_age
        if age is not None and age != "0":
            if (not isinstance(age, str) or not re.fullmatch(r"[1-9][0-9]{0,8}[smhd]", age)
                    or int(age[:-1]) * dict(s=1, m=60, h=3600, d=86400)[age[-1]] > self.history.age_seconds_max):
                raise ControllerError("invalid_history", _MESSAGES["invalid_history"])

    def encode(self, provider: str, tuning: Tuning, prompt: str) -> bytes:
        self.validate(provider, tuning)
        if not isinstance(prompt, str) or not prompt.strip() or "\0" in prompt:
            raise ControllerError("invalid_prompt", _MESSAGES["invalid_prompt"])
        body = {k: v for k, v in asdict(tuning).items() if v is not None}
        body["prompt"] = prompt
        if provider != self.provider:
            body["provider"] = provider
        try:
            if len(prompt.encode()) > self.prompt_bytes:
                raise ControllerError("prompt_too_large", _MESSAGES["prompt_too_large"], 413)
            raw = json.dumps(body, separators=(",", ":"), ensure_ascii=False).encode()
        except UnicodeError:
            raise ControllerError("invalid_prompt", _MESSAGES["invalid_prompt"]) from None
        if len(raw) > self.body_bytes:
            raise ControllerError("body_too_large", _MESSAGES["body_too_large"], 413)
        return raw


class Adapter:
    def __init__(self, backend_url: str, backend_token: str):
        url = urlsplit(backend_url)
        if (url.scheme != "http" or url.hostname not in ("127.0.0.1", "localhost", "::1")
                or url.username is not None or url.query or url.fragment or url.path not in ("", "/")
                or not re.fullmatch(r"[!-~]+", backend_token)):
            raise ControllerError("configuration", "Expected a loopback backend and bearer.")
        self._host, self._port, self._token = url.hostname, url.port, backend_token

    @contextmanager
    def _open(self, method, path, body=None, *, status=200, stream=False):
        conn = http.client.HTTPConnection(self._host, self._port, timeout=15 if stream or body else 5)
        headers = {"Accept": "text/event-stream" if stream else "application/json"}
        headers["Authorization"] = "Bearer " + self._token
        path = "/api/v1" + path
        if body:
            headers["Content-Type"] = "application/json"
        try:
            conn.request(method, path, body, headers)
            with conn.getresponse() as response:
                if response.status != status:
                    try:
                        data = json.loads(response.read(65536))
                    except (ValueError, RecursionError):
                        data = {}
                    raise safe_error(response.status, data if isinstance(data, dict) else {})
                yield response
        except (OSError, http.client.HTTPException, UnicodeError, RecursionError, ValueError):
            raise ControllerError("transport", "Backend connection interrupted.") from None
        finally:
            conn.close()

    def _json(self, path, body=None, status=200):
        with self._open("GET" if body is None else "POST", path, body, status=status) as response:
            raw = response.read(_MAX + 1)
            if len(raw) > _MAX or response.length:
                raise invalid()
            data = json.loads(raw)
            if not isinstance(data, dict):
                raise invalid()
            return data

    def discover(self) -> Discovery:
        data = self._json("/capabilities")
        try:
            session = data["session"]
            if (data["mode"] != "standalone" or not _NAME.fullmatch(session) or ".." in session
                    or not isinstance(data["provider"], str) or not data["provider"]):
                raise invalid()
            mgmt = data.get("management", {})

            def read(name):
                path = "/" + name
                if any(op.get("id") == name + ".list" and op.get("state") == "enabled"
                       and op.get("method") == "GET" and op.get("path") == "/api/v1" + path
                       for op in mgmt.get("operations", [])):
                    return self._json(path)[name]
                return []

            accounts, profiles = read("accounts"), read("profiles")
            providers = tuple(_provider(k, v, accounts, profiles) for k, v in data["providers"].items())
            settings = data["settings"]
            host = HostSettings(
                *(settings.get(k) is True for k in ("skip_permissions", "mcp_injection", "capture", "idle_compaction")),
                _strings(settings.get("claude_tools")) or None, settings.get("local_endpoint") is True,
                settings.get("startup_profile", ""), _strings(mgmt.get("enabled")),
            )
            limits = data["limits"]
            hist = HistoryLimits(*(limits["history"][k][key] for k in ("turns", "budget_bytes", "age_seconds")
                                   for key in ("default", "max")))
            for name in ("turns", "budget_bytes", "age_seconds"):
                value, maximum = getattr(hist, name + "_default"), getattr(hist, name + "_max")
                if type(maximum) is not int or maximum < 0:
                    raise invalid()
                if name == "age_seconds" and value is None:
                    continue
                if type(value) is not int or not 0 <= value <= maximum:
                    raise invalid()
            if any(type(n) is not int or n <= 0 for n in (limits["prompt_bytes"], limits["body_bytes"])):
                raise invalid()
            return Discovery(session, data["provider"], providers, host, hist,
                             limits["prompt_bytes"], limits["body_bytes"])
        except (KeyError, TypeError, AttributeError, ValueError):
            raise invalid() from None

    def history(self, session, limit, before):
        if type(limit) is not int or not 1 <= limit <= 100:
            raise ControllerError("invalid_limit", "Invalid history page size.")
        query = {"limit": limit}
        if before is not None:
            query["before"] = before
        path = f"/sessions/{quote(session, safe='')}/history?" + urlencode(query)
        try:
            data = self._json(path)
        except ControllerError as exc:
            if exc.status == 404:
                return HistoryPage((), False, None)
            raise
        if data.get("conversation_id") != session or type(data.get("has_more")) is not bool:
            raise invalid()
        try:
            rows = tuple(Exchange(*(r[k] for k in ("run_id", "prompt", "response", "completed_at")))
                         for r in data["exchanges"])
            cursor = data["next_cursor"]
            if (len(rows) > limit or any(not isinstance(s, str) for r in rows for s in vars(r).values())
                    or data["has_more"] and not (isinstance(cursor, str) and cursor)):
                raise invalid()
            return HistoryPage(rows, data["has_more"], cursor)
        except (KeyError, TypeError):
            raise invalid() from None

    def submit(self, body):
        data = self._json("/runs", body, 202)
        ident = data.get("run_id")
        if data.get("status") != "running" or not isinstance(ident, str) or not _RUN.fullmatch(ident):
            raise invalid()
        return ident

    def cancel(self, ident):
        try:
            self._json(f"/runs/{ident}/cancel", b"", 202)
        except ControllerError as exc:
            if (exc.status, exc.code) != (409, "finished"):
                raise

    def lookup(self, ident, provider):
        data = self._json(f"/runs/{ident}")
        if data.get("run_id") != ident:
            raise invalid()
        if data.get("status") == "running":
            return None
        event = data.get("result")
        _validate_event(event, ident, provider)
        if data.get("status") != event.get("status") or event["type"] not in TERMINAL:
            raise invalid()
        return event

    def events(self, ident, provider, after):
        with self._open("GET", f"/runs/{ident}/events?after={after}", stream=True) as response:
            fields, payload, size = {}, [], 0
            while raw := response.readline(_MAX + 1):
                size += len(raw)
                if size > _MAX:
                    raise invalid()
                line = raw.decode().rstrip("\r\n")
                if line:
                    key, _, value = line.partition(":")
                    if key == "data":
                        payload.append(value.removeprefix(" "))
                    elif key == "id":
                        fields["id"] = value.strip()
                    continue
                if payload:
                    event = json.loads("\n".join(payload))
                    _validate_event(event, ident, provider)
                    if fields.get("id") != str(event["sequence"]):
                        raise invalid()
                    yield event
                fields, payload, size = {}, [], 0


TERMINAL = ("run.completed", "run.cancelled", "run.failed")


def _validate_event(event, ident, provider):
    if (not isinstance(event, dict) or event.get("run_id") != ident or event.get("provider") != provider
            or type(event.get("sequence")) is not int or event["sequence"] < 1
            or not isinstance(event.get("type"), str)):
        raise invalid()
    kind = event["type"]
    if kind in TERMINAL and event.get("status") != kind[4:]:
        raise invalid()
    if kind == "run.completed" and not isinstance(event.get("response"), str):
        raise invalid()
