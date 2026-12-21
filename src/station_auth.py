"""Password gate for the Station Control page.

The page controls the physical board, so when ``STATION_CONTROL_PASSWORD`` is
set every route requires it: a login form, then a signed session cookie.
When no password is set the page keeps its old behavior on the local network
and refuses anything that arrives through a tunnel or proxy.
"""

from __future__ import annotations

import hashlib
import hmac
import ipaddress
import json
import secrets
import threading
import time
from typing import Callable, Optional

PASSWORD_ENV = "STATION_CONTROL_PASSWORD"
COOKIE_NAME = "tminus_session"
SESSION_SECONDS = 30 * 24 * 3600
MIN_RECOMMENDED_LENGTH = 12

# Headers a tunnel or reverse proxy adds. A request from the local network
# never carries them.
PROXY_HEADERS = (
    "CF-Connecting-IP",
    "CF-Ray",
    "CF-Visitor",
    "X-Forwarded-For",
    "X-Forwarded-Host",
    "X-Forwarded-Proto",
    "X-Real-IP",
    "Forwarded",
)


def _parse_ip(text: str) -> Optional[ipaddress.IPv4Address | ipaddress.IPv6Address]:
    try:
        address = ipaddress.ip_address(text.split("%", 1)[0])
    except ValueError:
        return None
    mapped = getattr(address, "ipv4_mapped", None)
    return mapped or address


def is_loopback(ip: str) -> bool:
    address = _parse_ip(ip)
    return bool(address and address.is_loopback)


def is_local_network(ip: str) -> bool:
    """True for loopback, private (home network), and link-local addresses."""
    address = _parse_ip(ip)
    return bool(address and (address.is_loopback or address.is_private or address.is_link_local))


def password_matches(expected: str, given: str) -> bool:
    """Constant-time compare. Hashing first hides the length and allows any text."""
    left = hashlib.sha256(expected.encode("utf-8")).digest()
    right = hashlib.sha256(given.encode("utf-8")).digest()
    return hmac.compare_digest(left, right)


class SessionSigner:
    """Stateless signed session tokens.

    The key is random per process, so a restart signs everyone out. It is never
    derived from the password, so a stolen cookie cannot be used to guess it.
    """

    def __init__(
        self,
        key: Optional[bytes] = None,
        lifetime: int = SESSION_SECONDS,
        clock: Callable[[], float] = time.time,
    ):
        self._key = key or secrets.token_bytes(32)
        self.lifetime = lifetime
        self._clock = clock

    def _sign(self, expires: str) -> str:
        return hmac.new(self._key, expires.encode("ascii"), hashlib.sha256).hexdigest()

    def issue(self) -> str:
        expires = str(int(self._clock()) + self.lifetime)
        return f"{expires}.{self._sign(expires)}"

    def valid(self, token: str) -> bool:
        expires, dot, signature = (token or "").partition(".")
        if not dot or not expires.isascii() or not expires.isdigit():
            return False
        if not hmac.compare_digest(self._sign(expires), signature):
            return False
        return int(expires) > self._clock()


class LoginThrottle:
    """Lock a client out for a while after repeated wrong passwords."""

    def __init__(
        self,
        max_failures: int = 5,
        window: float = 300.0,
        lockout: float = 300.0,
        clock: Callable[[], float] = time.monotonic,
    ):
        self.max_failures = max_failures
        self.window = window
        self.lockout = lockout
        self._clock = clock
        self._lock = threading.Lock()
        # client -> [failure count, window start, locked until]
        self._clients: dict[str, list[float]] = {}

    def retry_after(self, client: str) -> int:
        """Seconds left on a lockout, or 0 when the client may try."""
        now = self._clock()
        with self._lock:
            entry = self._clients.get(client)
            if entry and entry[2] > now:
                return int(entry[2] - now) + 1
        return 0

    def failed(self, client: str) -> None:
        now = self._clock()
        with self._lock:
            self._prune(now)
            entry = self._clients.get(client)
            if entry is None or now - entry[1] > self.window:
                entry = [0, now, 0.0]
                self._clients[client] = entry
            entry[0] += 1
            if entry[0] >= self.max_failures:
                entry[0] = 0
                entry[1] = now
                entry[2] = now + self.lockout

    def succeeded(self, client: str) -> None:
        with self._lock:
            self._clients.pop(client, None)

    def _prune(self, now: float) -> None:
        if len(self._clients) < 512:
            return
        stale = [
            key
            for key, (_count, start, locked_until) in self._clients.items()
            if locked_until <= now and now - start > self.window
        ]
        for key in stale:
            del self._clients[key]


def client_address(peer: str, headers) -> str:
    """The real visitor. Cloudflare's header is trusted only from the local tunnel."""
    if is_loopback(peer):
        forwarded = (headers.get("CF-Connecting-IP") or "").strip()
        if forwarded:
            return forwarded
    return peer


def came_through_proxy(headers) -> bool:
    return any(headers.get(name) for name in PROXY_HEADERS)


def is_https_request(peer: str, headers) -> bool:
    """True when the visitor used HTTPS, as reported by the local tunnel."""
    if not is_loopback(peer):
        return False
    if (headers.get("X-Forwarded-Proto") or "").split(",")[0].strip().lower() == "https":
        return True
    try:
        visitor = json.loads(headers.get("CF-Visitor") or "{}")
    except (json.JSONDecodeError, ValueError):
        return False
    return isinstance(visitor, dict) and visitor.get("scheme") == "https"


def session_cookie(token: str, secure: bool, max_age: int = SESSION_SECONDS) -> str:
    parts = [
        f"{COOKIE_NAME}={token}",
        "Path=/",
        f"Max-Age={max_age}",
        "HttpOnly",
        "SameSite=Lax",
    ]
    if secure:
        parts.append("Secure")
    return "; ".join(parts)


def read_cookie(header: str, name: str = COOKIE_NAME) -> str:
    for piece in (header or "").split(";"):
        key, _, value = piece.strip().partition("=")
        if key == name:
            return value
    return ""


def startup_message(password: Optional[str]) -> list[str]:
    """Lines for the service log describing how Station Control is protected."""
    if not password:
        return [
            f"Station Control: {PASSWORD_ENV} is not set, so there is NO password. "
            "It answers on the local network only and refuses requests that come "
            "through a tunnel or proxy.",
        ]
    lines = ["Station Control: password protection is on."]
    if len(password) < MIN_RECOMMENDED_LENGTH:
        lines.append(
            f"Station Control: {PASSWORD_ENV} is shorter than {MIN_RECOMMENDED_LENGTH} "
            "characters. Use a longer one before exposing it through a tunnel."
        )
    return lines
