"""Tests for API-key auth: parsing, scope matching, and the middleware."""

from __future__ import annotations

from mnema.auth import (
    ApiKeyAuthMiddleware,
    AuthContext,
    Authenticator,
    current_auth,
    parse_api_keys,
)


# ---------------------------------------------------------------------------
# MNEMA_API_KEYS parsing
# ---------------------------------------------------------------------------
def test_parse_api_keys_pairs():
    assert parse_api_keys("key1=user:alice:*, key2=user:bob:*") == {
        "key1": "user:alice:*",
        "key2": "user:bob:*",
    }


def test_parse_api_keys_bare_key_is_full_access():
    assert parse_api_keys("key1=user:alice:*,key2") == {"key1": "user:alice:*", "key2": "*"}


def test_parse_api_keys_empty():
    assert parse_api_keys("") == {}
    assert parse_api_keys(" , ") == {}


# ---------------------------------------------------------------------------
# Scope-prefix matching
# ---------------------------------------------------------------------------
def test_allows_prefix_subtree():
    auth = AuthContext(key="k", allowed_prefix="user:alice:*")
    assert auth.allows("user:alice")
    assert auth.allows("user:alice:notes")
    assert auth.allows("user:alice:notes:1")
    assert not auth.allows("user:bob")
    assert not auth.allows("global")


def test_allows_full_access():
    assert AuthContext(key="k", allowed_prefix="*").allows("anything")
    assert AuthContext(key="k", allowed_prefix=None).allows("anything")
    assert AuthContext(key="k").allows("anything")


def test_base_scope():
    assert AuthContext(key="k", allowed_prefix="user:alice:*").base_scope == "user:alice"
    assert AuthContext(key="k", allowed_prefix="*").base_scope is None
    assert AuthContext(key="k").base_scope is None


# ---------------------------------------------------------------------------
# Bearer-token validation
# ---------------------------------------------------------------------------
def test_authenticate():
    auth = Authenticator({"key1": "user:alice:*"})
    assert auth.authenticate("Bearer key1").allowed_prefix == "user:alice:*"
    assert auth.authenticate("bearer key1") is not None
    assert auth.authenticate("Bearer nope") is None
    assert auth.authenticate("Token key1") is None
    assert auth.authenticate(None) is None


def test_authenticate_disabled_is_noop():
    auth = Authenticator({})
    assert auth.enabled is False
    assert auth.authenticate("Bearer anything") is None


# ---------------------------------------------------------------------------
# ASGI middleware
# ---------------------------------------------------------------------------
class _StubApp:
    def __init__(self) -> None:
        self.called = False

    async def __call__(self, scope, receive, send):
        self.called = True
        body = str(current_auth()).encode()
        await send({"type": "http.response.start", "status": 200, "headers": []})
        await send({"type": "http.response.body", "body": body})


async def _call(app, *, auth_header: str | None = None):
    headers = [(b"authorization", auth_header.encode())] if auth_header else []
    status: list[int] = []
    body: list[bytes] = []

    async def send(message: dict) -> None:
        if message["type"] == "http.response.start":
            status.append(message["status"])
        else:
            body.append(message["body"])

    await app({"type": "http", "headers": headers}, lambda: None, send)
    return status[0], b"".join(body).decode()


async def test_middleware_401_without_key():
    inner = _StubApp()
    app = ApiKeyAuthMiddleware(inner, Authenticator({"key1": "user:alice:*"}))
    status, _ = await _call(app)
    assert status == 401
    assert not inner.called


async def test_middleware_401_with_bad_key():
    inner = _StubApp()
    app = ApiKeyAuthMiddleware(inner, Authenticator({"key1": "user:alice:*"}))
    status, _ = await _call(app, auth_header="Bearer nope")
    assert status == 401
    assert not inner.called


async def test_middleware_sets_context_with_valid_key():
    inner = _StubApp()
    app = ApiKeyAuthMiddleware(inner, Authenticator({"key1": "user:alice:*"}))
    status, body = await _call(app, auth_header="Bearer key1")
    assert status == 200
    assert "user:alice:*" in body
    assert current_auth() is None  # context reset after the request


async def test_middleware_noop_when_disabled():
    inner = _StubApp()
    app = ApiKeyAuthMiddleware(inner, Authenticator({}))
    status, body = await _call(app)
    assert status == 200
    assert "None" in body
