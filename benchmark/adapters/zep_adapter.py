from __future__ import annotations

import os
from typing import Optional

from zep_python import ZepClient, Memory as ZepMemory, Message, MemorySearchPayload


SESSION_ID = "eval"


class ZepAdapter:
    name = "zep"

    def __init__(self) -> None:
        self._client: ZepClient | None = None
        self._ready = False
        self._reason: str | None = None

    async def setup(self) -> None:
        base_url = os.environ.get("ZEP_BASE_URL", "http://localhost:8080")
        api_key = os.environ.get("ZEP_API_KEY")
        try:
            self._client = ZepClient(base_url=base_url, api_key=api_key)
            await self._client.aadd_session(SESSION_ID)
            self._ready = True
        except Exception as exc:
            self._reason = f"skipped — cannot connect to Zep at {base_url}: {exc}"

    async def seed_many(
        self, memories: list[tuple[str, str, list[str], int]]
    ) -> None:
        for text, scope, tags, importance in memories:
            msg = Message(role="user", content=text)
            memory = ZepMemory(messages=[msg], metadata={"scope": scope, "tags": tags, "importance": importance})
            await self._client.aadd_memory(SESSION_ID, memory)

    async def search(
        self, query: str, tags: Optional[list[str]], k: int
    ) -> list[tuple[str, float]]:
        payload = MemorySearchPayload(text=query)
        results = await self._client.asearch_memory(SESSION_ID, payload, limit=k)
        out: list[tuple[str, float]] = []
        for r in results:
            content = ""
            if r.message:
                content = r.message.content or ""
            out.append((content, r.score or 0.0))
        return out

    async def teardown(self) -> None:
        if self._client:
            await self._client.aclose()
