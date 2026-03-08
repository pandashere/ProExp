from __future__ import annotations

from typing import Protocol

from app.schemas import MemoryCard, SessionContext


class MemoryCardExtractor(Protocol):
    def extract_memory_card(self, context: SessionContext, clues: dict) -> tuple[MemoryCard, list[str]]:
        ...


class EmbeddingProvider(Protocol):
    def embed(self, text: str) -> list[float]:
        ...
