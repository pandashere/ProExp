from __future__ import annotations

import math
from datetime import datetime, timezone

from app.config import Settings
from app.models import MemoryItem
from app.retrieval.models import CandidateMemory, ScoredCandidate
from app.services.embedding_client import cosine_similarity


class WeightedRetrievalScorer:
    RETRIEVAL_SIMILARITY_WEIGHT = 0.70
    RETRIEVAL_CONFIDENCE_WEIGHT = 0.20
    RETRIEVAL_RECENCY_WEIGHT = 0.10

    def __init__(self, settings: Settings):
        self.settings = settings

    def score_candidates(self, query_embedding: list[float], candidates: list[CandidateMemory]) -> tuple[list[ScoredCandidate], float | None]:
        scored: list[ScoredCandidate] = []
        top_score: float | None = None
        for candidate in candidates:
            sim = cosine_similarity(query_embedding, candidate.embedding_vector or candidate.memory.embedding)
            recency = self._retrieval_recency_score(candidate.memory)
            score = (
                self.RETRIEVAL_SIMILARITY_WEIGHT * sim
                + self.RETRIEVAL_CONFIDENCE_WEIGHT * candidate.memory.confidence
                + self.RETRIEVAL_RECENCY_WEIGHT * recency
            )
            if candidate.read_only:
                score -= 0.02
            top_score = score if top_score is None else max(top_score, score)
            if score < self.settings.retrieval_min_score:
                continue
            scored.append(ScoredCandidate(score=score, candidate=candidate))
        scored.sort(key=lambda item: (item.score, item.candidate.memory.updated_at.timestamp()), reverse=True)
        return scored, top_score

    def _retrieval_recency_score(self, memory: MemoryItem) -> float:
        updated_at = self._as_utc(memory.updated_at)
        age_days = max((datetime.now(timezone.utc) - updated_at).total_seconds() / 86400.0, 0.0)
        half_life = max(float(self.settings.retrieval_half_life_days), 1.0)
        return math.exp(-0.693 * age_days / half_life)

    @staticmethod
    def _as_utc(value):
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)
