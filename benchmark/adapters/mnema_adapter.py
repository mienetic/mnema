from __future__ import annotations

from typing import Optional

from mnema.config import MnemaConfig
from mnema.sdk import MemoryClient


class MnemaAdapter:
    name = "mnema"

    def __init__(self) -> None:
        self._client: MemoryClient | None = None

    async def setup(self) -> None:
        cfg = MnemaConfig(backend="chroma", embedding_provider="local")
        # ponytail: local sentence-transformers default, inline with eval docs
        self._client = MemoryClient(config=cfg)

    async def seed_many(
        self, memories: list[tuple[str, str, list[str], int]]
    ) -> None:
        for text, scope, tags, importance in memories:
            await self._client.remember(
                text, scope=scope, tags=tags, importance=importance
            )

    async def search(
        self, query: str, tags: Optional[list[str]], k: int
    ) -> list[tuple[str, float]]:
        resp = await self._client.search(query, tags=tags, limit=k)
        return [(h.memory.text, h.score) for h in resp.results]

    async def teardown(self) -> None:
        if self._client:
            await self._client.close()
