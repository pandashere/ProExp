from __future__ import annotations

import logging
from dataclasses import dataclass
from datetime import datetime, timezone

from sqlalchemy import and_, false, func, or_, select, union_all
from sqlalchemy.orm import Session

from app.config import Settings
from app.errors import (
    DraftNotFoundError,
    ForbiddenError,
    InvalidRequestError,
    MemoryNotFoundError,
    ShareNotFoundError,
    ShareNotVisibleError,
    UnsupportedShareModeError,
)
from app.locks import scoped_lock
from app.models import (
    EmbeddingSpace,
    MemoryDraft,
    MemoryEmbedding,
    MemoryEvent,
    MemoryItem,
    MemoryShare,
    ProjectConfig,
    ProjectJoinRequest,
    ProjectMember,
    UserAccount,
    UserSession,
)
from app.schemas import (
    AcceptShareRequest,
    AcceptShareResponse,
    DismissShareRequest,
    DismissShareResponse,
    AdminBootstrapRequest,
    AdminBootstrapResponse,
    AdminEmbeddingRebuildItem,
    AdminEmbeddingRebuildPreviewRequest,
    AdminEmbeddingRebuildPreviewResponse,
    AdminEmbeddingRebuildRequest,
    AdminEmbeddingRebuildResponse,
    EmbeddingSpaceRecord,
    AdminEmbeddingSpaceListRequest,
    AdminEmbeddingSpaceListResponse,
    AdminDeleteProjectRequest,
    AdminDeleteProjectResponse,
    AdminDeleteUserRequest,
    AdminDeleteUserResponse,
    AdminMemoryListRequest,
    AdminMemoryListResponse,
    AdminMemoryOption,
    AdminMemoryUpdateRequest,
    AdminMemoryUpdateResponse,
    BookmarkMemoryRequest,
    BookmarkMemoryResponse,
    CommitMemoryRequest,
    CommitMemoryResponse,
    DraftRecord,
    DraftMemoryRequest,
    DraftMemoryResponse,
    MemoryCard,
    MemoryConflictItem,
    MemoryConflictOption,
    MemoryMetricItem,
    MemoryFeedbackRequest,
    MemoryFeedbackResponse,
    ProjectAdminMemoryActionRequest,
    ProjectAdminMemoryActionResponse,
    ProjectCreateRequest,
    ProjectCreateResponse,
    ProjectJoinListRequest,
    ProjectJoinListResponse,
    ProjectJoinRequestCreate,
    ProjectJoinRequestRecord,
    ProjectJoinRequestResponse,
    ProjectJoinReviewRequest,
    ProjectJoinReviewResponse,
    ProjectMemberAddRequest,
    ProjectMemberAddResponse,
    ProjectMemberListRequest,
    ProjectMemberListResponse,
    ProjectMemberRecord,
    ProjectMemberRemoveRequest,
    ProjectMemberRemoveResponse,
    ProjectLeaveRequest,
    ProjectLeaveResponse,
    ProjectSettingsGetRequest,
    ProjectSettingsGetResponse,
    ProjectSettingsUpdateRequest,
    ProjectSettingsUpdateResponse,
    RevokeShareRequest,
    RevokeShareResponse,
    RetrieveMemoryRequest,
    RetrieveMemoryResponse,
    RetrievedMemory,
    SessionFinalizeRequest,
    SessionFinalizeResponse,
    ShareListRequest,
    ShareListResponse,
    ShareRecord,
    ShareMemoryRequest,
    ShareMemoryResponse,
    StatsRequest,
    StatsResponse,
    UserBootstrapRequest,
    UserBootstrapResponse,
    UserDirectCreateMemoryRequest,
    UserDirectCreateMemoryResponse,
    UserDraftDeleteRequest,
    UserDraftDeleteResponse,
    UserDraftListRequest,
    UserDraftListResponse,
    UserMemoryDeleteRequest,
    UserMemoryDeleteResponse,
    UserMemoryUpdateRequest,
    UserMemoryUpdateResponse,
    UserInsightsRequest,
    UserInsightsResponse,
    UserMemoryListRequest,
    UserMemoryListResponse,
    UserMemoryRestoreRequest,
    UserMemoryRestoreResponse,
)
from app.retrieval import CandidateMemory, RetrievalService
from app.embedding_utils import (
    DEFAULT_EMBEDDING_INPUT_VERSION,
    DEFAULT_EMBEDDING_METRIC,
    default_embedding_space_id,
    embedding_text_and_hash,
    memory_card_from_fields,
)
from app.services.embedding_client import EmbeddingClient, cosine_similarity
from app.services.contracts import EmbeddingProvider, MemoryCardExtractor
from app.services.llm_client import LLMExtractor
from app.services.preprocessor import build_clues, card_to_embedding_text


logger = logging.getLogger(__name__)


VALID_STATUSES = {"active", "deprecated"}
VALID_VISIBILITIES = {"private", "group"}


@dataclass
class SimilarityMatch:
    memory: MemoryItem
    score: float


class MemoryService:
    DEFAULT_CONFIDENCE = 0.60
    DEFAULT_USER_RATING = 4
    MAX_SIMILAR_CONFLICTS = 3
    CONFIDENCE_BASE_WEIGHT = 0.45
    CONFIDENCE_CARD_WEIGHT = 0.25
    CONFIDENCE_RATING_WEIGHT = 0.30
    LOW_RATING_PENALTY = 0.20
    SHARE_ACCEPT_CONFIDENCE_PENALTY = 0.05
    SHARE_ACCEPT_CONFIDENCE_FLOOR = 0.10
    SIMILARITY_SCORE_PRECISION = 6

    def __init__(
        self,
        db: Session,
        settings: Settings,
        extractor: MemoryCardExtractor | None = None,
        embedding_client: EmbeddingProvider | None = None,
        retrieval_service: RetrievalService | None = None,
    ):
        self.db = db
        self.settings = settings
        self.extractor = extractor or LLMExtractor(settings)
        self.embedding_client = embedding_client or EmbeddingClient(settings)
        self.retrieval_service = retrieval_service or RetrievalService(db, settings, self.embedding_client)

    def _default_space_id(self) -> str:
        return default_embedding_space_id(self.settings)

    def _embedding_space_record(self, space: EmbeddingSpace) -> EmbeddingSpaceRecord:
        return EmbeddingSpaceRecord(
            space_id=space.space_id,
            provider=space.provider,
            model=space.model,
            dimension=space.dimension,
            metric=space.metric,
            input_version=space.input_version,
            status=space.status,
            is_default_write=space.is_default_write,
            is_default_query=space.is_default_query,
        )

    def _ensure_default_embedding_space(self) -> EmbeddingSpace:
        space_id = self._default_space_id()
        space = self.db.scalar(select(EmbeddingSpace).where(EmbeddingSpace.space_id == space_id))
        if space:
            return space
        space = EmbeddingSpace(
            space_id=space_id,
            provider="configured",
            model=self.settings.embedding_model,
            dimension=self.settings.embedding_dimension,
            metric=DEFAULT_EMBEDDING_METRIC,
            input_version=DEFAULT_EMBEDDING_INPUT_VERSION,
            status="active",
            is_default_write=True,
            is_default_query=True,
        )
        self.db.add(space)
        self.db.flush()
        return space

    def _memory_card_for_embedding(self, memory: MemoryItem) -> MemoryCard:
        return memory_card_from_fields(
            title=memory.title,
            solutions=memory.solutions or "",
            trouble_shooting=memory.trouble_shooting or "",
            applicability=list(memory.applicability or []),
            anti_patterns=list(memory.anti_patterns or []),
            confidence=memory.confidence or self.DEFAULT_CONFIDENCE,
        )

    def _active_embedding_record(self, tenant_id: str, memory_id: str, space_id: str) -> MemoryEmbedding | None:
        return self.db.scalar(
            select(MemoryEmbedding)
            .where(MemoryEmbedding.tenant_id == tenant_id)
            .where(MemoryEmbedding.memory_id == memory_id)
            .where(MemoryEmbedding.embedding_space_id == space_id)
            .where(MemoryEmbedding.status == "active")
            .order_by(MemoryEmbedding.generated_at.desc(), MemoryEmbedding.updated_at.desc())
        )

    def _mark_embeddings_stale(self, tenant_id: str, memory_id: str, content_hash: str) -> int:
        rows = list(
            self.db.scalars(
                select(MemoryEmbedding)
                .where(MemoryEmbedding.tenant_id == tenant_id)
                .where(MemoryEmbedding.memory_id == memory_id)
                .where(MemoryEmbedding.status == "active")
            )
        )
        changed = 0
        for row in rows:
            if row.content_hash != content_hash:
                row.status = "stale"
                changed += 1
        return changed

    def _upsert_embedding_record(
        self,
        *,
        tenant_id: str,
        memory_id: str,
        space_id: str,
        embedding: list[float] | None,
        content_hash: str,
        generation_error: str | None = None,
        status: str = "active",
    ) -> MemoryEmbedding:
        record = self._active_embedding_record(tenant_id, memory_id, space_id)
        if not record:
            record = self.db.scalar(
                select(MemoryEmbedding)
                .where(MemoryEmbedding.tenant_id == tenant_id)
                .where(MemoryEmbedding.memory_id == memory_id)
                .where(MemoryEmbedding.embedding_space_id == space_id)
                .order_by(MemoryEmbedding.generated_at.desc(), MemoryEmbedding.updated_at.desc())
            )
        if not record:
            import uuid

            record = MemoryEmbedding(
                id=str(uuid.uuid4()),
                tenant_id=tenant_id,
                memory_id=memory_id,
                embedding_space_id=space_id,
                content_hash=content_hash,
                content_version=1,
                status=status,
                generation_error=generation_error,
                embedding=embedding,
                generated_at=datetime.now(timezone.utc),
            )
            self.db.add(record)
            self.db.flush()
            return record

        record.content_hash = content_hash
        record.content_version = int(record.content_version or 0) + 1
        record.status = status
        record.generation_error = generation_error
        record.embedding = embedding
        record.generated_at = datetime.now(timezone.utc)
        self.db.flush()
        return record

    def _sync_default_embedding_for_memory(self, memory: MemoryItem, embedding: list[float]) -> None:
        space = self._ensure_default_embedding_space()
        _, content_hash = embedding_text_and_hash(self._memory_card_for_embedding(memory))
        self._mark_embeddings_stale(memory.tenant_id, memory.id, content_hash)
        self._upsert_embedding_record(
            tenant_id=memory.tenant_id,
            memory_id=memory.id,
            space_id=space.space_id,
            embedding=embedding,
            content_hash=content_hash,
            status="active",
        )

    def _clone_embedding_records(self, source: MemoryItem, cloned: MemoryItem) -> None:
        source_records = list(
            self.db.scalars(
                select(MemoryEmbedding)
                .where(MemoryEmbedding.tenant_id == source.tenant_id)
                .where(MemoryEmbedding.memory_id == source.id)
                .where(MemoryEmbedding.status == "active")
            )
        )
        if source_records:
            for source_record in source_records:
                self._upsert_embedding_record(
                    tenant_id=cloned.tenant_id,
                    memory_id=cloned.id,
                    space_id=source_record.embedding_space_id,
                    embedding=list(source_record.embedding or []) if source_record.embedding else None,
                    content_hash=source_record.content_hash,
                    status="active",
                )
            return

        if cloned.embedding:
            self._sync_default_embedding_for_memory(cloned, cloned.embedding)

    def _embedding_status_map(self, memories: list[MemoryItem]) -> dict[str, dict[str, object]]:
        if not memories:
            return {}
        space_id = self._default_space_id()
        memory_ids = [memory.id for memory in memories]
        rows = list(
            self.db.scalars(
                select(MemoryEmbedding)
                .where(MemoryEmbedding.memory_id.in_(memory_ids))
                .where(MemoryEmbedding.embedding_space_id == space_id)
                .order_by(MemoryEmbedding.generated_at.desc(), MemoryEmbedding.updated_at.desc())
            )
        )
        latest: dict[str, MemoryEmbedding] = {}
        for row in rows:
            latest.setdefault(row.memory_id, row)
        output: dict[str, dict[str, object]] = {}
        for memory in memories:
            row = latest.get(memory.id)
            expected_hash = embedding_text_and_hash(self._memory_card_for_embedding(memory))[1]
            if row:
                output[memory.id] = {
                    "space_id": row.embedding_space_id,
                    "status": row.status,
                    "hash_matches": row.content_hash == expected_hash,
                    "generated_at": row.generated_at,
                }
            else:
                output[memory.id] = {
                    "space_id": space_id,
                    "status": "legacy_only" if memory.embedding else "missing",
                    "hash_matches": None,
                    "generated_at": None,
                }
        return output

    def create_draft(self, req: DraftMemoryRequest) -> DraftMemoryResponse:
        context = req.session_context
        if len(context.conversation_window) > self.settings.max_context_messages:
            context.conversation_window = context.conversation_window[-self.settings.max_context_messages :]

        clues = build_clues(context)
        card, quality_notes = self.extractor.extract_memory_card(context, clues)

        draft = MemoryDraft(
            tenant_id=context.tenant_id,
            user_id=context.user_id,
            project_id=context.project_id,
            session_id=context.session_id,
            scenario_key=clues["scenario_key"],
            payload=card.model_dump(mode="json"),
            raw_context=req.model_dump(mode="json"),
            status="draft",
        )

        self.db.add(draft)
        self.db.commit()
        self.db.refresh(draft)

        return DraftMemoryResponse(
            draft_id=draft.id,
            scenario_key=draft.scenario_key,
            card=card,
            quality_notes=quality_notes,
        )

    def list_user_drafts(self, req: UserDraftListRequest) -> UserDraftListResponse:
        q = (
            select(MemoryDraft)
            .where(MemoryDraft.tenant_id == req.tenant_id)
            .where(MemoryDraft.user_id == req.user_id)
            .order_by(MemoryDraft.updated_at.desc(), MemoryDraft.created_at.desc())
            .limit(req.limit)
        )
        if req.project_id:
            q = q.where(MemoryDraft.project_id == req.project_id)
        if req.status:
            q = q.where(MemoryDraft.status == req.status)

        drafts = list(self.db.scalars(q))
        items: list[DraftRecord] = []
        for draft in drafts:
            card = self._card_from_draft(draft)
            items.append(
                DraftRecord(
                    draft_id=draft.id,
                    title=card.title,
                    solutions=card.solutions,
                    trouble_shooting=card.trouble_shooting,
                    project_id=draft.project_id,
                    session_id=draft.session_id,
                    scenario_key=draft.scenario_key,
                    status=draft.status,
                    confidence=round(card.confidence, 4),
                    created_at=draft.created_at,
                    updated_at=draft.updated_at,
                )
            )
        return UserDraftListResponse(items=items)

    def delete_user_draft(self, req: UserDraftDeleteRequest) -> UserDraftDeleteResponse:
        draft = self.db.scalar(
            select(MemoryDraft)
            .where(MemoryDraft.id == req.draft_id)
            .where(MemoryDraft.tenant_id == req.tenant_id)
            .where(MemoryDraft.user_id == req.user_id)
        )
        if not draft:
            return UserDraftDeleteResponse(
                deleted=False,
                draft_id=req.draft_id,
                status="not_found",
                reason="draft_not_found",
            )

        self.db.delete(draft)
        self.db.commit()
        return UserDraftDeleteResponse(deleted=True, draft_id=req.draft_id, status="deleted")

    def finalize_session(self, req: SessionFinalizeRequest) -> SessionFinalizeResponse:
        draft = self.create_draft(DraftMemoryRequest(session_context=req.session_context))
        commit_result: CommitMemoryResponse | None = None

        if req.auto_commit:
            commit_result = self.commit_draft(
                CommitMemoryRequest(
                    tenant_id=req.session_context.tenant_id,
                    user_id=req.session_context.user_id,
                    project_id=req.session_context.project_id,
                    draft_id=draft.draft_id,
                    user_rating=req.user_rating,
                    edited_content=req.edited_content,
                    visibility=req.visibility,
                )
            )

        return SessionFinalizeResponse(draft=draft, commit=commit_result)

    def commit_draft(self, req: CommitMemoryRequest) -> CommitMemoryResponse:
        draft = self._get_draft(req)
        if not draft:
            raise DraftNotFoundError()

        with scoped_lock("commit", req.tenant_id, req.user_id, req.project_id):
            fresh_status = self.db.execute(
                select(MemoryDraft.status).where(MemoryDraft.id == req.draft_id)
            ).scalar_one_or_none()
            if fresh_status != "draft":
                return CommitMemoryResponse(
                    committed=False,
                    action="skipped",
                    reason="draft_already_processed",
                    status=fresh_status or "unknown",
                )
            normalized_visibility = req.visibility.lower().strip()
            if normalized_visibility not in {"private", "group"}:
                return CommitMemoryResponse(
                    committed=False,
                    action="skipped",
                    reason="unsupported_visibility",
                    status="draft",
                )
            if normalized_visibility == "group":
                _any_member = self.db.scalar(
                    select(ProjectMember.id)
                    .where(ProjectMember.tenant_id == req.tenant_id)
                    .where(ProjectMember.project_id == req.project_id)
                )
                if _any_member is not None:
                    _is_member = self.db.scalar(
                        select(ProjectMember.id)
                        .where(ProjectMember.tenant_id == req.tenant_id)
                        .where(ProjectMember.project_id == req.project_id)
                        .where(ProjectMember.user_id == req.user_id)
                    )
                    if _is_member is None:
                        normalized_visibility = "private"

            try:
                card = req.edited_content or self._card_from_draft(draft, strict=True)
            except Exception:
                draft.status = "invalid_payload"
                self.db.commit()
                return CommitMemoryResponse(
                    committed=False,
                    action="skipped",
                    reason="draft_payload_invalid",
                    status="invalid_payload",
                )
            user_rating = self._resolved_user_rating(req.user_rating)
            if user_rating <= 2:
                draft.status = "rejected_low_rating"
                self.db.commit()
                return CommitMemoryResponse(
                    committed=False,
                    action="skipped",
                    reason="user_rating_too_low",
                    status=draft.status,
                )

            draft_context = self._draft_session_context(draft)
            if draft_context is not None:
                clues = build_clues(draft_context)
                if not self._session_has_sufficient_signal(clues):
                    logger.debug(
                        "skip_commit_low_signal tenant=%s user=%s project=%s draft=%s",
                        req.tenant_id,
                        req.user_id,
                        req.project_id,
                        req.draft_id,
                    )
                    draft.status = "skipped_low_signal"
                    self.db.commit()
                    return CommitMemoryResponse(
                        committed=False,
                        action="skipped",
                        reason="insufficient_session_signal",
                        status=draft.status,
                    )

            embedding_text = card_to_embedding_text(card)
            embedding = self.embedding_client.embed(embedding_text)

            title_match = self._find_memory_by_title(
                tenant_id=req.tenant_id,
                user_id=req.user_id,
                project_id=req.project_id,
                title=card.title,
            )
            similar_matches = self._find_similar_memories(
                tenant_id=req.tenant_id,
                user_id=req.user_id,
                project_id=req.project_id,
                embedding=embedding,
            )
            qualified_matches = [
                match
                for match in similar_matches
                if round(match.score, self.SIMILARITY_SCORE_PRECISION) >= self.settings.similarity_threshold
            ]
            confirmed_existing_id = (req.confirm_existing_memory_id or "").strip() or None
            confirmed_create_new = bool(req.confirm_create_new or req.ignore_similar_conflict)
            conflict_type: str | None = None
            confirmed_existing: MemoryItem | None = None

            if title_match:
                conflict_type = "title_conflict"
                if confirmed_existing_id:
                    if confirmed_existing_id != title_match.id:
                        return CommitMemoryResponse(
                            committed=False,
                            action="skipped",
                            reason="confirmation_target_mismatch",
                            status="draft",
                        )
                    confirmed_existing = title_match
                else:
                    return CommitMemoryResponse(
                        committed=False,
                        action="confirmation_required",
                        reason=conflict_type,
                        status="draft",
                        **self._build_conflict_response_fields(conflict_type=conflict_type, title_match=title_match),
                    )
            elif qualified_matches:
                conflict_type = "similar_memory_detected"
                if confirmed_existing_id:
                    confirmed_existing = next(
                        (match.memory for match in qualified_matches if match.memory.id == confirmed_existing_id),
                        None,
                    )
                    if confirmed_existing is None:
                        return CommitMemoryResponse(
                            committed=False,
                            action="skipped",
                            reason="confirmation_target_mismatch",
                            status="draft",
                        )
                elif not confirmed_create_new:
                    return CommitMemoryResponse(
                        committed=False,
                        action="confirmation_required",
                        reason=conflict_type,
                        status="draft",
                        **self._build_conflict_response_fields(conflict_type=conflict_type, similar_matches=qualified_matches),
                    )

            if confirmed_existing:
                memory = confirmed_existing
                before_snapshot = self._snapshot_memory(memory)
                before = {
                    "version": memory.version,
                    "confidence": memory.confidence,
                    "rating": memory.rating,
                    "visibility": memory.visibility,
                }
                self._apply_card(
                    memory,
                    card,
                    user_rating,
                    embedding,
                    draft.session_id,
                    visibility=normalized_visibility,
                )
                memory.version += 1
                after_snapshot = self._snapshot_memory(memory)
                event_delta = {
                    "before": before,
                    "after": {
                        "version": memory.version,
                        "confidence": memory.confidence,
                        "rating": memory.rating,
                        "visibility": memory.visibility,
                    },
                    "before_snapshot": before_snapshot,
                    "after_snapshot": after_snapshot,
                    "confirmed": True,
                    "conflict_type": conflict_type,
                }
                matched_similarity = next((match for match in qualified_matches if match.memory.id == memory.id), None)
                if matched_similarity is not None:
                    event_delta["similarity"] = round(matched_similarity.score, 4)

                self._log_event(
                    memory.id,
                    "overwrite" if conflict_type == "title_conflict" else "update",
                    event_delta,
                )
                self._sync_default_embedding_for_memory(memory, embedding)
            else:
                memory = MemoryItem(
                    tenant_id=req.tenant_id,
                    user_id=req.user_id,
                    project_id=req.project_id,
                    scenario_key=draft.scenario_key,
                    title=card.title,
                    solutions=card.solutions,
                    trouble_shooting=card.trouble_shooting,
                    applicability=card.applicability,
                    anti_patterns=card.anti_patterns,
                    source_session_id=draft.session_id,
                    source_memory_id=None,
                    visibility=normalized_visibility,
                    rating=user_rating,
                    confidence=self._blend_confidence(card.confidence, user_rating, base=None),
                    status="active",
                    version=1,
                    embedding=embedding,
                )
                self.db.add(memory)
                self.db.flush()
                self._sync_default_embedding_for_memory(memory, embedding)
                self._log_event(
                    memory.id,
                    "create",
                    {
                        "from_draft_id": draft.id,
                        "visibility": normalized_visibility,
                        "confirmed": conflict_type == "similar_memory_detected",
                        "conflict_type": conflict_type,
                    },
                )

            draft.status = "committed"
            self.db.commit()
            self.db.refresh(memory)

            return CommitMemoryResponse(
                committed=True,
                action="confirmed_update" if confirmed_existing else ("confirmed_create" if conflict_type == "similar_memory_detected" else "created"),
                reason=conflict_type,
                memory_id=memory.id,
                version=memory.version,
                status=memory.status,
            )

    def retrieve(self, req: RetrieveMemoryRequest) -> RetrieveMemoryResponse:
        result = self.retrieval_service.retrieve(req)
        if result.candidate_count == 0:
            logger.info(
                "retrieve_miss tenant=%s user=%s project=%s query_length=%s candidate_count=0 top_score=none",
                req.tenant_id,
                req.user_id,
                req.project_id,
                len(req.query),
            )
            return RetrieveMemoryResponse(items=[])

        if not result.top_hits:
            logger.info(
                "retrieve_below_threshold tenant=%s user=%s project=%s query_length=%s candidate_count=%s top_score=%s min_score=%s",
                req.tenant_id,
                req.user_id,
                req.project_id,
                len(req.query),
                result.candidate_count,
                "none" if result.top_score is None else round(result.top_score, 4),
                self.settings.retrieval_min_score,
            )
            return RetrieveMemoryResponse(items=[])

        if result.top_hits:
            query_excerpt = req.query[:180]
            for hit in result.top_hits:
                self._log_event(
                    hit.candidate.memory.id,
                    "retrieve_hit",
                    {"score": round(hit.score, 4), "query": query_excerpt},
                    operator="user",
                )
            self.db.commit()

        return RetrieveMemoryResponse(items=result.items)

    def apply_feedback(self, req: MemoryFeedbackRequest) -> MemoryFeedbackResponse:
        q = (
            select(MemoryItem)
            .where(MemoryItem.id == req.memory_id)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.user_id == req.user_id)
            .where(MemoryItem.project_id == req.project_id)
        )
        memory = self.db.scalar(q)
        if not memory:
            raise MemoryNotFoundError()

        with scoped_lock("feedback", req.tenant_id, req.memory_id):
            self.db.refresh(memory)

            if memory.status == "deprecated":
                return MemoryFeedbackResponse(
                    memory_id=memory.id,
                    confidence=round(memory.confidence, 4),
                    rating=memory.rating,
                    status=memory.status,
                )

            confidence_delta = (req.score - 3) * 0.05
            confidence_delta += 0.05 if req.useful else -0.08

            memory.confidence = self._clamp(memory.confidence + confidence_delta, 0.0, 1.0)
            memory.rating = int(round((memory.rating + req.score) / 2))

            before_snapshot: dict[str, object] | None = None
            if not req.useful and memory.confidence < 0.2:
                before_snapshot = self._snapshot_memory(memory)
                memory.status = "deprecated"

            self._log_event(
                memory.id,
                "feedback",
                {
                    "useful": req.useful,
                    "score": req.score,
                    "confidence": memory.confidence,
                    "rating": memory.rating,
                    "status": memory.status,
                    "before_snapshot": before_snapshot if memory.status == "deprecated" else None,
                },
                operator="user",
            )

            self.db.commit()
        self.db.refresh(memory)

        return MemoryFeedbackResponse(
            memory_id=memory.id,
            confidence=round(memory.confidence, 4),
            rating=memory.rating,
            status=memory.status,
        )

    def share_memory(self, req: ShareMemoryRequest) -> ShareMemoryResponse:
        q = (
            select(MemoryItem)
            .where(MemoryItem.id == req.memory_id)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.user_id == req.from_user_id)
        )
        memory = self.db.scalar(q)
        if not memory:
            raise MemoryNotFoundError("source memory not found")

        if req.mode != "readonly":
            raise UnsupportedShareModeError()

        if req.to_user_id and req.to_user_id == req.from_user_id:
            raise InvalidRequestError("cannot share memory with yourself")

        if req.to_project_id:
            _any_proj_member = self.db.scalar(
                select(ProjectMember.id)
                .where(ProjectMember.tenant_id == req.tenant_id)
                .where(ProjectMember.project_id == req.to_project_id)
            )
            if _any_proj_member is not None:
                _from_is_member = self.db.scalar(
                    select(ProjectMember.id)
                    .where(ProjectMember.tenant_id == req.tenant_id)
                    .where(ProjectMember.project_id == req.to_project_id)
                    .where(ProjectMember.user_id == req.from_user_id)
                )
                if _from_is_member is None:
                    raise ForbiddenError("user is not a member of the target project")

        if req.to_user_id:
            dedup_target = MemoryShare.to_user_id == req.to_user_id
        else:
            dedup_target = MemoryShare.to_project_id == req.to_project_id

        existing_share_id = self.db.scalar(
            select(MemoryShare.id)
            .where(MemoryShare.tenant_id == req.tenant_id)
            .where(MemoryShare.memory_id == req.memory_id)
            .where(MemoryShare.from_user_id == req.from_user_id)
            .where(MemoryShare.mode == "readonly")
            .where(MemoryShare.status == "active")
            .where(dedup_target)
        )
        if existing_share_id:
            return ShareMemoryResponse(
                share_id=existing_share_id,
                memory_id=req.memory_id,
                mode="readonly",
                status="active",
            )

        share = MemoryShare(
            tenant_id=req.tenant_id,
            memory_id=req.memory_id,
            from_user_id=req.from_user_id,
            to_user_id=req.to_user_id,
            to_project_id=req.to_project_id,
            mode="readonly",
            status="active",
        )
        self.db.add(share)
        self.db.flush()
        self._log_event(memory.id, "share", {"share_id": share.id, "mode": share.mode})
        self.db.commit()

        return ShareMemoryResponse(
            share_id=share.id,
            memory_id=share.memory_id,
            mode=share.mode,
            status=share.status,
        )

    def accept_share(self, req: AcceptShareRequest) -> AcceptShareResponse:
        with scoped_lock("share:accept", req.tenant_id, req.share_id, req.user_id):
            share_q = (
                select(MemoryShare)
                .where(MemoryShare.id == req.share_id)
                .where(MemoryShare.tenant_id == req.tenant_id)
            )
            share = self.db.scalar(share_q)
            if not share:
                raise ShareNotFoundError()

            if share.status not in {"active", "accepted"}:
                return AcceptShareResponse(
                    accepted=False,
                    share_id=share.id,
                    status=share.status,
                    reason="share_not_active",
                )

            if not self._share_visible_to_user(share, req.tenant_id, req.user_id, project_id=req.project_id):
                raise ShareNotVisibleError()

            if share.from_user_id == req.user_id:
                return AcceptShareResponse(
                    accepted=False,
                    share_id=share.id,
                    status=share.status,
                    reason="cannot_accept_own_share",
                )

            if share.accepted_by_user_id == req.user_id and share.accepted_memory_id:
                return AcceptShareResponse(
                    accepted=True,
                    share_id=share.id,
                    memory_id=share.accepted_memory_id,
                    status="accepted",
                )

            # Project-scoped readonly share can be accepted by multiple users independently.
            # We keep the source share active and persist a per-user accepted marker.
            is_project_share = bool(share.to_project_id) and not share.to_user_id
            if is_project_share:
                _any_proj_m = self.db.scalar(
                    select(ProjectMember.id)
                    .where(ProjectMember.tenant_id == req.tenant_id)
                    .where(ProjectMember.project_id == share.to_project_id)
                )
                if _any_proj_m is not None:
                    _is_proj_m = self.db.scalar(
                        select(ProjectMember.id)
                        .where(ProjectMember.tenant_id == req.tenant_id)
                        .where(ProjectMember.project_id == share.to_project_id)
                        .where(ProjectMember.user_id == req.user_id)
                    )
                    if _is_proj_m is None:
                        raise ForbiddenError("user is not a member of the target project")
                marker = self._find_user_accept_marker(
                    tenant_id=req.tenant_id,
                    from_user_id=share.from_user_id,
                    memory_id=share.memory_id,
                    user_id=req.user_id,
                )
                if marker and marker.accepted_memory_id:
                    return AcceptShareResponse(
                        accepted=True,
                        share_id=share.id,
                        memory_id=marker.accepted_memory_id,
                        status="accepted",
                    )

            source_q = (
                select(MemoryItem)
                .where(MemoryItem.id == share.memory_id)
                .where(MemoryItem.tenant_id == req.tenant_id)
                .where(MemoryItem.status == "active")
            )
            source = self.db.scalar(source_q)
            if not source:
                return AcceptShareResponse(
                    accepted=False,
                    share_id=share.id,
                    status=share.status,
                    reason="source_memory_not_found",
                )

            cloned = MemoryItem(
                tenant_id=req.tenant_id,
                user_id=req.user_id,
                project_id=req.project_id,
                scenario_key=source.scenario_key,
                title=source.title,
                solutions=source.solutions,
                trouble_shooting=source.trouble_shooting,
                applicability=source.applicability,
                anti_patterns=source.anti_patterns,
                source_session_id=source.source_session_id,
                source_memory_id=source.id,
                visibility="private",
                rating=source.rating,
                confidence=max(self.SHARE_ACCEPT_CONFIDENCE_FLOOR, source.confidence - self.SHARE_ACCEPT_CONFIDENCE_PENALTY),
                status="active",
                version=1,
                embedding=source.embedding,
            )
            self.db.add(cloned)
            self.db.flush()
            self._clone_embedding_records(source, cloned)

            if is_project_share:
                marker_share = MemoryShare(
                    tenant_id=req.tenant_id,
                    memory_id=share.memory_id,
                    from_user_id=share.from_user_id,
                    to_user_id=req.user_id,
                    to_project_id=None,
                    mode="readonly",
                    status="accepted",
                    accepted_by_user_id=req.user_id,
                    accepted_memory_id=cloned.id,
                )
                self.db.add(marker_share)
                self.db.flush()
                self._log_event(
                    source.id,
                    "share_accept",
                    {"share_id": share.id, "accept_record_id": marker_share.id, "cloned_memory_id": cloned.id},
                    operator="user",
                )
                status = "accepted"
            else:
                share.status = "accepted"
                share.accepted_by_user_id = req.user_id
                share.accepted_memory_id = cloned.id
                self._log_event(source.id, "share_accept", {"share_id": share.id, "cloned_memory_id": cloned.id}, operator="user")
                status = share.status
            self._log_event(cloned.id, "create", {"source_share_id": share.id, "source_memory_id": source.id}, operator="user")

            self.db.commit()

            return AcceptShareResponse(
                accepted=True,
                share_id=share.id,
                memory_id=cloned.id,
                status=status,
            )

    def revoke_share(self, req: RevokeShareRequest, *, is_admin: bool = False) -> RevokeShareResponse:
        share_q = (
            select(MemoryShare)
            .where(MemoryShare.id == req.share_id)
            .where(MemoryShare.tenant_id == req.tenant_id)
        )
        share = self.db.scalar(share_q)
        if not share:
            raise ShareNotFoundError()

        if share.status != "active":
            return RevokeShareResponse(revoked=False, share_id=req.share_id, status=share.status, reason="share_not_active")

        if not is_admin and req.requester_user_id != share.from_user_id:
            raise ShareNotVisibleError("share_not_owned_by_requester")

        share.status = "revoked"
        self._log_event(share.memory_id, "share_revoke", {"share_id": share.id}, operator="admin" if is_admin else "user")
        self.db.commit()
        return RevokeShareResponse(revoked=True, share_id=share.id, status=share.status)

    def dismiss_share(self, req: DismissShareRequest) -> DismissShareResponse:
        share_q = (
            select(MemoryShare)
            .where(MemoryShare.id == req.share_id)
            .where(MemoryShare.tenant_id == req.tenant_id)
        )
        share = self.db.scalar(share_q)
        if not share:
            raise ShareNotFoundError()

        if share.status != "active":
            return DismissShareResponse(dismissed=False, share_id=req.share_id, status=share.status, reason="share_not_active")

        if not self._share_visible_to_user(share, req.tenant_id, req.user_id, project_id=req.project_id):
            raise ShareNotVisibleError()

        if share.to_user_id:
            if share.to_user_id != req.user_id:
                raise ShareNotVisibleError()
            share.status = "dismissed"
            self._log_event(share.memory_id, "share_dismiss", {"share_id": share.id}, operator="user")
            self.db.commit()
            return DismissShareResponse(dismissed=True, share_id=share.id, status=share.status)

        marker = self._find_user_dismiss_marker(
            tenant_id=req.tenant_id,
            from_user_id=share.from_user_id,
            memory_id=share.memory_id,
            user_id=req.user_id,
        )
        if marker:
            return DismissShareResponse(dismissed=True, share_id=share.id, status=marker.status, reason="already_dismissed")

        marker_share = MemoryShare(
            tenant_id=req.tenant_id,
            memory_id=share.memory_id,
            from_user_id=share.from_user_id,
            to_user_id=req.user_id,
            to_project_id=None,
            mode="readonly",
            status="dismissed",
        )
        self.db.add(marker_share)
        self.db.flush()
        self._log_event(share.memory_id, "share_dismiss", {"share_id": share.id, "dismiss_record_id": marker_share.id}, operator="user")
        self.db.commit()
        return DismissShareResponse(dismissed=True, share_id=share.id, status="dismissed")

    def bookmark_memory(self, req: BookmarkMemoryRequest) -> BookmarkMemoryResponse:
        source_q = (
            select(MemoryItem)
            .where(MemoryItem.id == req.memory_id)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.status == "active")
        )
        source = self.db.scalar(source_q)
        if not source:
            return BookmarkMemoryResponse(
                bookmarked=False,
                memory_id=req.memory_id,
                status="not_found",
                reason="source_memory_not_found",
            )

        if source.user_id == req.user_id:
            return BookmarkMemoryResponse(
                bookmarked=False,
                memory_id=source.id,
                status="skipped",
                reason="already_owned",
            )

        visible = False
        if source.visibility == "group" and source.project_id == req.project_id:
            visible = True

        if not visible:
            share_visibility_q = (
                select(MemoryShare.id)
                .where(MemoryShare.tenant_id == req.tenant_id)
                .where(MemoryShare.memory_id == source.id)
                .where(MemoryShare.mode == "readonly")
                .where(MemoryShare.status.in_(["active", "accepted"]))
                .where(
                    or_(
                        MemoryShare.to_user_id == req.user_id,
                        MemoryShare.to_project_id == req.project_id,
                    )
                )
            )
            visible = self.db.scalar(share_visibility_q) is not None

        if not visible:
            return BookmarkMemoryResponse(
                bookmarked=False,
                memory_id=source.id,
                status="forbidden",
                reason="memory_not_visible_to_user",
            )

        existing_q = (
            select(MemoryShare)
            .where(MemoryShare.tenant_id == req.tenant_id)
            .where(MemoryShare.memory_id == source.id)
            .where(MemoryShare.mode == "readonly")
            .where(MemoryShare.status.in_(["active", "accepted"]))
            .where(MemoryShare.to_user_id == req.user_id)
        )
        with scoped_lock("bookmark", req.tenant_id, req.memory_id, req.user_id):
            existing = self.db.scalar(existing_q)
            if existing:
                return BookmarkMemoryResponse(
                    bookmarked=True,
                    memory_id=source.id,
                    share_id=existing.id,
                    status=existing.status,
                    reason="already_bookmarked",
                )

            share = MemoryShare(
                tenant_id=req.tenant_id,
                memory_id=source.id,
                from_user_id=source.user_id,
                to_user_id=req.user_id,
                to_project_id=None,
                mode="readonly",
                status="active",
            )
            self.db.add(share)
            self.db.flush()
            self._log_event(source.id, "share", {"share_id": share.id, "mode": "readonly", "auto_bookmark": True}, operator="user")
            self.db.commit()

        return BookmarkMemoryResponse(
            bookmarked=True,
            memory_id=source.id,
            share_id=share.id,
            status=share.status,
        )

    def user_delete_memory(self, req: UserMemoryDeleteRequest) -> UserMemoryDeleteResponse:
        memory_q = (
            select(MemoryItem)
            .where(MemoryItem.id == req.memory_id)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.user_id == req.user_id)
            .where(MemoryItem.project_id == req.project_id)
        )
        memory = self.db.scalar(memory_q)
        if not memory:
            return UserMemoryDeleteResponse(
                deleted=False,
                memory_id=req.memory_id,
                status="not_found",
                reason="memory_not_found",
            )

        with scoped_lock("memory:modify", req.tenant_id, req.memory_id):
            self.db.refresh(memory)
            if memory.status == "deprecated":
                return UserMemoryDeleteResponse(
                    deleted=True,
                    memory_id=memory.id,
                    status=memory.status,
                    reason="already_deleted",
                )

            before_snapshot = self._snapshot_memory(memory)
            memory.status = "deprecated"
            memory.version += 1
            self._log_event(
                memory.id,
                "user_delete",
                {"before_snapshot": before_snapshot, "after_status": memory.status, "after_version": memory.version},
                operator="user",
            )
            self.db.commit()
        return UserMemoryDeleteResponse(
            deleted=True,
            memory_id=memory.id,
            status=memory.status,
        )

    def user_restore_memory(self, req: UserMemoryRestoreRequest) -> UserMemoryRestoreResponse:
        memory_q = (
            select(MemoryItem)
            .where(MemoryItem.id == req.memory_id)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.user_id == req.user_id)
            .where(MemoryItem.project_id == req.project_id)
        )
        memory = self.db.scalar(memory_q)
        if not memory:
            return UserMemoryRestoreResponse(
                restored=False,
                memory_id=req.memory_id,
                status="not_found",
                reason="memory_not_found",
            )

        with scoped_lock("memory:modify", req.tenant_id, req.memory_id):
            self.db.refresh(memory)

            if memory.status != "deprecated":
                return UserMemoryRestoreResponse(
                    restored=False,
                    memory_id=memory.id,
                    version=memory.version,
                    status=memory.status,
                    reason="memory_not_deleted",
                )

            event_q = (
                select(MemoryEvent)
                .where(MemoryEvent.memory_id == memory.id)
                .where(
                    MemoryEvent.event_type.in_(["update", "overwrite", "admin_update", "user_delete", "user_restore", "feedback"])
                )
                .order_by(MemoryEvent.created_at.desc(), MemoryEvent.id.desc())
                .limit(100)
            )
            snapshot: dict | None = None
            source_event_id: int | None = None
            for event in self.db.scalars(event_q):
                delta = event.delta if isinstance(event.delta, dict) else {}
                maybe_snapshot = delta.get("before_snapshot")
                if isinstance(maybe_snapshot, dict):
                    snapshot = maybe_snapshot
                    source_event_id = event.id
                    break

            if not snapshot:
                return UserMemoryRestoreResponse(
                    restored=False,
                    memory_id=memory.id,
                    version=memory.version,
                    status=memory.status,
                    reason="no_snapshot_available",
                )

            before_restore_snapshot = self._snapshot_memory(memory)
            self._apply_snapshot(memory, snapshot)
            try:
                card = MemoryCard(
                    title=memory.title,
                    solutions=memory.solutions or "",
                    trouble_shooting=memory.trouble_shooting or "",
                    applicability=list(memory.applicability or []),
                    anti_patterns=list(memory.anti_patterns or []),
                )
                memory.embedding = self.embedding_client.embed(card_to_embedding_text(card))
                self._sync_default_embedding_for_memory(memory, memory.embedding)
            except Exception:
                pass
            memory.version += 1
            self._log_event(
                memory.id,
                "user_restore",
                {
                    "from_event_id": source_event_id,
                    "before_snapshot": before_restore_snapshot,
                    "restored_snapshot": snapshot,
                    "after_version": memory.version,
                },
                operator="user",
            )
            self.db.commit()
        self.db.refresh(memory)
        return UserMemoryRestoreResponse(
            restored=True,
            memory_id=memory.id,
            version=memory.version,
            status=memory.status,
        )

    def user_update_memory(self, req: UserMemoryUpdateRequest) -> UserMemoryUpdateResponse:
        memory_q = (
            select(MemoryItem)
            .where(MemoryItem.id == req.memory_id)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.user_id == req.user_id)
            .where(MemoryItem.project_id == req.project_id)
        )
        memory = self.db.scalar(memory_q)
        if not memory:
            raise MemoryNotFoundError()

        changed = False
        content_changed = False
        if req.title is not None:
            memory.title = req.title
            changed = True
            content_changed = True
        if req.solutions is not None:
            memory.solutions = req.solutions
            changed = True
            content_changed = True
        if req.trouble_shooting is not None:
            memory.trouble_shooting = req.trouble_shooting
            changed = True
            content_changed = True
        if req.visibility is not None:
            normalized_visibility = req.visibility.lower().strip()
            if normalized_visibility in {"private", "group"}:
                if normalized_visibility == "group":
                    _any_m = self.db.scalar(
                        select(ProjectMember.id)
                        .where(ProjectMember.tenant_id == req.tenant_id)
                        .where(ProjectMember.project_id == memory.project_id)
                    )
                    if _any_m is not None:
                        _is_m = self.db.scalar(
                            select(ProjectMember.id)
                            .where(ProjectMember.tenant_id == req.tenant_id)
                            .where(ProjectMember.project_id == memory.project_id)
                            .where(ProjectMember.user_id == req.user_id)
                        )
                        if _is_m is None:
                            normalized_visibility = "private"
                memory.visibility = normalized_visibility
                changed = True
        if req.confidence is not None:
            memory.confidence = self._clamp(req.confidence, 0.0, 1.0)
            changed = True
        if req.heat_score_override is not None:
            memory.heat_score_override = req.heat_score_override
            changed = True
        if req.new_project_id is not None and req.new_project_id != memory.project_id:
            _any_target_m = self.db.scalar(
                select(ProjectMember.id)
                .where(ProjectMember.tenant_id == req.tenant_id)
                .where(ProjectMember.project_id == req.new_project_id)
            )
            if _any_target_m is not None:
                _is_target_m = self.db.scalar(
                    select(ProjectMember.id)
                    .where(ProjectMember.tenant_id == req.tenant_id)
                    .where(ProjectMember.project_id == req.new_project_id)
                    .where(ProjectMember.user_id == req.user_id)
                )
                if _is_target_m is None:
                    raise ForbiddenError("user is not a member of the target project")
            memory.project_id = req.new_project_id
            changed = True

        if changed:
            before_snapshot = self._snapshot_memory(memory)
            if content_changed:
                card = self._memory_card_for_embedding(memory)
                embedding_text, content_hash = embedding_text_and_hash(card)
                embedding = self.embedding_client.embed(embedding_text)
                memory.embedding = embedding
                self._mark_embeddings_stale(req.tenant_id, memory.id, content_hash)
                self._upsert_embedding_record(
                    tenant_id=req.tenant_id,
                    memory_id=memory.id,
                    space_id=self._ensure_default_embedding_space().space_id,
                    embedding=embedding,
                    content_hash=content_hash,
                    status="active",
                )
            memory.version += 1
            self._log_event(memory.id, "user_update", {"before_snapshot": before_snapshot, "after_snapshot": self._snapshot_memory(memory)}, operator="user")
            self.db.commit()
            self.db.refresh(memory)

        return UserMemoryUpdateResponse(memory_id=memory.id, version=memory.version, status=memory.status, visibility=memory.visibility)

    def user_direct_create_memory(self, req: UserDirectCreateMemoryRequest) -> UserDirectCreateMemoryResponse:
        import uuid

        visibility = req.visibility.lower().strip()
        if visibility not in VALID_VISIBILITIES:
            raise InvalidRequestError(f"invalid visibility: {req.visibility}")

        if visibility == "group":
            _any_member = self.db.scalar(
                select(ProjectMember.id)
                .where(ProjectMember.tenant_id == req.tenant_id)
                .where(ProjectMember.project_id == req.project_id)
            )
            if _any_member is not None:
                _is_member = self.db.scalar(
                    select(ProjectMember.id)
                    .where(ProjectMember.tenant_id == req.tenant_id)
                    .where(ProjectMember.project_id == req.project_id)
                    .where(ProjectMember.user_id == req.user_id)
                )
                if _is_member is None:
                    visibility = "private"

        title = req.title.strip()
        if not title:
            raise InvalidRequestError("title is required")

        card = MemoryCard(
            title=title,
            solutions=req.solutions.strip(),
            trouble_shooting=req.trouble_shooting.strip(),
            confidence=self.DEFAULT_CONFIDENCE,
        )
        title_match = self._find_memory_by_title(
            tenant_id=req.tenant_id,
            user_id=req.user_id,
            project_id=req.project_id,
            title=card.title,
        )

        confirmed_existing_id = (req.confirm_existing_memory_id or "").strip() or None
        confirmed_create_new = bool(req.confirm_create_new or req.ignore_similar_conflict)

        if title_match and confirmed_existing_id and confirmed_existing_id != title_match.id:
            return UserDirectCreateMemoryResponse(
                created=False,
                status="draft",
                reason="confirmation_target_mismatch",
                action="skipped",
            )

        embedding = self.embedding_client.embed(card_to_embedding_text(card))
        qualified_matches = [
            match
            for match in self._find_similar_memories(
                tenant_id=req.tenant_id,
                user_id=req.user_id,
                project_id=req.project_id,
                embedding=embedding,
            )
            if round(match.score, self.SIMILARITY_SCORE_PRECISION) >= self.settings.similarity_threshold
        ]

        if title_match and not confirmed_existing_id:
            return UserDirectCreateMemoryResponse(
                created=False,
                status="confirmation_required",
                reason="title_conflict",
                action="confirmation_required",
                **self._build_conflict_response_fields(conflict_type="title_conflict", title_match=title_match),
            )

        if qualified_matches and not confirmed_existing_id and not confirmed_create_new:
            return UserDirectCreateMemoryResponse(
                created=False,
                status="confirmation_required",
                reason="similar_memory_detected",
                action="confirmation_required",
                **self._build_conflict_response_fields(conflict_type="similar_memory_detected", similar_matches=qualified_matches),
            )

        if confirmed_existing_id:
            memory = title_match or next((match.memory for match in qualified_matches if match.memory.id == confirmed_existing_id), None)
            if memory is None:
                return UserDirectCreateMemoryResponse(
                    created=False,
                    status="draft",
                    reason="confirmation_target_mismatch",
                    action="skipped",
                )

            before_snapshot = self._snapshot_memory(memory)
            memory.title = card.title
            memory.solutions = card.solutions
            memory.trouble_shooting = card.trouble_shooting
            memory.visibility = visibility
            memory.embedding = embedding
            memory.status = "active"
            memory.rating = int(round((memory.rating + self.DEFAULT_USER_RATING) / 2))
            conflict_type = "title_conflict" if title_match and memory.id == title_match.id else "similar_memory_detected"
            memory.confidence = self._blend_confidence(card.confidence, self.DEFAULT_USER_RATING, base=memory.confidence)
            memory.version += 1
            self._sync_default_embedding_for_memory(memory, embedding)
            self._log_event(
                memory.id,
                "overwrite" if conflict_type == "title_conflict" else "update",
                {
                    "before_snapshot": before_snapshot,
                    "after_snapshot": self._snapshot_memory(memory),
                    "source": "user_direct_create",
                    "confirmed": True,
                    "conflict_type": conflict_type,
                },
                operator="user",
            )
            self.db.commit()
            self.db.refresh(memory)
            return UserDirectCreateMemoryResponse(
                created=True,
                memory_id=memory.id,
                status="updated",
                reason=conflict_type,
                action="confirmed_update",
            )

        memory_id = str(uuid.uuid4())
        memory = MemoryItem(
            id=memory_id,
            tenant_id=req.tenant_id,
            user_id=req.user_id,
            project_id=req.project_id,
            scenario_key=memory_id,
            title=card.title,
            solutions=card.solutions,
            trouble_shooting=card.trouble_shooting,
            visibility=visibility,
            status="active",
            rating=self.DEFAULT_USER_RATING,
            confidence=card.confidence,
            version=1,
            embedding=embedding,
            applicability=[],
            anti_patterns=[],
        )
        self.db.add(memory)
        self.db.flush()
        self._sync_default_embedding_for_memory(memory, embedding)
        self._log_event(
            memory.id,
            "create",
            {
                "source": "user_direct_create",
                "visibility": visibility,
                "confirmed": bool(qualified_matches),
                "conflict_type": "similar_memory_detected" if qualified_matches else None,
            },
            operator="user",
        )
        self.db.commit()
        return UserDirectCreateMemoryResponse(
            created=True,
            memory_id=memory_id,
            status="created",
            action="confirmed_create" if qualified_matches else "created",
            reason="similar_memory_detected" if qualified_matches else None,
        )

    def stats(self, req: StatsRequest) -> StatsResponse:
        mem_filters = [MemoryItem.tenant_id == req.tenant_id]
        draft_filters = [MemoryDraft.tenant_id == req.tenant_id]
        share_filters = [MemoryShare.tenant_id == req.tenant_id]

        if req.user_id:
            mem_filters.append(MemoryItem.user_id == req.user_id)
            draft_filters.append(MemoryDraft.user_id == req.user_id)
            share_filters.append(
                or_(
                    MemoryShare.from_user_id == req.user_id,
                    MemoryShare.to_user_id == req.user_id,
                )
            )

        if req.project_id:
            mem_filters.append(MemoryItem.project_id == req.project_id)
            draft_filters.append(MemoryDraft.project_id == req.project_id)

        total_memories = self.db.execute(
            select(func.count()).select_from(MemoryItem).where(*mem_filters)
        ).scalar_one()
        active_memories = self.db.execute(
            select(func.count())
            .select_from(MemoryItem)
            .where(*mem_filters)
            .where(MemoryItem.status == "active")
        ).scalar_one()
        deprecated_memories = self.db.execute(
            select(func.count())
            .select_from(MemoryItem)
            .where(*mem_filters)
            .where(MemoryItem.status == "deprecated")
        ).scalar_one()
        private_memories = self.db.execute(
            select(func.count())
            .select_from(MemoryItem)
            .where(*mem_filters)
            .where(MemoryItem.visibility == "private")
        ).scalar_one()
        group_memories = self.db.execute(
            select(func.count())
            .select_from(MemoryItem)
            .where(*mem_filters)
            .where(MemoryItem.visibility == "group")
        ).scalar_one()
        shared_memories = self.db.execute(
            select(func.count())
            .select_from(MemoryItem)
            .where(*mem_filters)
            .where(MemoryItem.source_memory_id.is_not(None))
        ).scalar_one()
        total_drafts = self.db.execute(
            select(func.count()).select_from(MemoryDraft).where(*draft_filters)
        ).scalar_one()
        total_shares = self.db.execute(
            select(func.count()).select_from(MemoryShare).where(*share_filters)
        ).scalar_one()
        accepted_shares = self.db.execute(
            select(func.count())
            .select_from(MemoryShare)
            .where(*share_filters)
            .where(MemoryShare.status == "accepted")
        ).scalar_one()

        project_ids_q = union_all(
            select(MemoryItem.project_id).where(*mem_filters).where(MemoryItem.project_id.is_not(None)),
            select(MemoryDraft.project_id).where(*draft_filters).where(MemoryDraft.project_id.is_not(None)),
        ).subquery()
        total_projects = self.db.execute(
            select(func.count(func.distinct(project_ids_q.c.project_id)))
        ).scalar_one()

        project_members_q = (
            select(MemoryItem.project_id, MemoryItem.user_id)
            .where(*mem_filters)
            .where(MemoryItem.project_id.is_not(None))
            .where(MemoryItem.user_id.is_not(None))
            .distinct()
            .subquery()
        )
        total_project_members = self.db.execute(
            select(func.count()).select_from(project_members_q)
        ).scalar_one()

        avg_rating = self.db.execute(
            select(func.avg(MemoryItem.rating)).where(*mem_filters)
        ).scalar_one()
        avg_confidence = self.db.execute(
            select(func.avg(MemoryItem.confidence)).where(*mem_filters)
        ).scalar_one()

        return StatsResponse(
            total_memories=total_memories,
            active_memories=active_memories,
            deprecated_memories=deprecated_memories,
            private_memories=private_memories,
            group_memories=group_memories,
            shared_memories=shared_memories,
            total_drafts=total_drafts,
            total_projects=total_projects,
            total_project_members=total_project_members,
            total_shares=total_shares,
            accepted_shares=accepted_shares,
            avg_rating=round(float(avg_rating), 4) if avg_rating is not None else 0.0,
            avg_confidence=round(float(avg_confidence), 4) if avg_confidence is not None else 0.0,
        )

    def list_user_memories(self, req: UserMemoryListRequest) -> UserMemoryListResponse:
        candidate_req = RetrieveMemoryRequest(
            tenant_id=req.tenant_id,
            user_id=req.user_id,
            project_id=req.project_id,
            query="",
            top_k=50,
            project_ids=req.project_ids,
            include_group_memories=req.include_group_memories,
            include_shared_memories=req.include_shared_memories,
        )
        candidates = self._candidate_memories(candidate_req)
        selected_by_memory_id: dict[str, CandidateMemory] = {}
        for candidate in candidates.values():
            memory_id = candidate.memory.id
            existing = selected_by_memory_id.get(memory_id)
            if not existing:
                selected_by_memory_id[memory_id] = candidate
                continue

            # Prefer own-writeable view > explicit shared view > plain group readonly view.
            if not candidate.read_only and existing.read_only:
                selected_by_memory_id[memory_id] = candidate
                continue
            if candidate.from_share_id and not existing.from_share_id:
                selected_by_memory_id[memory_id] = candidate

        memories = [candidate.memory for candidate in selected_by_memory_id.values()]
        if req.include_deprecated:
            deprecated_q = (
                select(MemoryItem)
                .where(MemoryItem.tenant_id == req.tenant_id)
                .where(MemoryItem.user_id == req.user_id)
                .where(MemoryItem.project_id == req.project_id)
                .where(MemoryItem.status == "deprecated")
            )
            for memory in self.db.scalars(deprecated_q):
                if memory.id not in selected_by_memory_id:
                    selected_by_memory_id[memory.id] = CandidateMemory(memory=memory, read_only=False, from_share_id=None)
            memories = [candidate.memory for candidate in selected_by_memory_id.values()]
        metrics = self._memory_metrics(memories, candidate_meta=selected_by_memory_id)
        items = sorted(metrics, key=lambda item: (item.heat_score, item.update_frequency_per_30d), reverse=True)
        return UserMemoryListResponse(items=items)

    def get_visible_memory(
        self,
        *,
        tenant_id: str,
        user_id: str,
        memory_id: str,
        project_ids: list[str],
        include_group_memories: bool = True,
        include_shared_memories: bool = True,
    ) -> CandidateMemory | None:
        selected: CandidateMemory | None = None
        for primary_project_id in project_ids:
            candidate_req = RetrieveMemoryRequest(
                tenant_id=tenant_id,
                user_id=user_id,
                project_id=primary_project_id,
                query="",
                top_k=1,
                project_ids=[],
                include_group_memories=include_group_memories,
                include_shared_memories=include_shared_memories,
            )
            candidates = self._candidate_memories(candidate_req)
            for candidate in candidates.values():
                if candidate.memory.id != memory_id:
                    continue
                if selected is None:
                    selected = candidate
                    continue
                if not candidate.read_only and selected.read_only:
                    selected = candidate
                    continue
                if candidate.from_share_id and not selected.from_share_id:
                    selected = candidate
        return selected

    def inspect_memory_conflict(
        self,
        *,
        tenant_id: str,
        user_id: str,
        project_id: str,
        title: str,
        solutions: str,
        trouble_shooting: str,
    ) -> dict[str, object] | None:
        title_match = self._find_memory_by_title(
            tenant_id=tenant_id,
            user_id=user_id,
            project_id=project_id,
            title=title,
        )
        if title_match:
            return {
                "type": "title_conflict",
                "memory": self._conflict_item_payload(title_match),
                "memories": [self._conflict_item_payload(title_match)],
            }

        card = memory_card_from_fields(
            title=title,
            solutions=solutions,
            trouble_shooting=trouble_shooting,
            applicability=[],
            anti_patterns=[],
            confidence=self.DEFAULT_CONFIDENCE,
        )
        embedding_text = card_to_embedding_text(card)
        embedding = self.embedding_client.embed(embedding_text)
        matches = self._find_similar_memories(
            tenant_id=tenant_id,
            user_id=user_id,
            project_id=project_id,
            embedding=embedding,
        )
        qualified = [
            match
            for match in matches
            if round(match.score, self.SIMILARITY_SCORE_PRECISION) >= self.settings.similarity_threshold
        ]
        if qualified:
            return {
                "type": "similar_memory_detected",
                "memory": self._conflict_item_payload(qualified[0].memory, qualified[0].score),
                "memories": [self._conflict_item_payload(match.memory, match.score) for match in qualified],
            }
        return None

    def list_admin_memories(self, req: AdminMemoryListRequest) -> AdminMemoryListResponse:
        q = select(MemoryItem).where(MemoryItem.tenant_id == req.tenant_id)
        if req.user_id:
            q = q.where(MemoryItem.user_id == req.user_id)
        if req.project_id:
            q = q.where(MemoryItem.project_id == req.project_id)
        if req.status:
            if req.status not in VALID_STATUSES:
                raise InvalidRequestError(
                    f"invalid status filter '{req.status}'; must be one of {sorted(VALID_STATUSES)}"
                )
            q = q.where(MemoryItem.status == req.status)
        if req.visibility:
            normalized_vis = req.visibility.lower().strip()
            if normalized_vis not in VALID_VISIBILITIES:
                raise InvalidRequestError(
                    f"invalid visibility filter '{req.visibility}'; must be one of {sorted(VALID_VISIBILITIES)}"
                )
            q = q.where(MemoryItem.visibility == normalized_vis)

        memories = list(self.db.scalars(q.limit(req.limit)))
        metrics = self._memory_metrics(memories)
        items = sorted(metrics, key=lambda item: (item.heat_score, item.updated_at.timestamp()), reverse=True)
        return AdminMemoryListResponse(items=items)

    def admin_update_memory(self, req: AdminMemoryUpdateRequest) -> AdminMemoryUpdateResponse:
        q = (
            select(MemoryItem)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.id == req.memory_id)
        )
        memory = self.db.scalar(q)
        if not memory:
            raise MemoryNotFoundError()

        before_snapshot = self._snapshot_memory(memory)
        changed = False
        content_changed = False
        if req.title is not None:
            memory.title = req.title
            changed = True
            content_changed = True
        if req.solutions is not None:
            memory.solutions = req.solutions
            changed = True
            content_changed = True
        if req.trouble_shooting is not None:
            memory.trouble_shooting = req.trouble_shooting
            changed = True
            content_changed = True
        if req.applicability is not None:
            memory.applicability = req.applicability
            changed = True
            content_changed = True
        if req.anti_patterns is not None:
            memory.anti_patterns = req.anti_patterns
            changed = True
            content_changed = True
        if req.status is not None:
            if req.status not in VALID_STATUSES:
                raise InvalidRequestError(f"invalid status '{req.status}'; must be one of {sorted(VALID_STATUSES)}")
            memory.status = req.status
            changed = True
        if req.visibility is not None:
            normalized_visibility = req.visibility.lower().strip()
            if normalized_visibility not in VALID_VISIBILITIES:
                raise InvalidRequestError(
                    f"invalid visibility '{req.visibility}'; must be one of {sorted(VALID_VISIBILITIES)}"
                )
            memory.visibility = normalized_visibility
            changed = True
        if req.confidence is not None:
            memory.confidence = self._clamp(req.confidence, 0.0, 1.0)
            changed = True
        if req.heat_score_override is not None:
            memory.heat_score_override = req.heat_score_override
            changed = True

        if changed:
            if content_changed:
                card = self._memory_card_for_embedding(memory)
                embedding_text, content_hash = embedding_text_and_hash(card)
                embedding = self.embedding_client.embed(embedding_text)
                memory.embedding = embedding
                self._mark_embeddings_stale(req.tenant_id, memory.id, content_hash)
                self._upsert_embedding_record(
                    tenant_id=req.tenant_id,
                    memory_id=memory.id,
                    space_id=self._ensure_default_embedding_space().space_id,
                    embedding=embedding,
                    content_hash=content_hash,
                    status="active",
                )
            memory.version += 1
            changed_fields = {
                key: value
                for key, value in req.model_dump(mode="json").items()
                if value is not None and key not in {"tenant_id", "memory_id"}
            }
            if req.visibility is not None:
                changed_fields["visibility"] = memory.visibility
            self._log_event(
                memory.id,
                "admin_update",
                {"before_snapshot": before_snapshot, "changed_fields": changed_fields},
                operator="admin",
            )
            self.db.commit()
            self.db.refresh(memory)

        return AdminMemoryUpdateResponse(
            memory_id=memory.id,
            version=memory.version,
            status=memory.status,
            visibility=memory.visibility,
        )

    def list_embedding_spaces(self, req: AdminEmbeddingSpaceListRequest) -> AdminEmbeddingSpaceListResponse:
        self._ensure_default_embedding_space()
        spaces = list(self.db.scalars(select(EmbeddingSpace).order_by(EmbeddingSpace.space_id)))
        return AdminEmbeddingSpaceListResponse(items=[self._embedding_space_record(space) for space in spaces])

    def _resolve_embedding_space(self, tenant_id: str, space_id: str | None) -> EmbeddingSpace:
        if not space_id:
            return self._ensure_default_embedding_space()
        space = self.db.scalar(select(EmbeddingSpace).where(EmbeddingSpace.space_id == space_id))
        if not space:
            raise InvalidRequestError(f"embedding space '{space_id}' not found")
        return space

    def _list_embedding_target_memories(
        self,
        *,
        tenant_id: str,
        memory_ids: list[str],
        user_id: str | None,
        project_id: str | None,
        status: str | None,
        visibility: str | None,
        limit: int,
    ) -> list[MemoryItem]:
        q = select(MemoryItem).where(MemoryItem.tenant_id == tenant_id)
        if memory_ids:
            q = q.where(MemoryItem.id.in_(memory_ids))
        if user_id:
            q = q.where(MemoryItem.user_id == user_id)
        if project_id:
            q = q.where(MemoryItem.project_id == project_id)
        if status:
            q = q.where(MemoryItem.status == status)
        if visibility:
            q = q.where(MemoryItem.visibility == visibility)
        return list(self.db.scalars(q.limit(limit)))

    def _build_embedding_rebuild_items(
        self,
        memories: list[MemoryItem],
        *,
        space: EmbeddingSpace,
        force: bool,
    ) -> list[AdminEmbeddingRebuildItem]:
        items: list[AdminEmbeddingRebuildItem] = []
        for memory in memories:
            content_hash = embedding_text_and_hash(self._memory_card_for_embedding(memory))[1]
            existing = self._active_embedding_record(memory.tenant_id, memory.id, space.space_id)
            if force:
                action = "rebuild"
                reason = "force_requested"
            elif existing and existing.content_hash == content_hash:
                action = "skip"
                reason = "same_hash_active_exists"
            elif existing:
                action = "rebuild"
                reason = "content_changed_since_last_embedding"
            else:
                action = "rebuild"
                reason = "embedding_missing_for_space"
            items.append(
                AdminEmbeddingRebuildItem(
                    memory_id=memory.id,
                    title=memory.title,
                    project_id=memory.project_id,
                    user_id=memory.user_id,
                    action=action,
                    reason=reason,
                    space_id=space.space_id,
                    content_hash=content_hash,
                )
            )
        return items

    def preview_embedding_rebuild(self, req: AdminEmbeddingRebuildPreviewRequest) -> AdminEmbeddingRebuildPreviewResponse:
        space = self._resolve_embedding_space(req.tenant_id, req.space_id)
        memories = self._list_embedding_target_memories(
            tenant_id=req.tenant_id,
            memory_ids=req.memory_ids,
            user_id=req.user_id,
            project_id=req.project_id,
            status=req.status,
            visibility=req.visibility,
            limit=req.limit,
        )
        items = self._build_embedding_rebuild_items(memories, space=space, force=req.force)
        rebuild_count = len([item for item in items if item.action == "rebuild"])
        skipped_count = len(items) - rebuild_count
        return AdminEmbeddingRebuildPreviewResponse(
            space=self._embedding_space_record(space),
            total=len(items),
            rebuild_count=rebuild_count,
            skipped_count=skipped_count,
            force=req.force,
            items=items,
        )

    def rebuild_embeddings(self, req: AdminEmbeddingRebuildRequest) -> AdminEmbeddingRebuildResponse:
        preview = self.preview_embedding_rebuild(
            AdminEmbeddingRebuildPreviewRequest(
                tenant_id=req.tenant_id,
                memory_ids=req.memory_ids,
                user_id=req.user_id,
                project_id=req.project_id,
                status=req.status,
                visibility=req.visibility,
                space_id=req.space_id,
                force=req.force,
                limit=req.limit,
            )
        )
        rebuilt_count = 0
        failed_count = 0
        final_items: list[AdminEmbeddingRebuildItem] = []
        memories = {
            memory.id: memory
            for memory in self._list_embedding_target_memories(
                tenant_id=req.tenant_id,
                memory_ids=req.memory_ids,
                user_id=req.user_id,
                project_id=req.project_id,
                status=req.status,
                visibility=req.visibility,
                limit=req.limit,
            )
        }
        for item in preview.items:
            if item.action != "rebuild":
                final_items.append(item)
                continue
            memory = memories.get(item.memory_id)
            if not memory:
                final_items.append(item.model_copy(update={"action": "failed", "reason": "memory_not_found"}))
                failed_count += 1
                continue
            try:
                embedding_text = card_to_embedding_text(self._memory_card_for_embedding(memory))
                embedding = self.embedding_client.embed(embedding_text)
                self._mark_embeddings_stale(memory.tenant_id, memory.id, item.content_hash)
                self._upsert_embedding_record(
                    tenant_id=memory.tenant_id,
                    memory_id=memory.id,
                    space_id=preview.space.space_id,
                    embedding=embedding,
                    content_hash=item.content_hash,
                    status="active",
                )
                if preview.space.space_id == self._default_space_id():
                    memory.embedding = embedding
                self._log_event(
                    memory.id,
                    "embedding_rebuild",
                    {"space_id": preview.space.space_id, "force": req.force, "content_hash": item.content_hash},
                    operator="admin",
                )
                rebuilt_count += 1
                final_items.append(item.model_copy(update={"reason": "rebuilt"}))
            except Exception as exc:
                self._upsert_embedding_record(
                    tenant_id=memory.tenant_id,
                    memory_id=memory.id,
                    space_id=preview.space.space_id,
                    embedding=None,
                    content_hash=item.content_hash,
                    status="failed",
                    generation_error=str(exc),
                )
                failed_count += 1
                final_items.append(item.model_copy(update={"action": "failed", "reason": str(exc)}))
        self.db.commit()
        return AdminEmbeddingRebuildResponse(
            space=preview.space,
            total=len(final_items),
            rebuilt_count=rebuilt_count,
            skipped_count=len([item for item in final_items if item.action == "skip"]),
            failed_count=failed_count,
            force=req.force,
            items=final_items,
        )

    def admin_delete_user(self, req: "AdminDeleteUserRequest") -> "AdminDeleteUserResponse":
        sessions = list(
            self.db.scalars(
                select(UserSession)
                .where(UserSession.tenant_id == req.tenant_id)
                .where(UserSession.user_id == req.user_id)
            )
        )
        for session in sessions:
            self.db.delete(session)

        accounts = list(
            self.db.scalars(
                select(UserAccount)
                .where(UserAccount.tenant_id == req.tenant_id)
                .where(UserAccount.user_id == req.user_id)
            )
        )
        if not accounts:
            return AdminDeleteUserResponse(
                deleted=False,
                user_id=req.user_id,
                status="not_found",
                reason="user account not found",
            )

        for account in accounts:
            self.db.delete(account)

        self.db.commit()
        return AdminDeleteUserResponse(deleted=True, user_id=req.user_id, status="deleted")

    def admin_delete_project(self, req: "AdminDeleteProjectRequest") -> "AdminDeleteProjectResponse":
        members = list(
            self.db.scalars(
                select(ProjectMember)
                .where(ProjectMember.tenant_id == req.tenant_id)
                .where(ProjectMember.project_id == req.project_id)
            )
        )
        if not members:
            return AdminDeleteProjectResponse(
                deleted=False,
                project_id=req.project_id,
                status="not_found",
                reason="project not found",
            )

        for member in members:
            self.db.delete(member)

        configs = list(
            self.db.scalars(
                select(ProjectConfig)
                .where(ProjectConfig.tenant_id == req.tenant_id)
                .where(ProjectConfig.project_id == req.project_id)
            )
        )
        for config in configs:
            self.db.delete(config)

        join_requests = list(
            self.db.scalars(
                select(ProjectJoinRequest)
                .where(ProjectJoinRequest.tenant_id == req.tenant_id)
                .where(ProjectJoinRequest.project_id == req.project_id)
            )
        )
        for join_request in join_requests:
            self.db.delete(join_request)

        group_memories = list(
            self.db.scalars(
                select(MemoryItem)
                .where(MemoryItem.tenant_id == req.tenant_id)
                .where(MemoryItem.project_id == req.project_id)
                .where(MemoryItem.visibility == "group")
            )
        )
        for memory in group_memories:
            memory.visibility = "private"

        self.db.commit()
        return AdminDeleteProjectResponse(deleted=True, project_id=req.project_id, status="deleted")

    def list_shares(self, req: ShareListRequest) -> ShareListResponse:
        q = select(MemoryShare).where(MemoryShare.tenant_id == req.tenant_id)
        if req.user_id:
            predicates = [
                MemoryShare.from_user_id == req.user_id,
                MemoryShare.to_user_id == req.user_id,
                MemoryShare.accepted_by_user_id == req.user_id,
            ]
            if req.project_id:
                predicates.append(MemoryShare.to_project_id == req.project_id)
            q = q.where(or_(*predicates))
        if req.status:
            q = q.where(MemoryShare.status == req.status)

        shares = list(self.db.scalars(q.limit(req.limit)))
        accepted_source_keys: set[tuple[str, str]] = set()
        dismissed_source_keys: set[tuple[str, str]] = set()
        if req.user_id:
            accepted_source_keys = self._accepted_source_keys_for_user(req.tenant_id, req.user_id)
            dismissed_source_keys = self._dismissed_source_keys_for_user(req.tenant_id, req.user_id)

        memory_ids = sorted({share.memory_id for share in shares})
        memory_map: dict[str, MemoryItem] = {}
        if memory_ids:
            mem_q = select(MemoryItem).where(MemoryItem.id.in_(memory_ids)).where(MemoryItem.tenant_id == req.tenant_id)
            memory_map = {memory.id: memory for memory in self.db.scalars(mem_q)}

        items = []
        for share in shares:
            memory = memory_map.get(share.memory_id)
            # When one user accepts a readonly share into private memory, hide consumed incoming item for that user.
            if req.user_id and req.project_id:
                is_incoming = share.to_user_id == req.user_id or share.to_project_id == req.project_id
                consumed_by_self = share.accepted_by_user_id == req.user_id and share.status == "accepted"
                if (
                    not consumed_by_self
                    and share.to_project_id
                    and not share.to_user_id
                    and (share.memory_id, share.from_user_id) in accepted_source_keys
                ):
                    consumed_by_self = True
                dismissed_by_self = share.to_project_id and not share.to_user_id and (share.memory_id, share.from_user_id) in dismissed_source_keys
                if is_incoming and (consumed_by_self or dismissed_by_self):
                    continue
            items.append(
                ShareRecord(
                    share_id=share.id,
                    memory_id=share.memory_id,
                    title=memory.title if memory else None,
                    from_user_id=share.from_user_id,
                    to_user_id=share.to_user_id,
                    to_project_id=share.to_project_id,
                    mode=share.mode,
                    status=share.status,
                    accepted_by_user_id=share.accepted_by_user_id,
                    accepted_memory_id=share.accepted_memory_id,
                    created_at=share.created_at,
                )
            )
        return ShareListResponse(items=items)

    def user_insights(self, req: UserInsightsRequest) -> UserInsightsResponse:
        memory_list = self.list_user_memories(
            UserMemoryListRequest(
                tenant_id=req.tenant_id,
                user_id=req.user_id,
                project_id=req.project_id,
                project_ids=req.project_ids,
                include_group_memories=req.include_group_memories,
                include_shared_memories=req.include_shared_memories,
            )
        )
        items = sorted(memory_list.items, key=lambda item: (item.heat_score, item.update_frequency_per_30d), reverse=True)[: req.top_n]
        return UserInsightsResponse(generated_at=datetime.now(timezone.utc), items=items)

    def user_bootstrap(self, req: UserBootstrapRequest) -> UserBootstrapResponse:
        mem_project_q = (
            select(MemoryItem.project_id)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.user_id == req.user_id)
        )
        draft_project_q = (
            select(MemoryDraft.project_id)
            .where(MemoryDraft.tenant_id == req.tenant_id)
            .where(MemoryDraft.user_id == req.user_id)
        )
        member_q = (
            select(ProjectMember.project_id, ProjectMember.role)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.user_id == req.user_id)
        )
        project_roles: dict[str, str] = {row[0]: row[1] for row in self.db.execute(member_q)}
        project_ids = sorted({*self.db.scalars(mem_project_q), *self.db.scalars(draft_project_q), *project_roles.keys()})
        if not project_ids:
            project_ids = [req.preferred_project_id or "p1"]
        elif req.preferred_project_id and req.preferred_project_id not in project_ids:
            project_ids.insert(0, req.preferred_project_id)

        selected_project_id = req.preferred_project_id or project_ids[0]

        tenant_memory_user_q = (
            select(MemoryItem.user_id)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .distinct()
        )
        share_count_q = (
            select(MemoryShare.id)
            .where(MemoryShare.tenant_id == req.tenant_id)
            .where(MemoryShare.status == "active")
            .where(
                or_(
                    MemoryShare.to_user_id == req.user_id,
                    MemoryShare.to_project_id.in_(project_ids) if project_ids else false(),
                )
            )
        )
        memory_count = self.db.execute(
            select(func.count())
            .select_from(MemoryItem)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.user_id == req.user_id)
        ).scalar_one()
        share_sq = share_count_q.subquery()
        incoming_share_count = self.db.execute(select(func.count()).select_from(share_sq)).scalar_one()
        user_options = sorted(
            {
                req.user_id,
                *[uid for uid in self.db.scalars(tenant_memory_user_q) if uid],
            }
        )

        pending_join_requests: dict[str, int] = {}
        admin_projects = [pid for pid, role in project_roles.items() if role == "admin"]
        for pid in admin_projects:
            count = self.db.execute(
                select(func.count()).select_from(ProjectJoinRequest)
                .where(ProjectJoinRequest.tenant_id == req.tenant_id)
                .where(ProjectJoinRequest.project_id == pid)
                .where(ProjectJoinRequest.status == "pending")
            ).scalar_one()
            if count > 0:
                pending_join_requests[pid] = count

        return UserBootstrapResponse(
            verified=True,
            tenant_id=req.tenant_id,
            user_id=req.user_id,
            selected_project_id=selected_project_id,
            project_ids=project_ids,
            user_options=user_options,
            memory_count=memory_count,
            incoming_share_count=incoming_share_count,
            project_roles=project_roles,
            pending_join_requests=pending_join_requests,
        )

    def create_project(self, req: ProjectCreateRequest) -> ProjectCreateResponse:
        any_member = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
        )
        any_memory = self.db.scalar(
            select(MemoryItem.id)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.project_id == req.project_id)
        )
        any_config = self.db.scalar(
            select(ProjectConfig)
            .where(ProjectConfig.tenant_id == req.tenant_id)
            .where(ProjectConfig.project_id == req.project_id)
        )
        project_exists = any_member or any_memory or any_config
        if project_exists:
            my_member = self.db.scalar(
                select(ProjectMember)
                .where(ProjectMember.tenant_id == req.tenant_id)
                .where(ProjectMember.project_id == req.project_id)
                .where(ProjectMember.user_id == req.user_id)
            )
            if my_member:
                return ProjectCreateResponse(
                    created=False,
                    project_id=req.project_id,
                    role=my_member.role,
                    reason="already a member",
                )
            return ProjectCreateResponse(
                created=False,
                project_id=req.project_id,
                role="",
                reason="project already exists",
            )

        member = ProjectMember(
            tenant_id=req.tenant_id,
            project_id=req.project_id,
            user_id=req.user_id,
            role="admin",
        )
        self.db.add(member)
        existing_config = self.db.scalar(
            select(ProjectConfig)
            .where(ProjectConfig.project_id == req.project_id)
            .where(ProjectConfig.tenant_id == req.tenant_id)
        )
        if not existing_config:
            config = ProjectConfig(
                tenant_id=req.tenant_id,
                project_id=req.project_id,
                join_mode="apply",
                created_by=req.user_id,
            )
            self.db.add(config)
        self.db.commit()
        return ProjectCreateResponse(created=True, project_id=req.project_id, role="admin")

    def get_project_settings(self, req: ProjectSettingsGetRequest) -> ProjectSettingsGetResponse:
        config = self.db.scalar(
            select(ProjectConfig)
            .where(ProjectConfig.project_id == req.project_id)
            .where(ProjectConfig.tenant_id == req.tenant_id)
        )
        join_mode = config.join_mode if config else "apply"
        created_by = config.created_by if config else None
        pending_request_count = 0
        requester = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.user_id)
        )
        if requester and requester.role == "admin":
            pending_request_count = self.db.execute(
                select(func.count()).select_from(ProjectJoinRequest)
                .where(ProjectJoinRequest.tenant_id == req.tenant_id)
                .where(ProjectJoinRequest.project_id == req.project_id)
                .where(ProjectJoinRequest.status == "pending")
            ).scalar_one()
        return ProjectSettingsGetResponse(
            project_id=req.project_id,
            join_mode=join_mode,
            created_by=created_by,
            pending_request_count=pending_request_count,
        )

    def update_project_settings(self, req: ProjectSettingsUpdateRequest) -> ProjectSettingsUpdateResponse:
        requester = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.requester_user_id)
        )
        if not requester or requester.role != "admin":
            raise ForbiddenError("only project admin can update settings")
        if req.join_mode not in {"open", "apply"}:
            raise InvalidRequestError("join_mode must be 'open' or 'apply'")
        config = self.db.scalar(
            select(ProjectConfig)
            .where(ProjectConfig.project_id == req.project_id)
            .where(ProjectConfig.tenant_id == req.tenant_id)
        )
        if config:
            config.join_mode = req.join_mode
        else:
            config = ProjectConfig(
                tenant_id=req.tenant_id,
                project_id=req.project_id,
                join_mode=req.join_mode,
                created_by=req.requester_user_id,
            )
            self.db.add(config)
        self.db.commit()
        return ProjectSettingsUpdateResponse(project_id=req.project_id, join_mode=req.join_mode, status="updated")

    def request_join_project(self, req: ProjectJoinRequestCreate) -> ProjectJoinRequestResponse:
        existing_member = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.user_id)
        )
        if existing_member:
            return ProjectJoinRequestResponse(
                project_id=req.project_id,
                user_id=req.user_id,
                status="already_member",
            )
        project_exists = self.db.scalar(
            select(ProjectMember.id)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
        )
        if not project_exists:
            return ProjectJoinRequestResponse(
                project_id=req.project_id,
                user_id=req.user_id,
                status="error",
                reason="project not found",
            )
        config = self.db.scalar(
            select(ProjectConfig)
            .where(ProjectConfig.project_id == req.project_id)
            .where(ProjectConfig.tenant_id == req.tenant_id)
        )
        join_mode = config.join_mode if config else "apply"
        if join_mode == "open":
            member = ProjectMember(
                tenant_id=req.tenant_id,
                project_id=req.project_id,
                user_id=req.user_id,
                role="member",
            )
            self.db.add(member)
            self.db.commit()
            return ProjectJoinRequestResponse(
                project_id=req.project_id,
                user_id=req.user_id,
                status="auto_approved",
            )
        existing_request = self.db.scalar(
            select(ProjectJoinRequest)
            .where(ProjectJoinRequest.tenant_id == req.tenant_id)
            .where(ProjectJoinRequest.project_id == req.project_id)
            .where(ProjectJoinRequest.user_id == req.user_id)
            .where(ProjectJoinRequest.status == "pending")
        )
        if existing_request:
            return ProjectJoinRequestResponse(
                request_id=existing_request.id,
                project_id=req.project_id,
                user_id=req.user_id,
                status="pending",
                reason="already_requested",
            )
        join_request = ProjectJoinRequest(
            tenant_id=req.tenant_id,
            project_id=req.project_id,
            user_id=req.user_id,
            message=req.message,
            status="pending",
        )
        self.db.add(join_request)
        self.db.commit()
        return ProjectJoinRequestResponse(
            request_id=join_request.id,
            project_id=req.project_id,
            user_id=req.user_id,
            status="pending",
        )

    def list_join_requests(self, req: ProjectJoinListRequest) -> ProjectJoinListResponse:
        requester = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.requester_user_id)
        )
        if not requester or requester.role != "admin":
            raise ForbiddenError("only project admin can list join requests")
        q = (
            select(ProjectJoinRequest)
            .where(ProjectJoinRequest.tenant_id == req.tenant_id)
            .where(ProjectJoinRequest.project_id == req.project_id)
        )
        if req.status is not None:
            q = q.where(ProjectJoinRequest.status == req.status)
        q = q.order_by(ProjectJoinRequest.created_at.desc())
        records = list(self.db.scalars(q))
        return ProjectJoinListResponse(
            items=[
                ProjectJoinRequestRecord(
                    request_id=r.id,
                    project_id=r.project_id,
                    user_id=r.user_id,
                    status=r.status,
                    message=r.message,
                    created_at=r.created_at,
                )
                for r in records
            ]
        )

    def review_join_request(self, req: ProjectJoinReviewRequest) -> ProjectJoinReviewResponse:
        requester = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.requester_user_id)
        )
        if not requester or requester.role != "admin":
            raise ForbiddenError("only project admin can review join requests")
        join_request = self.db.scalar(
            select(ProjectJoinRequest)
            .where(ProjectJoinRequest.id == req.request_id)
            .where(ProjectJoinRequest.tenant_id == req.tenant_id)
            .where(ProjectJoinRequest.project_id == req.project_id)
        )
        if not join_request:
            raise InvalidRequestError("join request not found")
        if join_request.status != "pending":
            return ProjectJoinReviewResponse(
                request_id=req.request_id,
                action=req.action,
                status=join_request.status,
                reason="already_reviewed",
            )
        if req.action == "approve":
            existing_member = self.db.scalar(
                select(ProjectMember)
                .where(ProjectMember.tenant_id == req.tenant_id)
                .where(ProjectMember.project_id == req.project_id)
                .where(ProjectMember.user_id == join_request.user_id)
            )
            if not existing_member:
                member = ProjectMember(
                    tenant_id=req.tenant_id,
                    project_id=req.project_id,
                    user_id=join_request.user_id,
                    role="member",
                )
                self.db.add(member)
            join_request.status = "approved"
            join_request.reviewed_by = req.requester_user_id
        elif req.action == "reject":
            join_request.status = "rejected"
            join_request.reviewed_by = req.requester_user_id
        else:
            raise InvalidRequestError("action must be 'approve' or 'reject'")
        self.db.commit()
        return ProjectJoinReviewResponse(
            request_id=req.request_id,
            action=req.action,
            status=join_request.status,
        )

    def add_project_member(self, req: ProjectMemberAddRequest) -> ProjectMemberAddResponse:
        requester = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.requester_user_id)
        )
        if not requester or requester.role != "admin":
            raise ForbiddenError("only project admin can add members")
        valid_roles = {"member", "admin"}
        if req.role not in valid_roles:
            raise InvalidRequestError(f"role must be one of {sorted(valid_roles)}")
        if req.user_id == req.requester_user_id:
            raise InvalidRequestError("admin cannot change their own role; ask another admin")
        existing = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.user_id)
        )
        if existing:
            existing.role = req.role
            self.db.commit()
            return ProjectMemberAddResponse(added=True, project_id=req.project_id, user_id=req.user_id, role=req.role)
        member = ProjectMember(
            tenant_id=req.tenant_id,
            project_id=req.project_id,
            user_id=req.user_id,
            role=req.role,
        )
        self.db.add(member)
        self.db.commit()
        return ProjectMemberAddResponse(added=True, project_id=req.project_id, user_id=req.user_id, role=req.role)

    def list_project_members(self, req: ProjectMemberListRequest) -> ProjectMemberListResponse:
        requester = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.requester_user_id)
        )
        if not requester:
            raise ForbiddenError("only project members can view member list")
        members_q = (
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .order_by(ProjectMember.joined_at)
        )
        members = list(self.db.scalars(members_q))
        config = self.db.scalar(
            select(ProjectConfig)
            .where(ProjectConfig.project_id == req.project_id)
            .where(ProjectConfig.tenant_id == req.tenant_id)
        )
        join_mode = config.join_mode if config else "apply"
        return ProjectMemberListResponse(
            project_id=req.project_id,
            members=[ProjectMemberRecord(user_id=m.user_id, role=m.role, joined_at=m.joined_at) for m in members],
            join_mode=join_mode,
        )

    def remove_project_member(self, req: ProjectMemberRemoveRequest) -> ProjectMemberRemoveResponse:
        requester = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.requester_user_id)
        )
        if not requester or requester.role != "admin":
            raise ForbiddenError("only project admin can remove members")
        target = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.user_id)
        )
        if not target:
            return ProjectMemberRemoveResponse(removed=False, project_id=req.project_id, user_id=req.user_id)
        if target.role == "admin":
            admin_count = self.db.execute(
                select(func.count())
                .select_from(ProjectMember)
                .where(ProjectMember.tenant_id == req.tenant_id)
                .where(ProjectMember.project_id == req.project_id)
                .where(ProjectMember.role == "admin")
            ).scalar_one()
            if admin_count <= 1:
                raise InvalidRequestError("cannot remove the last admin of a project")
        self.db.delete(target)
        self.db.commit()
        return ProjectMemberRemoveResponse(removed=True, project_id=req.project_id, user_id=req.user_id)

    def leave_project(self, req: ProjectLeaveRequest) -> ProjectLeaveResponse:
        member = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.user_id)
        )
        if not member:
            return ProjectLeaveResponse(left=False, project_id=req.project_id, user_id=req.user_id, status="not_member", reason="not a member of this project")
        if member.role == "admin":
            admin_count = self.db.execute(
                select(func.count())
                .select_from(ProjectMember)
                .where(ProjectMember.tenant_id == req.tenant_id)
                .where(ProjectMember.project_id == req.project_id)
                .where(ProjectMember.role == "admin")
            ).scalar_one()
            if admin_count <= 1:
                raise InvalidRequestError("cannot leave as the last admin; transfer admin role or delete the project first")
        self.db.delete(member)
        self.db.commit()
        return ProjectLeaveResponse(left=True, project_id=req.project_id, user_id=req.user_id, status="left")

    def project_admin_memory_action(self, req: ProjectAdminMemoryActionRequest) -> ProjectAdminMemoryActionResponse:
        requester = self.db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == req.tenant_id)
            .where(ProjectMember.project_id == req.project_id)
            .where(ProjectMember.user_id == req.requester_user_id)
        )
        if not requester or requester.role != "admin":
            raise ForbiddenError("only project admin can manage project memories")
        valid_actions = {"deprecate", "restore"}
        if req.action not in valid_actions:
            raise InvalidRequestError(f"action must be one of {sorted(valid_actions)}")
        memory = self.db.scalar(
            select(MemoryItem)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.id == req.memory_id)
            .where(MemoryItem.project_id == req.project_id)
        )
        if not memory:
            raise MemoryNotFoundError()
        new_status = "deprecated" if req.action == "deprecate" else "active"
        if memory.status == new_status:
            return ProjectAdminMemoryActionResponse(memory_id=memory.id, action=req.action, status=memory.status)
        memory.status = new_status
        self.db.commit()
        self._log_event(memory.id, "project_admin_action", {"action": req.action, "new_status": new_status}, operator="project_admin")
        return ProjectAdminMemoryActionResponse(memory_id=memory.id, action=req.action, status=new_status)

    def admin_bootstrap(self, req: AdminBootstrapRequest) -> AdminBootstrapResponse:
        mem_q = (
            select(MemoryItem)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .order_by(MemoryItem.updated_at.desc())
            .limit(req.memory_limit)
        )
        memories = list(self.db.scalars(mem_q))

        # Project IDs: union of ProjectConfig + ProjectMember + MemoryItem
        config_pids = set(self.db.scalars(
            select(ProjectConfig.project_id)
            .where(ProjectConfig.tenant_id == req.tenant_id)
        ))
        member_pids = set(self.db.scalars(
            select(ProjectMember.project_id)
            .where(ProjectMember.tenant_id == req.tenant_id)
        ))
        memory_pids = {m.project_id for m in memories}
        project_ids = sorted(config_pids | member_pids | memory_pids) or ["p1"]

        # User IDs: from UserAccount (authoritative), fallback to memory owners
        account_uids = set(self.db.scalars(
            select(UserAccount.user_id)
            .where(UserAccount.tenant_id == req.tenant_id)
            .where(UserAccount.status == "active")
        ))
        memory_uids = {m.user_id for m in memories}
        user_ids = sorted(account_uids | memory_uids)

        memory_items = [
            AdminMemoryOption(
                memory_id=memory.id,
                title=memory.title,
                user_id=memory.user_id,
                project_id=memory.project_id,
                visibility=memory.visibility,
                status=memory.status,
            )
            for memory in memories
        ]

        return AdminBootstrapResponse(
            tenant_id=req.tenant_id,
            project_ids=project_ids,
            user_ids=user_ids,
            memories=memory_items,
        )

    def _get_draft(self, req: CommitMemoryRequest) -> MemoryDraft | None:
        q = (
            select(MemoryDraft)
            .where(MemoryDraft.id == req.draft_id)
            .where(MemoryDraft.tenant_id == req.tenant_id)
            .where(MemoryDraft.user_id == req.user_id)
            .where(MemoryDraft.project_id == req.project_id)
        )
        return self.db.scalar(q)

    def _card_from_draft(self, draft: MemoryDraft, *, strict: bool = False) -> MemoryCard:
        payload = draft.payload if isinstance(draft.payload, dict) else {}
        if strict and not payload.get("title"):
            raise ValueError("draft payload invalid")
        try:
            confidence = float(payload.get("confidence") or self.DEFAULT_CONFIDENCE)
        except (TypeError, ValueError):
            if strict:
                raise ValueError("draft payload invalid")
            confidence = self.DEFAULT_CONFIDENCE
        return MemoryCard(
            title=str(payload.get("title") or "Untitled draft").strip()[:160],
            solutions=str(payload.get("solutions") or "").strip(),
            trouble_shooting=str(payload.get("trouble_shooting") or "").strip(),
            applicability=list(payload.get("applicability") or []),
            anti_patterns=list(payload.get("anti_patterns") or []),
            confidence=self._clamp(confidence, 0.0, 1.0),
        )

    @classmethod
    def _resolved_user_rating(cls, user_rating: int | None) -> int:
        return user_rating if user_rating is not None else cls.DEFAULT_USER_RATING

    def _conflict_item_payload(self, memory: MemoryItem, score: float | None = None) -> dict[str, object]:
        payload: dict[str, object] = {
            "memory_id": memory.id,
            "title": memory.title,
            "project_id": memory.project_id,
            "status": memory.status,
            "version": memory.version,
            "updated_at": memory.updated_at.isoformat(),
        }
        if score is not None:
            payload["score"] = round(score, 4)
        return payload

    def _conflict_item(self, memory: MemoryItem, score: float | None = None) -> MemoryConflictItem:
        return MemoryConflictItem(
            memory_id=memory.id,
            title=memory.title,
            project_id=memory.project_id,
            status=memory.status,
            version=memory.version,
            updated_at=memory.updated_at,
            score=round(score, 4) if score is not None else None,
        )

    def _build_conflict_response_fields(
        self,
        *,
        conflict_type: str,
        title_match: MemoryItem | None = None,
        similar_matches: list[SimilarityMatch] | None = None,
    ) -> dict[str, object]:
        similar_matches = similar_matches or []
        primary_match = title_match or (similar_matches[0].memory if similar_matches else None)
        if primary_match is None:
            return {}

        if conflict_type == "title_conflict":
            message = f"发现同名经验：{primary_match.title}（ID: {primary_match.id}）。"
            recommendation = "请先查看或检索这条已有经验，再由用户亲自确认是否更新该条经验；不要让 agent 自动覆盖。"
            options = [
                MemoryConflictOption(
                    action="search_existing",
                    label="先查看原经验",
                    description="建议先检索并阅读已有经验，再决定是否更新。",
                ),
                MemoryConflictOption(
                    action="confirm_update_existing",
                    label="确认更新原经验",
                    description="仅在用户亲自确认后，用当前内容更新该条已有经验。",
                ),
            ]
            similar_items: list[MemoryConflictItem] = [self._conflict_item(primary_match)]
        else:
            message = f"发现相似经验：{primary_match.title}（ID: {primary_match.id}）。"
            recommendation = "强烈建议先检索该经验，并使用当前经验完善原摘要；此项最好由用户亲自确认，而不是由 agent 自行决定。"
            options = [
                MemoryConflictOption(
                    action="search_existing",
                    label="先检索相似经验",
                    description="优先查看相似经验并基于当前内容完善原摘要。",
                ),
                MemoryConflictOption(
                    action="confirm_update_existing",
                    label="确认更新已有经验",
                    description="仅在用户确认后，用当前内容更新这条相似经验。",
                ),
                MemoryConflictOption(
                    action="confirm_create_new",
                    label="仍然新建一条",
                    description="仅在用户明确确认后，跳过相似冲突提示并保留为新经验。",
                ),
            ]
            similar_items = [self._conflict_item(match.memory, match.score) for match in similar_matches]

        return {
            "confirmation_required": True,
            "conflict_type": conflict_type,
            "conflict_memory": self._conflict_item(primary_match, similar_matches[0].score if similar_matches and primary_match.id == similar_matches[0].memory.id else None),
            "similar_memories": similar_items,
            "message": message,
            "recommendation": recommendation,
            "options": options,
        }

    def _find_similar_memory(
        self,
        tenant_id: str,
        user_id: str,
        project_id: str,
        embedding: list[float],
    ) -> SimilarityMatch | None:
        matches = self._find_similar_memories(
            tenant_id=tenant_id,
            user_id=user_id,
            project_id=project_id,
            embedding=embedding,
        )
        return matches[0] if matches else None

    def _find_similar_memories(
        self,
        tenant_id: str,
        user_id: str,
        project_id: str,
        embedding: list[float],
        *,
        limit: int | None = None,
    ) -> list[SimilarityMatch]:
        q = (
            select(MemoryItem)
            .where(MemoryItem.tenant_id == tenant_id)
            .where(MemoryItem.user_id == user_id)
            .where(MemoryItem.project_id == project_id)
            .where(MemoryItem.status == "active")
        )
        candidates = list(self.db.scalars(q))
        if not candidates:
            return []

        matches: list[SimilarityMatch] = []
        active_space_id = self._default_space_id()
        for candidate in candidates:
            active_record = self._active_embedding_record(tenant_id, candidate.id, active_space_id)
            compare_vector = active_record.embedding if active_record and active_record.embedding else candidate.embedding
            score = cosine_similarity(embedding, compare_vector)
            matches.append(SimilarityMatch(memory=candidate, score=score))

        matches.sort(key=lambda item: item.score, reverse=True)
        max_items = limit or self.MAX_SIMILAR_CONFLICTS
        return matches[:max_items]

    @staticmethod
    def _session_has_sufficient_signal(clues: dict) -> bool:
        has_trace_signal = any(clues.get(key) for key in ("errors", "commands", "changed_files"))
        if has_trace_signal:
            return True
        return len(clues.get("conversation_excerpt", "")) >= 200

    @staticmethod
    def _draft_session_context(draft: MemoryDraft):
        raw = draft.raw_context if isinstance(draft.raw_context, dict) else {}
        session_context = raw.get("session_context") if isinstance(raw, dict) else None
        if not isinstance(session_context, dict):
            return None
        try:
            from app.schemas import SessionContext

            return SessionContext(**session_context)
        except Exception:
            return None

    def _find_memory_by_title(self, tenant_id: str, user_id: str, project_id: str, title: str) -> MemoryItem | None:
        normalized = title.strip()
        if not normalized:
            return None
        q = (
            select(MemoryItem)
            .where(MemoryItem.tenant_id == tenant_id)
            .where(MemoryItem.user_id == user_id)
            .where(MemoryItem.project_id == project_id)
            .where(MemoryItem.status == "active")
            .where(func.lower(MemoryItem.title) == normalized.lower())
            .order_by(MemoryItem.updated_at.desc())
            .limit(1)
        )
        return self.db.scalar(q)

    def _candidate_memories(self, req: RetrieveMemoryRequest) -> dict[tuple[str, str | None], CandidateMemory]:
        return self.retrieval_service.candidate_repository.list_visible_candidates(req)

    def _share_visible_to_user(self, share: MemoryShare, tenant_id: str, user_id: str, project_id: str | None = None) -> bool:
        if share.to_user_id and share.to_user_id == user_id:
            return True
        if project_id and share.to_project_id and share.to_project_id == project_id:
            return True
        return False

    def _accepted_source_keys_for_user(self, tenant_id: str, user_id: str) -> set[tuple[str, str]]:
        q = (
            select(MemoryShare.memory_id, MemoryShare.from_user_id)
            .where(MemoryShare.tenant_id == tenant_id)
            .where(MemoryShare.to_user_id == user_id)
            .where(MemoryShare.mode == "readonly")
            .where(MemoryShare.status == "accepted")
            .where(MemoryShare.accepted_memory_id.is_not(None))
        )
        keys: set[tuple[str, str]] = set()
        for memory_id, from_user_id in self.db.execute(q).all():
            if memory_id and from_user_id:
                keys.add((memory_id, from_user_id))
        return keys

    def _dismissed_source_keys_for_user(self, tenant_id: str, user_id: str) -> set[tuple[str, str]]:
        q = (
            select(MemoryShare.memory_id, MemoryShare.from_user_id)
            .where(MemoryShare.tenant_id == tenant_id)
            .where(MemoryShare.to_user_id == user_id)
            .where(MemoryShare.mode == "readonly")
            .where(MemoryShare.status == "dismissed")
        )
        keys: set[tuple[str, str]] = set()
        for memory_id, from_user_id in self.db.execute(q).all():
            if memory_id and from_user_id:
                keys.add((memory_id, from_user_id))
        return keys

    def _find_user_accept_marker(
        self,
        tenant_id: str,
        from_user_id: str,
        memory_id: str,
        user_id: str,
    ) -> MemoryShare | None:
        q = (
            select(MemoryShare)
            .where(MemoryShare.tenant_id == tenant_id)
            .where(MemoryShare.from_user_id == from_user_id)
            .where(MemoryShare.memory_id == memory_id)
            .where(MemoryShare.to_user_id == user_id)
            .where(MemoryShare.mode == "readonly")
            .where(MemoryShare.status == "accepted")
            .where(MemoryShare.accepted_memory_id.is_not(None))
            .order_by(MemoryShare.updated_at.desc())
        )
        return self.db.scalar(q)

    def _find_user_dismiss_marker(
        self,
        tenant_id: str,
        from_user_id: str,
        memory_id: str,
        user_id: str,
    ) -> MemoryShare | None:
        q = (
            select(MemoryShare)
            .where(MemoryShare.tenant_id == tenant_id)
            .where(MemoryShare.from_user_id == from_user_id)
            .where(MemoryShare.memory_id == memory_id)
            .where(MemoryShare.to_user_id == user_id)
            .where(MemoryShare.mode == "readonly")
            .where(MemoryShare.status == "dismissed")
            .order_by(MemoryShare.updated_at.desc())
        )
        return self.db.scalar(q)

    def _memory_metrics(
        self,
        memories: list[MemoryItem],
        candidate_meta: dict[str, CandidateMemory] | None = None,
    ) -> list[MemoryMetricItem]:
        if not memories:
            return []

        memory_ids = [memory.id for memory in memories]
        event_q = (
            select(MemoryEvent)
            .where(MemoryEvent.memory_id.in_(memory_ids))
            .where(
                MemoryEvent.event_type.in_(
                    ["update", "overwrite", "feedback", "retrieve_hit", "share_accept", "user_restore", "user_delete"]
                )
            )
        )
        events = list(self.db.scalars(event_q))
        event_index: dict[str, list[MemoryEvent]] = {}
        for event in events:
            event_index.setdefault(event.memory_id, []).append(event)

        embedding_status_index = self._embedding_status_map(memories)

        now = datetime.now(timezone.utc)
        output: list[MemoryMetricItem] = []
        for memory in memories:
            candidate = candidate_meta.get(memory.id) if candidate_meta else None
            source_kind = "own"
            if candidate and candidate.from_share_id:
                source_kind = "shared"
            elif candidate and candidate.read_only:
                source_kind = "project"

            memory_events = event_index.get(memory.id, [])
            update_count = len([evt for evt in memory_events if evt.event_type in {"update", "overwrite", "user_restore"}])
            feedback_events = [evt for evt in memory_events if evt.event_type == "feedback"]
            feedback_count = len(feedback_events)
            retrieve_events = [evt for evt in memory_events if evt.event_type == "retrieve_hit"]
            retrieve_hits = len(retrieve_events)
            last_retrieve_at = max((evt.created_at for evt in retrieve_events), default=None)
            useful_feedback_count = len(
                [evt for evt in feedback_events if isinstance(evt.delta, dict) and evt.delta.get("useful") is True]
            )
            embedding_status = embedding_status_index.get(memory.id, {})

            created_at_utc = self._as_utc(memory.created_at)
            age_days = max((now - created_at_utc).total_seconds() / 86400.0, 1.0)
            update_frequency = update_count / max(age_days / 30.0, 1.0)
            if memory.heat_score_override is not None:
                heat_score = float(memory.heat_score_override)
            else:
                heat_score = (
                    retrieve_hits * 0.6
                    + useful_feedback_count * 1.8
                    + update_count * 0.7
                    + float(memory.rating) * 0.25
                    + float(memory.confidence) * 2.0
                )

            output.append(
                MemoryMetricItem(
                    memory_id=memory.id,
                    title=memory.title,
                    solutions=memory.solutions or "",
                    trouble_shooting=memory.trouble_shooting or "",
                    user_id=memory.user_id,
                    project_id=memory.project_id,
                    source_kind=source_kind,
                    read_only=candidate.read_only if candidate else False,
                    from_share_id=candidate.from_share_id if candidate else None,
                    visibility=memory.visibility,
                    status=memory.status,
                    version=memory.version,
                    rating=memory.rating,
                    confidence=round(memory.confidence, 4),
                    update_count=update_count,
                    feedback_count=feedback_count,
                    retrieve_hits=retrieve_hits,
                    useful_feedback_count=useful_feedback_count,
                    heat_score=round(heat_score, 4),
                    update_frequency_per_30d=round(update_frequency, 4),
                    updated_at=memory.updated_at,
                    last_retrieve_at=last_retrieve_at,
                    embedding_space_id=embedding_status.get("space_id"),
                    embedding_status=embedding_status.get("status"),
                    embedding_content_hash_matches=embedding_status.get("hash_matches"),
                    embedding_generated_at=embedding_status.get("generated_at"),
                )
            )

        return output

    @staticmethod
    def _as_utc(value: datetime) -> datetime:
        if value.tzinfo is None:
            return value.replace(tzinfo=timezone.utc)
        return value.astimezone(timezone.utc)

    @staticmethod
    def _scope_filter_excluded(memory: MemoryItem, filter_projects: set[str]) -> bool:
        if not filter_projects:
            return False
        project_id = (memory.project_id or "").strip()
        return project_id not in filter_projects

    @staticmethod
    def _snapshot_memory(memory: MemoryItem) -> dict:
        return {
            "title": memory.title,
            "solutions": memory.solutions or "",
            "trouble_shooting": memory.trouble_shooting or "",
            "applicability": list(memory.applicability or []),
            "anti_patterns": list(memory.anti_patterns or []),
            "visibility": memory.visibility,
            "rating": memory.rating,
            "confidence": memory.confidence,
            "status": memory.status,
            "version": memory.version,
        }

    @staticmethod
    def _apply_snapshot(memory: MemoryItem, snapshot: dict) -> None:
        memory.title = snapshot.get("title", memory.title)
        memory.solutions = snapshot.get("solutions", memory.solutions) or ""
        memory.trouble_shooting = snapshot.get("trouble_shooting", memory.trouble_shooting) or ""
        memory.applicability = snapshot.get("applicability", memory.applicability) or []
        memory.anti_patterns = snapshot.get("anti_patterns", memory.anti_patterns) or []
        memory.visibility = snapshot.get("visibility", memory.visibility)
        memory.rating = int(snapshot.get("rating", memory.rating))
        memory.confidence = float(snapshot.get("confidence", memory.confidence))
        memory.status = "active"

    def _apply_card(
        self,
        memory: MemoryItem,
        card: MemoryCard,
        user_rating: int,
        embedding: list[float],
        source_session_id: str | None,
        visibility: str,
    ) -> None:
        memory.title = card.title
        memory.solutions = card.solutions
        memory.trouble_shooting = card.trouble_shooting
        memory.applicability = card.applicability
        memory.anti_patterns = card.anti_patterns
        memory.source_session_id = source_session_id
        memory.embedding = embedding
        memory.status = "active"
        memory.visibility = visibility
        memory.rating = int(round((memory.rating + user_rating) / 2))
        memory.confidence = self._blend_confidence(card.confidence, user_rating, base=memory.confidence)

    @staticmethod
    def _blend_confidence(card_confidence: float, user_rating: int, base: float | None) -> float:
        rating_score = (user_rating - 1) / 4
        base_score = base if base is not None else 0.5
        merged = (
            MemoryService.CONFIDENCE_BASE_WEIGHT * base_score
            + MemoryService.CONFIDENCE_CARD_WEIGHT * card_confidence
            + MemoryService.CONFIDENCE_RATING_WEIGHT * rating_score
        )
        if user_rating <= 2:
            merged -= MemoryService.LOW_RATING_PENALTY
        return MemoryService._clamp(merged, 0.0, 1.0)

    @staticmethod
    def _clamp(value: float, low: float, high: float) -> float:
        return max(low, min(high, value))

    def _log_event(self, memory_id: str, event_type: str, delta: dict, operator: str = "system") -> None:
        event = MemoryEvent(memory_id=memory_id, event_type=event_type, operator=operator, delta=delta)
        self.db.add(event)
