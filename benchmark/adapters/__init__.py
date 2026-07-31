from __future__ import annotations

from typing import Optional, Protocol


class MemoryTool(Protocol):
    """Minimal interface each tool adapter implements."""

    name: str

    async def setup(self) -> None:
        """Initialize the tool client / store."""

    async def seed_many(
        self, memories: list[tuple[str, str, list[str], int]]
    ) -> None:
        """Seed *text, scope, tags, importance* into the store."""

    async def search(
        self, query: str, tags: Optional[list[str]], k: int
    ) -> list[tuple[str, float]]:
        """Return up to *k* (text, score) results."""

    async def teardown(self) -> None:
        """Clean up resources."""
