from __future__ import annotations

from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.models import ProjectConfig, ProjectMember


PRIVATE_PROJECT_SUFFIX = "_private_project"


def private_project_id_for_user(user_id: str) -> str:
    return f"{user_id}{PRIVATE_PROJECT_SUFFIX}"


def ensure_private_project(db: Session, tenant_id: str, user_id: str) -> str:
    project_id = private_project_id_for_user(user_id)

    config = db.scalar(
        select(ProjectConfig)
        .where(ProjectConfig.tenant_id == tenant_id)
        .where(ProjectConfig.project_id == project_id)
    )
    if not config:
        db.add(
            ProjectConfig(
                id=str(uuid4()),
                tenant_id=tenant_id,
                project_id=project_id,
                join_mode="apply",
                created_by=user_id,
            )
        )

    member = db.scalar(
        select(ProjectMember)
        .where(ProjectMember.tenant_id == tenant_id)
        .where(ProjectMember.project_id == project_id)
        .where(ProjectMember.user_id == user_id)
    )
    if not member:
        db.add(
            ProjectMember(
                id=str(uuid4()),
                tenant_id=tenant_id,
                project_id=project_id,
                user_id=user_id,
                role="admin",
            )
        )

    return project_id
