from sqlalchemy import delete, select
from sqlalchemy.orm import Session as SaSession

from app.config import Settings
from app.db import get_engine
from app.models import MemoryEmbedding, MemoryItem
from app.schemas import (
    AdminEmbeddingRebuildPreviewRequest,
    AdminEmbeddingRebuildRequest,
    RetrieveMemoryRequest,
    UserDirectCreateMemoryRequest,
)
from app.services.memory_service import MemoryService


class EmbedderA:
    def embed(self, text: str) -> list[float]:
        return [1.0, 0.0]


class EmbedderB:
    def embed(self, text: str) -> list[float]:
        return [0.0, 1.0]


class QueryAwareEmbedder:
    def embed(self, text: str) -> list[float]:
        lowered = text.lower()
        if "target" in lowered or "needle" in lowered:
            return [1.0, 0.0]
        return [0.0, 1.0]


def make_settings(model: str, dim: int = 2) -> Settings:
    return Settings(
        app_name="ProExp Test",
        app_env="test",
        database_url=str(get_engine().url),
        database_enable_pgvector=False,
        embedding_model=model,
        embedding_dimension=dim,
        llm_api_key=None,
        embedding_api_key=None,
    )


def create_memory(service: MemoryService, *, title: str = "target memory") -> str:
    response = service.user_direct_create_memory(
        UserDirectCreateMemoryRequest(
            tenant_id="default",
            user_id="user-a",
            project_id="proj-a",
            title=title,
            solutions="solution body",
            trouble_shooting="debug body",
            visibility="private",
        )
    )
    assert response.created is True
    assert response.memory_id is not None
    return response.memory_id


def test_retrieve_prefers_memory_embedding_over_legacy_embedding() -> None:
    db = SaSession(get_engine())
    try:
        service = MemoryService(db, make_settings("model-a"), embedding_client=QueryAwareEmbedder())
        target_id = create_memory(service, title="needle target memory")
        other_id = create_memory(service, title="other memory")

        target = db.scalar(select(MemoryItem).where(MemoryItem.id == target_id))
        other = db.scalar(select(MemoryItem).where(MemoryItem.id == other_id))
        assert target is not None and other is not None
        target.embedding = [0.0, 1.0]
        other.embedding = [1.0, 0.0]
        db.commit()

        result = service.retrieve(
            RetrieveMemoryRequest(
                tenant_id="default",
                user_id="user-a",
                project_id="proj-a",
                query="needle query",
                top_k=2,
            )
        )
        assert result.items
        assert result.items[0].memory_id == target_id
    finally:
        db.close()


def test_model_switch_rebuild_and_switch_back_skips() -> None:
    db = SaSession(get_engine())
    try:
        service_a = MemoryService(db, make_settings("model-a"), embedding_client=EmbedderA())
        memory_id = create_memory(service_a)

        service_b = MemoryService(db, make_settings("model-b"), embedding_client=EmbedderB())
        preview_b = service_b.preview_embedding_rebuild(
            AdminEmbeddingRebuildPreviewRequest(tenant_id="default", memory_ids=[memory_id])
        )
        assert preview_b.rebuild_count == 1
        assert preview_b.items[0].reason == "embedding_missing_for_space"

        rebuild_b = service_b.rebuild_embeddings(
            AdminEmbeddingRebuildRequest(tenant_id="default", memory_ids=[memory_id])
        )
        assert rebuild_b.rebuilt_count == 1

        service_a_again = MemoryService(db, make_settings("model-a"), embedding_client=EmbedderA())
        preview_a = service_a_again.preview_embedding_rebuild(
            AdminEmbeddingRebuildPreviewRequest(tenant_id="default", memory_ids=[memory_id])
        )
        assert preview_a.rebuild_count == 0
        assert preview_a.skipped_count == 1
        assert preview_a.items[0].reason == "same_hash_active_exists"

        result = service_a_again.retrieve(
            RetrieveMemoryRequest(
                tenant_id="default",
                user_id="user-a",
                project_id="proj-a",
                query="whatever",
                top_k=1,
            )
        )
        assert result.items
        assert result.items[0].memory_id == memory_id
    finally:
        db.close()


def test_old_db_legacy_embedding_fallback_still_retrieves() -> None:
    db = SaSession(get_engine())
    try:
        service = MemoryService(db, make_settings("model-a"), embedding_client=EmbedderA())
        memory_id = create_memory(service)

        db.execute(delete(MemoryEmbedding).where(MemoryEmbedding.memory_id == memory_id))
        db.commit()

        result = service.retrieve(
            RetrieveMemoryRequest(
                tenant_id="default",
                user_id="user-a",
                project_id="proj-a",
                query="whatever",
                top_k=1,
            )
        )
        assert result.items
        assert result.items[0].memory_id == memory_id
    finally:
        db.close()
