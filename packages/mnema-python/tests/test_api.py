"""Tests for the REST API layer (``mnema.api``).

Route tests run against a real :class:`~mnema.service.MemoryService` built from
the in-memory fakes (``InMemoryBackend`` + ``HashingEmbedding``) via the shared
``service`` fixture — no live server, no embedding-model download. They use
FastAPI's ``TestClient``, which drives the ASGI app in-process. If FastAPI
isn't installed the ``client`` fixture skips those tests (the ``[api]`` extra is
optional), while ``test_core_imports_without_fastapi`` always runs to prove the
core package doesn't need FastAPI.
"""

from __future__ import annotations

import sys
import uuid

import pytest


@pytest.fixture
def client(service):
    """A FastAPI TestClient wired to the in-memory fake service.

    Skips (rather than errors) when FastAPI isn't installed so a minimal
    install still runs the rest of the suite.
    """
    pytest.importorskip("fastapi", reason="fastapi not installed ([api] extra)")
    from fastapi.testclient import TestClient

    from mnema.api.app import create_app

    app = create_app(service=service)
    with TestClient(app) as test_client:
        yield test_client


# ---------------------------------------------------------------------------
# GET /memories  (list)
# ---------------------------------------------------------------------------
def test_list_memories_empty(client):
    resp = client.get("/memories")
    assert resp.status_code == 200
    assert resp.json() == []


def test_list_memories_returns_created(client):
    client.post("/memories", json={"text": "first fact"})
    client.post("/memories", json={"text": "second fact"})
    resp = client.get("/memories")
    assert resp.status_code == 200
    texts = {m["text"] for m in resp.json()}
    assert texts == {"first fact", "second fact"}


def test_list_memories_scope_filter(client):
    client.post("/memories", json={"text": "alice fact", "scope": "user:alice"})
    client.post("/memories", json={"text": "bob fact", "scope": "user:bob"})
    resp = client.get("/memories", params={"scope": "user:alice"})
    assert resp.status_code == 200
    body = resp.json()
    assert len(body) == 1
    assert body[0]["scope"] == "user:alice"


# ---------------------------------------------------------------------------
# POST /memories  (create)
# ---------------------------------------------------------------------------
def test_create_memory(client):
    resp = client.post(
        "/memories",
        json={"text": "Alice likes tea", "scope": "user:alice", "tags": ["pref"]},
    )
    assert resp.status_code == 201
    body = resp.json()
    assert body["text"] == "Alice likes tea"
    assert body["scope"] == "user:alice"
    assert body["tags"] == ["pref"]
    assert "id" in body


def test_create_validation_rejected(client):
    # `text` is required — omitting it is a 422 (pydantic body validation).
    resp = client.post("/memories", json={"scope": "user:alice"})
    assert resp.status_code == 422


# ---------------------------------------------------------------------------
# GET /memories/{id}
# ---------------------------------------------------------------------------
def test_get_memory(client):
    created = client.post("/memories", json={"text": "recall me"}).json()
    resp = client.get(f"/memories/{created['id']}")
    assert resp.status_code == 200
    assert resp.json()["text"] == "recall me"


def test_get_missing_memory_404(client):
    resp = client.get(f"/memories/{uuid.uuid4().hex}")
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# PATCH /memories/{id}
# ---------------------------------------------------------------------------
def test_update_memory(client):
    created = client.post("/memories", json={"text": "old text"}).json()
    resp = client.patch(f"/memories/{created['id']}", json={"text": "new text"})
    assert resp.status_code == 200
    assert resp.json()["text"] == "new text"


def test_update_missing_memory_404(client):
    resp = client.patch(f"/memories/{uuid.uuid4().hex}", json={"text": "x"})
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# DELETE /memories/{id}
# ---------------------------------------------------------------------------
def test_delete_memory(client):
    created = client.post("/memories", json={"text": "delete me"}).json()
    resp = client.delete(f"/memories/{created['id']}")
    assert resp.status_code == 204
    # Now gone.
    assert client.get(f"/memories/{created['id']}").status_code == 404


def test_delete_missing_memory_404(client):
    resp = client.delete(f"/memories/{uuid.uuid4().hex}")
    assert resp.status_code == 404


# ---------------------------------------------------------------------------
# POST /search
# ---------------------------------------------------------------------------
def test_search_happy_path(client):
    client.post("/memories", json={"text": "Alice drinks Earl Grey tea", "tags": ["pref"]})
    resp = client.post("/search", json={"query": "tea", "tags": ["pref"]})
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] >= 1
    # Hybrid search factors tag overlap in — the matching tag yields a nonzero
    # keyword component. (Pure recall, which ignores tags, would be 0 here.)
    assert body["results"][0]["keyword_score"] > 0


# ---------------------------------------------------------------------------
# POST /recall
# ---------------------------------------------------------------------------
def test_recall_happy_path(client):
    client.post("/memories", json={"text": "Bob codes in Rust", "scope": "user:bob"})
    resp = client.post("/recall", json={"query": "Rust", "scope": "user:bob"})
    assert resp.status_code == 200
    body = resp.json()
    assert body["count"] >= 1
    assert "Bob" in body["results"][0]["memory"]["text"]


# ---------------------------------------------------------------------------
# GET /scopes
# ---------------------------------------------------------------------------
def test_scopes(client):
    client.post("/memories", json={"text": "a", "scope": "user:x"})
    client.post("/memories", json={"text": "b", "scope": "user:y"})
    resp = client.get("/scopes")
    assert resp.status_code == 200
    body = resp.json()
    assert body["user:x"] == 1
    assert body["user:y"] == 1


# ---------------------------------------------------------------------------
# GET /stats
# ---------------------------------------------------------------------------
def test_stats(client):
    client.post("/memories", json={"text": "one"})
    resp = client.get("/stats")
    assert resp.status_code == 200
    body = resp.json()
    assert body["total_memories"] == 1
    assert "embedding_provider" in body
    assert "backend" in body


# ---------------------------------------------------------------------------
# API-key auth + per-key scope hardening
# ---------------------------------------------------------------------------
@pytest.fixture
def auth_client(service, basic_config):
    """A TestClient with API keys configured: key1 -> user:alice:*, key2 -> *."""
    pytest.importorskip("fastapi", reason="fastapi not installed ([api] extra)")
    from fastapi.testclient import TestClient

    from mnema.api.app import create_app

    cfg = basic_config.model_copy(
        update={"api_keys": {"key1": "user:alice:*", "key2": "*"}}
    )
    app = create_app(cfg, service=service)
    with TestClient(app) as test_client:
        yield test_client


def test_requires_api_key(auth_client):
    assert auth_client.get("/memories").status_code == 401
    assert (
        auth_client.get("/memories", headers={"Authorization": "Bearer nope"}).status_code
        == 401
    )


def test_scoped_key_can_write_inside_prefix(auth_client):
    resp = auth_client.post(
        "/memories",
        json={"text": "alice fact", "scope": "user:alice:notes"},
        headers={"Authorization": "Bearer key1"},
    )
    assert resp.status_code == 201


def test_scoped_key_denied_outside_prefix(auth_client):
    resp = auth_client.post(
        "/memories",
        json={"text": "bob fact", "scope": "user:bob"},
        headers={"Authorization": "Bearer key1"},
    )
    assert resp.status_code == 403


def test_unscoped_read_is_clamped_to_prefix(auth_client):
    full_access = {"Authorization": "Bearer key2"}
    auth_client.post(
        "/memories", json={"text": "alice fact", "scope": "user:alice:x"}, headers=full_access
    )
    auth_client.post(
        "/memories", json={"text": "bob fact", "scope": "user:bob"}, headers=full_access
    )
    headers = {"Authorization": "Bearer key1"}
    body = auth_client.get("/memories", headers=headers).json()
    assert [m["text"] for m in body] == ["alice fact"]
    assert auth_client.get("/scopes", headers=headers).json() == {"user:alice:x": 1}
    stats = auth_client.get("/stats", headers=headers).json()
    assert stats["total_memories"] == 1


def test_scoped_key_cannot_read_other_tenant_by_id(auth_client):
    created = auth_client.post(
        "/memories",
        json={"text": "bob secret", "scope": "user:bob"},
        headers={"Authorization": "Bearer key2"},
    ).json()
    resp = auth_client.get(
        f"/memories/{created['id']}", headers={"Authorization": "Bearer key1"}
    )
    assert resp.status_code == 404
    assert (
        auth_client.delete(
            f"/memories/{created['id']}", headers={"Authorization": "Bearer key1"}
        ).status_code
        == 404
    )


def test_full_access_key_unrestricted(auth_client):
    headers = {"Authorization": "Bearer key2"}
    assert (
        auth_client.post(
            "/memories", json={"text": "bob", "scope": "user:bob"}, headers=headers
        ).status_code
        == 201
    )
    assert auth_client.get("/memories", headers=headers).json() != []


# ---------------------------------------------------------------------------
# Optional-dependency isolation
# ---------------------------------------------------------------------------
def test_core_imports_without_fastapi(monkeypatch):
    """`import mnema` must work with FastAPI absent.

    Simulate the minimal install by making ``import fastapi`` fail, drop any
    cached ``mnema`` modules, and re-import the core package. It must succeed —
    proving the REST layer is never pulled in by the core import chain.
    """
    monkeypatch.setitem(sys.modules, "fastapi", None)  # None → ImportError on import
    for name in list(sys.modules):
        if name == "mnema" or name.startswith("mnema."):
            monkeypatch.delitem(sys.modules, name, raising=False)

    import mnema  # noqa: F401 — the import itself is the assertion

    assert mnema.MemoryService is not None
    # Sanity: fastapi genuinely unimportable in this simulated environment.
    with pytest.raises(ImportError):
        import fastapi  # noqa: F401
