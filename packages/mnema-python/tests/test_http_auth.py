"""End-to-end tests for the MCP streamable-HTTP auth middleware.

These drive a real FastMCP server (wrapped in :class:`ApiKeyAuthMiddleware`, the
same as ``mnema --transport http``) over an in-process ``httpx`` ASGI transport
using the official MCP client — no live server, no embedding-model download.
"""

from __future__ import annotations

import pytest

pytest.importorskip("mcp")

import httpx
from mcp import ClientSession
from mcp.client.streamable_http import streamable_http_client

from mnema.auth import ApiKeyAuthMiddleware, Authenticator
from mnema.server import create_server

URL = "http://localhost:8000/mcp"


def _server(service, basic_config, api_keys):
    """Build the wrapped FastMCP HTTP app."""
    cfg = basic_config.model_copy(update={"api_keys": api_keys})
    mcp, _ = create_server(config=cfg, service=service)
    app = mcp.streamable_http_app()
    app.add_middleware(ApiKeyAuthMiddleware, authenticator=Authenticator(cfg.api_keys))
    return mcp, app


async def _call(app, tool, arguments, headers=None):
    async with (
        httpx.AsyncClient(
            transport=httpx.ASGITransport(app=app), headers=headers or {}
        ) as client,
        streamable_http_client(URL, http_client=client) as (read, write, _cb),
        ClientSession(read, write) as session,
    ):
        await session.initialize()
        return await session.call_tool(tool, arguments)


async def test_http_requires_api_key(service, basic_config):
    mcp, app = _server(service, basic_config, {"key1": "user:alice:*"})
    async with (
        mcp.session_manager.run(),
        httpx.AsyncClient(transport=httpx.ASGITransport(app=app)) as client,
    ):
        resp = await client.get(URL)
    assert resp.status_code == 401


async def test_http_unauthenticated_matches_current_behavior(service, basic_config):
    mcp, app = _server(service, basic_config, {})
    async with mcp.session_manager.run():
        result = await _call(app, "mnema_remember", {"text": "open fact", "scope": "user:any"})
    assert not result.isError


async def test_http_scoped_tool_honours_prefix(service, basic_config):
    mcp, app = _server(service, basic_config, {"key1": "user:alice:*"})
    headers = {"Authorization": "Bearer key1"}
    async with mcp.session_manager.run():
        inside = await _call(
            app, "mnema_remember", {"text": "alice fact", "scope": "user:alice:notes"}, headers
        )
        assert not inside.isError
        outside = await _call(
            app, "mnema_remember", {"text": "bob fact", "scope": "user:bob"}, headers
        )
        assert outside.isError