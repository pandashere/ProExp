from __future__ import annotations

from typing import Protocol

from sqlalchemy import and_, or_, select
from sqlalchemy.orm import Session

from app.config import Settings
from app.models import MemoryItem, MemoryShare, ProjectMember
from app.retrieval.models import CandidateKey, CandidateMemory
from app.schemas import RetrieveMemoryRequest


class CandidateRepository(Protocol):
    def list_visible_candidates(self, req: RetrieveMemoryRequest) -> dict[CandidateKey, CandidateMemory]:
        ...


class SqlAlchemyCandidateRepository:
    def __init__(self, db: Session, settings: Settings):
        self.db = db
        self.settings = settings

    def list_visible_candidates(self, req: RetrieveMemoryRequest) -> dict[CandidateKey, CandidateMemory]:
        visible_scopes = self.settings.visible_scopes
        include_group_memories = bool(req.include_group_memories)
        include_shared_memories = bool(req.include_shared_memories)
        project_filter = set(req.project_ids)

        candidates: dict[CandidateKey, CandidateMemory] = {}

        own_q = (
            select(MemoryItem)
            .where(MemoryItem.tenant_id == req.tenant_id)
            .where(MemoryItem.user_id == req.user_id)
            .where(MemoryItem.project_id == req.project_id)
            .where(MemoryItem.status == "active")
        )
        for memory in self.db.scalars(own_q):
            if self._scope_filter_excluded(memory, project_filter):
                continue
            candidates[(memory.id, None)] = CandidateMemory(memory=memory, read_only=False, from_share_id=None)

        if include_group_memories and "group" in visible_scopes:
            any_project_member = self.db.scalar(
                select(ProjectMember.id)
                .where(ProjectMember.tenant_id == req.tenant_id)
                .where(ProjectMember.project_id == req.project_id)
            )
            user_is_member = any_project_member is None or self.db.scalar(
                select(ProjectMember.id)
                .where(ProjectMember.tenant_id == req.tenant_id)
                .where(ProjectMember.project_id == req.project_id)
                .where(ProjectMember.user_id == req.user_id)
            ) is not None
            if user_is_member:
                group_q = (
                    select(MemoryItem)
                    .where(MemoryItem.tenant_id == req.tenant_id)
                    .where(MemoryItem.project_id == req.project_id)
                    .where(MemoryItem.status == "active")
                    .where(MemoryItem.visibility == "group")
                )
                for memory in self.db.scalars(group_q):
                    if self._scope_filter_excluded(memory, project_filter):
                        continue
                    key = (memory.id, None)
                    if key not in candidates:
                        candidates[key] = CandidateMemory(memory=memory, read_only=memory.user_id != req.user_id, from_share_id=None)

        if include_shared_memories and "shared" in visible_scopes:
            accepted_source_keys = self._accepted_source_keys_for_user(req.tenant_id, req.user_id)
            all_project_ids = list({req.project_id, *(req.project_ids or [])})
            share_predicates = [
                MemoryShare.to_user_id == req.user_id,
                MemoryShare.to_project_id.in_(all_project_ids),
                and_(
                    MemoryShare.from_user_id == req.user_id,
                    MemoryShare.to_project_id.is_not(None),
                    MemoryShare.to_user_id.is_(None),
                ),
            ]
            share_target_predicate = or_(*share_predicates)
            share_q = (
                select(MemoryShare)
                .where(MemoryShare.tenant_id == req.tenant_id)
                .where(MemoryShare.status.in_(["active", "accepted"]))
                .where(MemoryShare.mode == "readonly")
                .where(share_target_predicate)
            )
            shares = list(self.db.scalars(share_q))
            memory_ids = sorted({share.memory_id for share in shares})
            memory_map: dict[str, MemoryItem] = {}
            if memory_ids:
                mem_q = (
                    select(MemoryItem)
                    .where(MemoryItem.id.in_(memory_ids))
                    .where(MemoryItem.tenant_id == req.tenant_id)
                    .where(MemoryItem.status == "active")
                )
                memory_map = {memory.id: memory for memory in self.db.scalars(mem_q)}

            for share in shares:
                if share.status == "accepted" and share.accepted_by_user_id == req.user_id:
                    continue
                if share.to_project_id and not share.to_user_id and (share.memory_id, share.from_user_id) in accepted_source_keys:
                    continue
                memory = memory_map.get(share.memory_id)
                if not memory:
                    continue
                if self._scope_filter_excluded(memory, project_filter):
                    continue
                key = (memory.id, share.id)
                if (memory.id, None) in candidates:
                    if share.to_project_id:
                        existing = candidates[(memory.id, None)]
                        if not existing.from_share_id:
                            candidates[(memory.id, None)] = CandidateMemory(
                                memory=existing.memory,
                                read_only=existing.read_only,
                                from_share_id=share.id,
                            )
                    continue
                candidates[key] = CandidateMemory(memory=memory, read_only=True, from_share_id=share.id)

        return candidates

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

    @staticmethod
    def _scope_filter_excluded(memory: MemoryItem, filter_projects: set[str]) -> bool:
        if not filter_projects:
            return False
        project_id = (memory.project_id or "").strip()
        return project_id not in filter_projects
