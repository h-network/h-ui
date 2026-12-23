"""Embedded process configuration and the one-operator browser session."""
from __future__ import annotations

import base64
from collections import deque
from dataclasses import dataclass
import hmac
from pathlib import Path
import re
import secrets
import threading
import time


class Problem(Exception):
    """Fixed local API errors. Request bodies and upstream exceptions never escape."""

    def __init__(self, status=400, code="invalid_request", message="Invalid request.", **details):
        self.status = status
        self.body = {"error": dict(code=code, message=message, **details)}


def require(condition):
    if not condition:
        raise Problem()


def address(value):
    match = re.fullmatch(r"(127\.0\.0\.1|\[::1\]):([1-9][0-9]{0,4})", value)
    if not match or int(match[2]) > 65535:
        raise ValueError
    return match[1].strip("[]"), int(match[2])


@dataclass(frozen=True, repr=False)
class Config:
    bind: tuple[str, int]
    backend: str
    token: str
    launch: str
    directory: Path
    office_lead: str | None = None

    @classmethod
    def load(cls, env):
        return cls.for_listener(env, address(env["H_UI_WEB_BIND"]))

    @classmethod
    def for_listener(cls, env, bind):
        """Validate backend, credentials and state after listener policy."""

        url = env["BACKEND_URL"].removesuffix("/")
        if not url.startswith("http://") or address(url[7:]) == bind:
            raise ValueError
        token, launch = env["BACKEND_TOKEN"], env["H_UI_WEB_LAUNCH_TOKEN"]
        if (not re.fullmatch("[!-~]+", token) or launch == token
                or not re.fullmatch("[A-Za-z0-9_-]{43}", launch)
                or base64.urlsafe_b64encode(base64.urlsafe_b64decode(launch + "=")).decode()[:-1] != launch):
            raise ValueError
        root = Path(env.get("XDG_STATE_HOME") or Path(env["HOME"]) / ".local/state")
        if not root.is_absolute():
            raise ValueError
        return cls(bind, url, token, launch, root / "h-ui/web", env.get("H_UI_WEB_OFFICE_LEAD"))


class Session:
    DEFAULT_LAUNCH_WINDOW_S = 120

    def __init__(self, launch, clock=time.monotonic, *, launch_window_s=DEFAULT_LAUNCH_WINDOW_S):
        self.clock = clock
        self.lock = threading.RLock()
        self.launch = launch
        self.launch_window_s = launch_window_s
        self.deadline = 0
        self.sid = self.csrf = None
        self.hits = {k: deque() for k in ("login", "read", "write")}

    def ready(self):
        self.deadline = self.clock() + self.launch_window_s

    def _limit(self, bucket, count):
        now = self.clock()
        window = self.hits[bucket]
        while window and now - window[0] >= 60:
            window.popleft()
        if len(window) >= count:
            raise Problem(429, "rate_limit", "Too many requests. Wait before trying again.")
        window.append(now)

    def login(self, value):
        with self.lock:
            self._limit("login", 5)
            if (self.launch is None or self.clock() >= self.deadline or not isinstance(value, str)
                    or not value.isascii() or not hmac.compare_digest(self.launch, value)):
                raise Problem(401, "invalid_launch", "Launch link expired or invalid.")
            self.launch = None
            self.sid, self.csrf = secrets.token_urlsafe(32), secrets.token_urlsafe(32)
            self.created = self.last = self.clock()
            return self.sid, self.csrf

    def revoke(self):
        with self.lock:
            self.launch = self.sid = self.csrf = None

    def valid(self, sid):
        with self.lock:
            if self.sid is None or not sid or not sid.isascii() or not hmac.compare_digest(sid, self.sid):
                return False
            now = self.clock()
            if now - self.created >= 8 * 3600 or now - self.last >= 1800:
                self.revoke()
                return False
            return True

    def authorize(self, sid, csrf, *, write, urgent=False, stream=False):
        with self.lock:
            if not self.valid(sid):
                raise Problem(401, "session_expired", "Browser session expired.")
            if write and (not csrf or not csrf.isascii() or not hmac.compare_digest(csrf, self.csrf)):
                raise Problem(403, "csrf", "Request denied.")
            if not urgent:
                self._limit("write" if write else "read", 30 if write else 120)
            if not stream:
                self.last = self.clock()
            return self.csrf
