from uuid import uuid4

from sqlalchemy.orm import Session as SaSession

from app.config import get_settings
from app.db import get_engine
from app.models import MemoryItem, ProjectMember
from app.retrieval.middleware import RetrievalMiddlewareChain, RetrievalMiddlewareState
from app.retrieval.service import RetrievalService
from app.schemas import RetrieveMemoryRequest
from app.services.memory_service import MemoryService


class StaticEmbedder:
    def embed(self, text: str) -> list[float]:
        return [1.0, 0.0]


class TitleMatchMiddleware:
    name = "title-match"

    def __init__(self, keyword: str):
        self.keyword = keyword.lower()

    def apply(self, context, state: RetrievalMiddlewareState) -> RetrievalMiddlewareState:
        filtered = {
            key: candidate
            for key, candidate in state.candidates.items()
            if self.keyword in candidate.memory.title.lower()
        }
        state.candidates = filtered
        state.metadata.setdefault("middleware", []).append(self.name)
        return state


def _inject_project_member(db: SaSession, tenant_id: str, project_id: str, user_id: str) -> None:
    db.add(
        ProjectMember(
            tenant_id=tenant_id,
            project_id=project_id,
            user_id=user_id,
            role="admin",
        )
    )
    db.commit()


def _inject_memory(db: SaSession, tenant_id: str, user_id: str, project_id: str, title: str) -> str:
    memory_id = str(uuid4())
    db.add(
        MemoryItem(
            id=memory_id,
            tenant_id=tenant_id,
            user_id=user_id,
            project_id=project_id,
            scenario_key="test",
            title=title,
            solutions=f"solution for {title}",
            trouble_shooting=f"debug notes for {title}",
            applicability=[],
            anti_patterns=[],
            problem="",
            root_cause="",
            solution_steps=[],
            verification="",
            visibility="private",
            status="active",
            rating=4,
            confidence=0.8,
            version=1,
            embedding=[1.0, 0.0],
        )
    )
    db.commit()
    return memory_id


def test_retrieval_pipeline_supports_replaceable_middleware() -> None:
    tenant_id = "default"
    user_id = f"user-{uuid4().hex[:6]}"
    project_id = f"proj-{uuid4().hex[:6]}"
    settings = get_settings()
    embedder = StaticEmbedder()

    db = SaSession(get_engine())
    try:
        _inject_project_member(db, tenant_id, project_id, user_id)
        _inject_memory(db, tenant_id, user_id, project_id, "keep: pnpm install EACCES")
        _inject_memory(db, tenant_id, user_id, project_id, "drop: unrelated memory")

        retrieval_service = RetrievalService(
            db,
            settings,
            embedder,
            middleware_chain=RetrievalMiddlewareChain([TitleMatchMiddleware("keep")]),
        )
        service = MemoryService(db, settings, embedding_client=embedder, retrieval_service=retrieval_service)

        response = service.retrieve(
            RetrieveMemoryRequest(
                tenant_id=tenant_id,
                user_id=user_id,
                project_id=project_id,
                query="pnpm install EACCES",
                top_k=5,
            )
        )

        assert [item.title for item in response.items] == ["keep: pnpm install EACCES"]
    finally:
        db.close()
