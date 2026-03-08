from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

from app.models import MemoryItem
from app.schemas import RetrievedMemory


CandidateKey = tuple[str, str | None]


@dataclass
class CandidateMemory:
    memory: MemoryItem
    read_only: bool
    from_share_id: str | None
    embedding_vector: list[float] | None = None
    embedding_space_id: str | None = None
    embedding_source: str = "legacy"


@dataclass
class ScoredCandidate:
    score: float
    candidate: CandidateMemory


@dataclass
class RetrievalExecutionContext:
    tenant_id: str
    user_id: str
    project_id: str
    query: str
    query_embedding: list[float]
    top_k: int
    project_ids: list[str] = field(default_factory=list)
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RetrievalExecutionResult:
    items: list[RetrievedMemory]
    top_hits: list[ScoredCandidate]
    candidate_count: int
    top_score: float | None
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass
class RetrievalLogEntry:
    memory_id: str
    score: float
    timestamp: datetime
