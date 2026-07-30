from __future__ import annotations

import os
from typing import Optional

os.environ.setdefault("OPENAI_API_KEY", "sk-placeholder-bypass-init")

from mem0 import Memory


class Mem0Adapter:
    name = "mem0"

    def __init__(self) -> None:
        self._mem: Memory | None = None
        self._ready = False
        self._reason: str | None = None

    async def setup(self) -> None:
        config = {
            "llm": {"provider": "openai", "config": {"model": "gpt-4o-mini"}},
            "embedder": {"provider": "huggingface"},
            "vector_store": {
                "provider": "qdrant",
                "config": {"embedding_model_dims": 384, "on_disk": False},
            },
        }
        try:
            self._mem = Memory.from_config(config)
            self._ready = True
        except Exception as exc:
            self._reason = f"init failed: {exc}"

    async def seed_many(
        self, memories: list[tuple[str, str, list[str], int]]
    ) -> None:
        for text, scope, tags, importance in memories:
            self._mem.add(
                text,
                user_id="eval",
                infer=False,
                metadata={"scope": scope, "tags": tags, "importance": importance},
            )

    async def search(
        self, query: str, tags: Optional[list[str]], k: int
    ) -> list[tuple[str, float]]:
        raw = self._mem.search(query, top_k=k, filters={"user_id": "eval"})
        out: list[tuple[str, float]] = []
        for r in raw.get("results", []):
            out.append((r.get("memory", ""), r.get("score", 0.0)))
        return out

    async def teardown(self) -> None:
        self._mem = None
