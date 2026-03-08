from __future__ import annotations

from sqlalchemy.orm import Session

from app.config import Settings
from app.retrieval.middleware import RetrievalMiddlewareChain
from app.retrieval.models import RetrievalExecutionContext, RetrievalExecutionResult
from app.retrieval.repository import CandidateRepository, SqlAlchemyCandidateRepository
from app.retrieval.scoring import WeightedRetrievalScorer
from app.schemas import RetrieveMemoryRequest, RetrievedMemory
from app.services.contracts import EmbeddingProvider


class RetrievalService:
    def __init__(
        self,
        db: Session,
        settings: Settings,
        embedding_provider: EmbeddingProvider,
        candidate_repository: CandidateRepository | None = None,
        scorer: WeightedRetrievalScorer | None = None,
        middleware_chain: RetrievalMiddlewareChain | None = None,
    ):
        self.db = db
        self.settings = settings
        self.embedding_provider = embedding_provider
        self.candidate_repository = candidate_repository or SqlAlchemyCandidateRepository(db, settings)
        self.scorer = scorer or WeightedRetrievalScorer(settings)
        self.middleware_chain = middleware_chain or RetrievalMiddlewareChain()

    def retrieve(self, req: RetrieveMemoryRequest) -> RetrievalExecutionResult:
        candidates = self.candidate_repository.list_visible_candidates(req)
        if not candidates:
            return RetrievalExecutionResult(items=[], top_hits=[], candidate_count=0, top_score=None)

        query_embedding = self.embedding_provider.embed(req.query)
        context = RetrievalExecutionContext(
            tenant_id=req.tenant_id,
            user_id=req.user_id,
            project_id=req.project_id,
            query=req.query,
            query_embedding=query_embedding,
            top_k=req.top_k,
            project_ids=list(req.project_ids),
        )
        middleware_state = self.middleware_chain.apply(context, candidates)
        filtered_candidates = list(middleware_state.candidates.values())
        scored, top_score = self.scorer.score_candidates(query_embedding, filtered_candidates)
        top_hits = scored[: req.top_k]
        items = [
            RetrievedMemory(
                memory_id=hit.candidate.memory.id,
                score=round(hit.score, 4),
                title=hit.candidate.memory.title,
                solutions=hit.candidate.memory.solutions or "",
                trouble_shooting=hit.candidate.memory.trouble_shooting or "",
                applicability=hit.candidate.memory.applicability,
                anti_patterns=hit.candidate.memory.anti_patterns,
                rating=hit.candidate.memory.rating,
                confidence=round(hit.candidate.memory.confidence, 4),
                version=hit.candidate.memory.version,
                visibility=hit.candidate.memory.visibility,
                owner_user_id=hit.candidate.memory.user_id,
                read_only=hit.candidate.read_only,
                from_share_id=hit.candidate.from_share_id,
                updated_at=hit.candidate.memory.updated_at,
            )
            for hit in top_hits
        ]
        return RetrievalExecutionResult(
            items=items,
            top_hits=top_hits,
            candidate_count=len(candidates),
            top_score=top_score,
            metadata=middleware_state.metadata,
        )
