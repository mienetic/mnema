from __future__ import annotations

from typing import Optional

from sentence_transformers import SentenceTransformer

from langgraph.store.memory import InMemoryStore
from langgraph.store.base import IndexConfig


_model = SentenceTransformer("all-MiniLM-L6-v2")


def _embed(text: str) -> list[float]:
    return _model.encode(text).tolist()


class LangMemAdapter:
    name = "langmem"

    def __init__(self) -> None:
        self._store: InMemoryStore | None = None

    async def setup(self) -> None:
        self._store = InMemoryStore(index=IndexConfig(embed=_embed))

    async def seed_many(
        self, memories: list[tuple[str, str, list[str], int]]
    ) -> None:
        for i, (text, scope, tags, importance) in enumerate(memories):
            self._store.put(
                ("memories",),
                str(i),
                {"text": text, "scope": scope, "tags": tags, "importance": importance},
                index=["text"],
            )

    async def search(
        self, query: str, tags: Optional[list[str]], k: int
    ) -> list[tuple[str, float]]:
        results = self._store.search(
            ("memories",), query=query, limit=k
        )
        out: list[tuple[str, float]] = []
        for item in results:
            score = item.score if item.score is not None else 0.0
            out.append((item.value.get("text", ""), score))
        return out

    async def teardown(self) -> None:
        self._store = None
