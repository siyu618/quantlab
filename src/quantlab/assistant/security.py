"""Local web workspace security for Phase 8.3 execution APIs.

* local session cookie/token issued at bootstrap (HMAC signed, HttpOnly cookie);
* CSRF token bound to the session, required on every state-changing request;
* Strict Host allow-list (loopback only) and Origin check (no wildcard CORS);
* request size limits, simple per-session rate limits;
* secret never stored in SQLite or logs; generated 32-byte key in runtime dir (0600).

Existing read-only Phase 8 GET endpoints are unaffected.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import threading
import time
from dataclasses import dataclass
from pathlib import Path

ALLOWED_HOSTNAMES = {"127.0.0.1", "localhost", "::1", "testserver"}
ALLOWED_SCHEMES = {"http", "https"}
SESSION_COOKIE = "ql_ws_session"
MAX_BODY_BYTES = 256 * 1024
SESSION_TTL_S = 12 * 3600

_TOKEN_PATTERNS = [
    re.compile(r"sk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"(?i)(api[_-]?key|token|secret|password)\s*[:=]\s*[^\s\"',}]+"),
    re.compile(r"(?i)bearer\s+[A-Za-z0-9._\-]{8,}"),
]
_ABS_PATH_RE = re.compile(r"/(?:Users|home|private|var|tmp|Volumes|opt)/[^\s\"'<>]+")


def scrub_secrets(text: str) -> str:
    """Remove credential-like substrings and absolute local paths from untrusted text."""
    out = _ABS_PATH_RE.sub("<path>", str(text))
    for pat in _TOKEN_PATTERNS:
        out = pat.sub("[redacted]", out)
    return out


def _b64(data: bytes) -> str:
    import base64

    return base64.urlsafe_b64encode(data).decode().rstrip("=")


def _unb64(text: str) -> bytes:
    import base64

    pad = "=" * (-len(text) % 4)
    return base64.urlsafe_b64decode(text + pad)


@dataclass
class LocalSession:
    session_id: str
    csrf_token: str
    issued_at: int
    expires_at: int


class SecurityManager:
    def __init__(self, runtime_dir: Path, *, allow_hosts: set[str] | None = None, max_body_bytes: int = MAX_BODY_BYTES):
        self.runtime_dir = Path(runtime_dir)
        self.runtime_dir.mkdir(parents=True, exist_ok=True)
        self._secret = self._load_or_create_secret()
        self.allow_hosts = {h.lower() for h in (allow_hosts or ALLOWED_HOSTNAMES)}
        self.max_body_bytes = max_body_bytes
        self._rate_lock = threading.Lock()
        self._rate: dict[str, list[float]] = {}

    def _load_or_create_secret(self) -> bytes:
        env = os.environ.get("QUANTLAB_WEB_SESSION_SECRET")
        if env:
            return env.encode("utf-8")
        path = self.runtime_dir / "session_secret.key"
        if path.exists():
            try:
                data = path.read_bytes()
                if len(data) >= 32:
                    return data
            except Exception:  # noqa: BLE001
                pass
        secret = secrets.token_bytes(32)
        path.write_bytes(secret)
        with __import__("contextlib").suppress(OSError):
            os.chmod(path, 0o600)
        return secret

    def _sign(self, payload: str) -> str:
        sig = hmac.new(self._secret, payload.encode("utf-8"), hashlib.sha256).digest()
        return _b64(sig)

    def issue_session(self) -> tuple[LocalSession, str]:
        now = int(time.time())
        sid = secrets.token_hex(12)
        csrf = secrets.token_urlsafe(24)
        sess = LocalSession(session_id=sid, csrf_token=csrf, issued_at=now, expires_at=now + SESSION_TTL_S)
        body = {"sid": sid, "csrf": csrf, "iat": now, "exp": sess.expires_at}
        payload = _b64(json.dumps(body, separators=(",", ":")).encode("utf-8"))
        token = f"{payload}.{self._sign(payload)}"
        return sess, token

    def verify_token(self, token: str | None) -> LocalSession | None:
        if not token or "." not in token:
            return None
        payload, sig = token.rsplit(".", 1)
        if not hmac.compare_digest(sig, self._sign(payload)):
            return None
        try:
            body = json.loads(_unb64(payload))
        except Exception:  # noqa: BLE001
            return None
        now = int(time.time())
        if int(body.get("exp", 0)) < now:
            return None
        return LocalSession(session_id=str(body["sid"]), csrf_token=str(body["csrf"]), issued_at=int(body["iat"]), expires_at=int(body["exp"]))

    def check_host(self, host_header: str | None) -> bool:
        if not host_header:
            return False
        host = host_header.strip().lower()
        hostname = host.split("]")[0].lstrip("[") if host.startswith("[") else host.split(":")[0]
        return hostname in self.allow_hosts

    def check_origin(self, origin: str | None, host_header: str | None) -> bool:
        if not origin:
            return True  # non-browser client; CSRF token still required
        if origin == "null":
            return False
        m = re.match(r"^(https?)://([^/]+)$", origin.strip().lower())
        if not m:
            return False
        scheme, host = m.group(1), m.group(2)
        if scheme not in ALLOWED_SCHEMES:
            return False
        if not self.check_host(host):
            return False
        if host_header and host != host_header.strip().lower():
            # allow localhost vs 127.0.0.1 mismatch on same port only when both loopback
            h1 = host.split(":")[0]
            h2 = host_header.strip().lower().split(":")[0]
            if {h1, h2} != {"localhost", "127.0.0.1"}:
                return False
        return True

    def rate_limit(self, key: str, *, limit: int = 60, window_s: float = 60.0) -> bool:
        now = time.time()
        with self._rate_lock:
            hist = [t for t in self._rate.get(key, []) if now - t < window_s]
            if len(hist) >= limit:
                self._rate[key] = hist
                return False
            hist.append(now)
            self._rate[key] = hist
            return True

    def clamp_text(self, text: str, max_len: int = 64_000) -> str:
        out = scrub_secrets(text)
        return out[:max_len]


__all__ = [
    "SecurityManager", "LocalSession", "SESSION_COOKIE", "MAX_BODY_BYTES",
    "ALLOWED_HOSTNAMES", "scrub_secrets", "strip_tool_markup", "sanitize_assistant_content",
]


_DSML_BLOCK_RE = re.compile(r"<[^>]*DSML[^>]*>.*?</[^>]*DSML[^>]*>", re.S | re.I)
# Standalone / unpaired DSML tags, including full-width bar variants (e.g. </｜｜DSML｜｜ calls>).
_DSML_TAG_RE = re.compile(r"</?[^>]*DSML[^>]*>", re.S | re.I)
_XML_INVOKE_RE = re.compile(r"<invoke\s+name=[\"'][^\"']+[\"'][^>]*>.*?</invoke>", re.S | re.I)
_UNPARSED_TOOL_NOTICE = "⚠ 无法解析的工具请求输出已隐藏 / unparsed tool-request output hidden"


def strip_tool_markup(text: str) -> tuple[str, bool]:
    """Remove raw DSML/XML pseudo-tool-call markup from assistant-visible text.

    Returns (clean_text, had_markup). If the message consisted only of markup, a
    compact human-readable notice is returned instead of protocol leakage.
    """
    raw = str(text or "")
    had = False
    out = _DSML_BLOCK_RE.sub("\n", raw)
    if out != raw:
        had = True
    out2 = _XML_INVOKE_RE.sub("\n", out)
    if out2 != out:
        had = True
        out = out2
    out3 = _DSML_TAG_RE.sub("\n", out)
    if out3 != out:
        had = True
        out = out3
    if not had:
        return raw, False
    cleaned = re.sub(r"[ \t]+\n", "\n", out)
    cleaned = re.sub(r"\n{3,}", "\n\n", cleaned).strip()
    if not cleaned:
        return _UNPARSED_TOOL_NOTICE, True
    return f"{cleaned}\n\n_{_UNPARSED_TOOL_NOTICE}_", True


def sanitize_assistant_content(text: str) -> str:
    clean, had = strip_tool_markup(text)
    return scrub_secrets(clean) if had else clean
