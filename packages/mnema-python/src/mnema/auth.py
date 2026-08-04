"""API-key authentication and per-key scope hardening for the HTTP surfaces.

One :class:`ApiKeyAuthMiddleware` guards both the MCP streamable-HTTP transport
(``mnema --transport http``) and the REST API (``mnema serve``). It validates
``Authorization: Bearer <key>`` and, when the key maps to a scope prefix, records
it in a request-scoped :class:`AuthContext`. :class:`~mnema.service.MemoryService`
reads that context (via :func:`current_auth`) and rejects or clamps any scope
outside the key's allowed prefix — so enforcement lives in exactly one place
regardless of how many tools or routes exist.

When no keys are configured the middleware is a no-op and behavior is unchanged.
"""

from __future__ import annotations

import hmac
from contextlib import contextmanager
from contextvars import ContextVar
from dataclasses import dataclass
from typing import Any, Final


@dataclass(frozen=True)
class AuthContext:
    """The identity a request authenticated as.

    Attributes:
        key: The API key that signed the request.
        allowed_prefix: Scope prefix this key may touch, e.g. ``user:alice:*``.
            ``None`` or ``"*"`` means unrestricted.
    """

    key: str
    allowed_prefix: str | None = None

    @property
    def base_scope(self) -> str | None:
        """The concrete scope a tenant is rooted at (``None`` = unrestricted)."""
        if not self.allowed_prefix:
            return None
        base = self.allowed_prefix.strip().rstrip("*").rstrip(":")
        return base or None

    def allows(self, scope: str) -> bool:
        """True if ``scope`` lies within this key's allowed prefix."""
        base = self.base_scope
        if base is None:
            return True
        return scope == base or scope.startswith(base + ":")


_current: Final[ContextVar[AuthContext | None]] = ContextVar("mnema_auth_context", default=None)


def current_auth() -> AuthContext | None:
    """The :class:`AuthContext` for the current request, or None when unauthenticated."""
    return _current.get()


@contextmanager
def request_auth(auth: AuthContext | None) -> Any:
    """Set the auth context for the duration of a request (middleware + tests)."""
    token = _current.set(auth)
    try:
        yield
    finally:
        _current.reset(token)


def set_auth(auth: AuthContext | None) -> None:
    """Bind the request's auth context for the rest of the current task (REST dependency)."""
    _current.set(auth)


def parse_api_keys(raw: str) -> dict[str, str]:
    """Parse ``MNEMA_API_KEYS`` ("key1=prefix,key2=prefix", "," separated).

    A bare ``key`` (no ``=``) is treated as unrestricted (``*``).
    """
    keys: dict[str, str] = {}
    for part in raw.split(","):
        part = part.strip()
        if not part:
            continue
        if "=" in part:
            key, _, prefix = part.partition("=")
            keys[key.strip()] = (prefix or "*").strip()
        else:
            keys[part] = "*"
    return keys


class Authenticator:
    """Validates Bearer tokens against the configured API keys."""

    def __init__(self, api_keys: dict[str, str]) -> None:
        self._keys = api_keys or {}

    @property
    def enabled(self) -> bool:
        return bool(self._keys)

    def authenticate(self, authorization: str | None) -> AuthContext | None:
        """Return an :class:`AuthContext` for a valid ``Authorization`` header, else None."""
        if not self.enabled:
            return None
        if not authorization:
            return None
        scheme, _, token = authorization.partition(" ")
        if scheme.lower() != "bearer" or not token.strip():
            return None
        for key, prefix in self._keys.items():
            if hmac.compare_digest(token.strip(), key):
                return AuthContext(key=key, allowed_prefix=prefix)
        return None


class ApiKeyAuthMiddleware:
    """ASGI middleware: 401 on bad/missing keys, otherwise set the auth context.

    Works with any ASGI app (FastMCP's Starlette app or the FastAPI REST app).
    """

    def __init__(self, app: Any, authenticator: Authenticator) -> None:
        self.app = app
        self.authenticator = authenticator

    async def __call__(self, scope: dict[str, Any], receive: Any, send: Any) -> None:
        if scope["type"] != "http" or not self.authenticator.enabled:
            await self.app(scope, receive, send)
            return
        auth = self.authenticator.authenticate(_authorization(scope))
        if auth is None:
            await send(
                {
                    "type": "http.response.start",
                    "status": 401,
                    "headers": [(b"content-type", b"application/json")],
                }
            )
            await send({"type": "http.response.body", "body": b'{"detail":"invalid or missing API key"}'})
            return
        with request_auth(auth):
            await self.app(scope, receive, send)


def _authorization(scope: dict[str, Any]) -> str | None:
    headers: list[tuple[bytes, bytes]] = scope.get("headers", [])
    for name, value in headers:
        if name == b"authorization":
            return value.decode("latin-1")
    return None


__all__ = [
    "ApiKeyAuthMiddleware",
    "AuthContext",
    "Authenticator",
    "current_auth",
    "parse_api_keys",
    "request_auth",
    "set_auth",
]
