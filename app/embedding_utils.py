from __future__ import annotations

import hashlib
from typing import Iterable

from app.config import Settings
from app.schemas import MemoryCard
from app.services.preprocessor import card_to_embedding_text

DEFAULT_EMBEDDING_INPUT_VERSION = "card_v1"
DEFAULT_EMBEDDING_METRIC = "cosine"


def default_embedding_space_id(settings: Settings) -> str:
    model = (settings.embedding_model or "unknown").strip().lower().replace("/", "_").replace(" ", "_")
    return f"{model}__{settings.embedding_dimension}__{DEFAULT_EMBEDDING_INPUT_VERSION}"


def embedding_content_hash(text: str) -> str:
    normalized = (text or "").strip()
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def memory_card_from_fields(
    *,
    title: str,
    solutions: str,
    trouble_shooting: str,
    applicability: Iterable[str] | None = None,
    anti_patterns: Iterable[str] | None = None,
    confidence: float = 0.8,
) -> MemoryCard:
    return MemoryCard(
        title=title,
        solutions=solutions or "",
        trouble_shooting=trouble_shooting or "",
        applicability=list(applicability or []),
        anti_patterns=list(anti_patterns or []),
        confidence=confidence,
    )


def embedding_text_and_hash(card: MemoryCard) -> tuple[str, str]:
    text = card_to_embedding_text(card)
    return text, embedding_content_hash(text)
