"""Tests for the observability layer (Prometheus metrics + structured logging).

Metrics are module-level singletons shared across tests, so assertions use
before/after deltas rather than absolute values (except the gauge, which is
explicitly reset). These tests need the ``[observability]`` extra; they skip
cleanly when it's missing, matching the backend-matrix convention. The
FastAPI client is skipped when FastAPI isn't installed, matching
``test_api.py``.
"""

from __future__ import annotations

import logging
import sys

import pytest

pytest.importorskip("prometheus_client", reason="prometheus-client not installed ([observability])")
pytest.importorskip("pythonjsonlogger", reason="python-json-logger not installed ([observability])")


@pytest.fixture
def client(service):
    """A FastAPI TestClient wired to the in-memory fake service."""
    pytest.importorskip("fastapi", reason="fastapi not installed ([api] extra)")
    from fastapi.testclient import TestClient

    from mnema.api.app import create_app

    app = create_app(service=service)
    with TestClient(app) as test_client:
        yield test_client


def _counter_value(metric, **labels) -> float:
    return list(metric.labels(**labels).collect())[0].samples[0].value


def _gauge_value(metric) -> float:
    return list(metric.collect())[0].samples[0].value


# ---------------------------------------------------------------------------
# /metrics endpoint
# ---------------------------------------------------------------------------
def test_metrics_endpoint_exposes_all_metrics(client):
    resp = client.get("/metrics")
    assert resp.status_code == 200
    assert resp.headers["content-type"].startswith("text/plain")
    body = resp.text
    for name in (
        "mnema_memories_total",
        "mnema_embed_latency_seconds",
        "mnema_backend_latency_seconds",
        "mnema_memory_count",
    ):
        assert name in body


def test_metrics_endpoint_without_prometheus_client(client, monkeypatch):
    monkeypatch.setitem(sys.modules, "prometheus_client", None)
    # The route imports prometheus_client lazily per request — drop cached
    # submodules too so the import genuinely fails.
    for name in list(sys.modules):
        if name.startswith("prometheus_client."):
            monkeypatch.delitem(sys.modules, name, raising=False)
    resp = client.get("/metrics")
    assert resp.status_code == 501


def test_metrics_endpoint_on_mcp_http_transport(service):
    """`mnema --transport http` serves /metrics via FastMCP's custom_route."""
    pytest.importorskip("fastapi", reason="fastapi not installed ([api] extra)")
    from fastapi.testclient import TestClient

    from mnema.server import create_server

    mcp, _svc = create_server(service=service)
    with TestClient(mcp.streamable_http_app()) as test_client:
        resp = test_client.get("/metrics")
    assert resp.status_code == 200
    assert "mnema_memories_total" in resp.text


# ---------------------------------------------------------------------------
# Instrumentation on the service layer
# ---------------------------------------------------------------------------
async def test_remember_increments_added_counter(service):
    from mnema.diagnostics import memories_total

    before = _counter_value(memories_total, operation="added")
    await service.remember("hello world")
    assert _counter_value(memories_total, operation="added") == before + 1


async def test_search_increments_searched_counter(service):
    from mnema.diagnostics import memories_total

    await service.remember("Alice likes Earl Grey tea")
    before = _counter_value(memories_total, operation="searched")
    await service.search("tea")
    await service.recall("tea")
    assert _counter_value(memories_total, operation="searched") == before + 2


async def test_forget_increments_forgotten_counter_and_updates_gauge(service):
    from mnema.diagnostics import memories_total, memory_count

    memory_count.set(0)
    record = await service.remember("ephemeral fact")
    assert _gauge_value(memory_count) == 1

    forgotten_before = _counter_value(memories_total, operation="forgotten")
    assert await service.forget(record.id) is True
    assert _counter_value(memories_total, operation="forgotten") == forgotten_before + 1
    assert _gauge_value(memory_count) == 0


async def test_stats_sets_memory_count_gauge(service):
    from mnema.diagnostics import memory_count

    memory_count.set(0)
    await service.remember("one")
    await service.remember("two")
    await service.stats()
    assert _gauge_value(memory_count) == 2


# ---------------------------------------------------------------------------
# Structured JSON logging
# ---------------------------------------------------------------------------
def test_json_logging_uses_json_formatter():
    from mnema.diagnostics import configure_logging, logger

    configure_logging("INFO", log_format="json")
    formatter = logger.handlers[0].formatter
    # Version-agnostic: pythonjsonlogger.json.JsonFormatter (3.2+) or
    # pythonjsonlogger.jsonlogger.JsonFormatter (older).
    assert type(formatter).__module__.startswith("pythonjsonlogger")


def test_json_logging_falls_back_to_text_without_dependency(monkeypatch):
    from mnema.diagnostics import configure_logging, logger

    monkeypatch.setitem(sys.modules, "pythonjsonlogger", None)
    configure_logging("WARNING", log_format="json")
    assert isinstance(logger.handlers[0].formatter, logging.Formatter)


def test_text_logging_is_default():
    from mnema.diagnostics import configure_logging, logger

    configure_logging("WARNING")
    assert isinstance(logger.handlers[0].formatter, logging.Formatter)
