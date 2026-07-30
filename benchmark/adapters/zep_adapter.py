from __future__ import annotations

import os
from typing import Optional

from zep_python import ZepEnvironment
from zep_python.core.client_wrapper import SyncClientWrapper
from zep_python.memory.client import MemoryClient
from zep_python.types.memory import Message


SESSION_ID = "eval"


class ZepAdapter:
    name = "zep"

    def __init__(self) -> None:
        self._client: MemoryClient | None = None
        self._ready = False
        self._reason: str | None = None

    async def setup(self) -> None:
        api_key = os.environ.get("ZEP_API_KEY")
        if not api_key:
            self._reason = (
                "skipped — set ZEP_API_KEY (Zep Cloud) or run Zep CE via Docker "
                "(docker run -d -p 8080:8080 zep/zep:latest) and set ZEP_BASE_URL"
            )
            return
        base_url = os.environ.get("ZEP_BASE_URL", str(ZepEnvironment.DEFAULT))
        import httpx
        wrapper = SyncClientWrapper(
            api_key=api_key,
            base_url=base_url,
            httpx_client=httpx.Client(),
        )
        self._client = MemoryClient(client_wrapper=wrapper)
        self._ready = True

    async def seed_many(
        self, memories: list[tuple[str, str, list[str], int]]
    ) -> None:
        for text, scope, tags, importance in memories:
            msg = Message(role="user", content=text)
            self._client.add(
                SESSION_ID,
                messages=[msg],
            )

    async def search(
        self, query: str, tags: Optional[list[str]], k: int
    ) -> list[tuple[str, float]]:
        results = self._client.search_sessions(
            limit=k,
            text=query,
            session_ids=[SESSION_ID],
        )
        out: list[tuple[str, float]] = []
        for session in results.sessions or []:
            for fact in session.facts or []:
                out.append((fact.fact or "", fact.score or 0.0))
        return out

    async def teardown(self) -> None:
        self._client = None
