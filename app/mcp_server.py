import os
from contextlib import contextmanager
from datetime import datetime, timezone
from typing import Any

from mcp.server.fastmcp import FastMCP
from sqlalchemy import select

from app import db as db_module
from app.config import get_settings
from app.errors import (
    DraftNotFoundError,
    MemoryNotFoundError,
    ShareNotFoundError,
    ShareNotVisibleError,
    UnsupportedShareModeError,
)
from app.models import ProjectMember, UserSession
from app.projects import ensure_private_project
from app.schemas import (
    AcceptShareRequest,
    AdminMemoryListRequest,
    AdminMemoryUpdateRequest,
    CommitMemoryRequest,
    DraftMemoryRequest,
    MemoryCard,
    MemoryFeedbackRequest,
    RetrieveMemoryRequest,
    SessionContext,
    SessionFinalizeRequest,
    ShareListRequest,
    ShareMemoryRequest,
    StatsRequest,
    UserInsightsRequest,
    UserMemoryListRequest,
    UserMemoryUpdateRequest,
)
from app.services.memory_service import MemoryService

settings = get_settings()
mcp = FastMCP("proexp")


_HELP_TOPIC_ALIASES = {
    "": "overview",
    "help": "overview",
    "overview": "overview",
    "start": "overview",
    "intro": "overview",
    "帮助": "overview",
    "总览": "overview",
    "入门": "overview",
    "write": "write",
    "author": "write",
    "create": "write",
    "upload": "write",
    "experience": "write",
    "memory": "write",
    "写经验": "write",
    "编写经验": "write",
    "新增经验": "write",
    "经验": "write",
    "search": "search",
    "retrieve": "search",
    "find": "search",
    "query": "search",
    "检索": "search",
    "搜索": "search",
    "查经验": "search",
    "检索经验": "search",
}

_HELP_DETAIL_ALIASES = {
    "": "brief",
    "brief": "brief",
    "short": "brief",
    "summary": "brief",
    "简短": "brief",
    "简略": "brief",
    "guide": "guide",
    "detailed": "guide",
    "detail": "guide",
    "full": "guide",
    "详细": "guide",
    "examples": "examples",
    "example": "examples",
    "sample": "examples",
    "示例": "examples",
    "例子": "examples",
}


def _normalize_help_topic(topic: str) -> str:
    normalized = (topic or "").strip().lower()
    return _HELP_TOPIC_ALIASES.get(normalized, "overview")


def _normalize_help_detail(detail_level: str) -> str:
    normalized = (detail_level or "").strip().lower()
    return _HELP_DETAIL_ALIASES.get(normalized, "brief")


def _memory_help_payload(topic: str, detail_level: str) -> dict[str, Any]:
    language_tip = (
        "Prefer English titles, symptoms, commands, and original error messages when writing or searching memories; "
        "English content usually improves embedding quality and retrieval hit rate."
    )

    payload: dict[str, Any] = {
        "topic": topic,
        "detail_level": detail_level,
        "language_tip": language_tip,
    }

    if topic == "overview":
        payload.update(
            {
                "summary": "Use `memory_upload` to write a new memory and `memory_search` to find memories you can access.",
                "next_topics": ["write", "search"],
            }
        )
        if detail_level in {"guide", "examples"}:
            payload["steps"] = [
                "Start with `memory_help(topic=\"write\")` if you want a template for authoring a memory.",
                "Use `memory_help(topic=\"search\")` if you want query patterns for retrieval.",
                "Keep help progressive: start brief, then request `detail_level=\"guide\"` or `\"examples\"` only when needed.",
            ]
        if detail_level == "examples":
            payload["examples"] = [
                "`memory_help()`",
                "`memory_help(topic=\"write\", detail_level=\"guide\")`",
                "`memory_help(topic=\"search\", detail_level=\"examples\")`",
            ]
        return payload

    if topic == "write":
        payload.update(
            {
                "summary": "When creating a memory, capture the problem, what worked, and how to verify the fix.",
                "recommended_tool": "memory_upload",
                "tips": [
                    "Use a concrete title with the product, error, or symptom.",
                    "Put the key fix in `solutions` and the failed attempts or checks in `trouble_shooting`.",
                    "If the system reports a conflict or a very similar memory, do not blindly overwrite it; inspect the existing memory first.",
                    language_tip,
                ],
            }
        )
        if detail_level in {"guide", "examples"}:
            payload["steps"] = [
                "Title: summarize the issue in one line, ideally with product + symptom.",
                "Solutions: write the successful fix, commands, config changes, or decision points.",
                "Trouble_shooting: add failed attempts, logs checked, and boundary conditions.",
                "Keep the most important keywords in their original English form when possible.",
                "If `memory_upload` or `memory_commit` returns `confirmation_required`, call `memory_get` first, reorganize the current content into a new final version, then use `memory_update` if you really want to update the existing memory.",
            ]
            payload["conflict_flow"] = {
                "title_conflict": {
                    "options": ["abandon", "memory_update"],
                    "note": "For title conflicts, do not force-create. Read the existing memory first and only update after explicit confirmation.",
                },
                "similar_memory_detected": {
                    "options": ["abandon", "force_create", "memory_update"],
                    "force_flag": "ignore_similar_conflict=true",
                    "note": "Force create is allowed only for high-similarity conflicts, and should be used after explicit confirmation.",
                },
            }
        if detail_level == "examples":
            payload["examples"] = [
                {
                    "title": "pnpm install fails with EACCES in CI",
                    "solutions": "Run the job with a writable cache directory and reset ownership before install.",
                    "trouble_shooting": "Checked npmrc, cache path, and workspace permissions; keeping the original EACCES wording improved searchability.",
                },
                {
                    "title": "Prefer English wording",
                    "solutions": "If the conversation is in Chinese, still keep command names, stack traces, and error text in English.",
                    "trouble_shooting": "Mixed-language notes are okay, but preserve the original English failure string for better retrieval.",
                },
                {
                    "conflict_example": "If `memory_upload(...)` returns `confirmation_required`, call `memory_get(memory_id=...)` and then `memory_update(...)` instead of overwriting blindly.",
                },
            ]
        return payload

    payload.update(
        {
            "summary": "When searching memories, use the exact error text, command, framework, or symptom as your query.",
            "recommended_tool": "memory_search",
            "tips": [
                "Start with the original error message or command rather than a vague summary.",
                "If you know the scope, pass `project_ids` to narrow the search.",
                language_tip,
            ],
        }
    )
    if detail_level in {"guide", "examples"}:
        payload["steps"] = [
            "Use the shortest exact query that still contains the unique failure words.",
            "Prefer original English stack trace fragments, command names, and package names.",
            "Set `include_group` or `include_shared` based on whether you want team/shared experience.",
            "If results are noisy, restrict the search with `project_ids`.",
        ]
    if detail_level == "examples":
        payload["examples"] = [
            "`memory_search(session_token=token, query=\"pnpm install EACCES\")`",
            "`memory_search(session_token=token, query=\"React useMemo rerender\", project_ids=[\"proj-a\"])`",
            "Avoid overly broad queries like `deployment issue`; use the original English symptom instead.",
        ]
    return payload


@contextmanager
def service_context():
    db_module.get_engine()
    db = db_module.SessionLocal()
    try:
        yield MemoryService(db, settings)
    finally:
        db.close()


def _resolve_session(session_token: str, tenant_id: str = "default") -> str | None:
    """验证 session_token，返回 user_id；无效或过期返回 None。"""
    db_module.get_engine()
    db = db_module.SessionLocal()
    try:
        session = db.scalar(
            select(UserSession)
            .where(UserSession.tenant_id == tenant_id)
            .where(UserSession.token == session_token)
            .where(UserSession.status == "active")
        )
        if not session:
            return None
        expires_at = session.expires_at
        if expires_at.tzinfo is None:
            expires_at = expires_at.replace(tzinfo=timezone.utc)
        if expires_at < datetime.now(timezone.utc):
            session.status = "expired"
            db.commit()
            return None
        return session.user_id
    finally:
        db.close()


def _resolve_session_from_input_or_env(session_token: str | None, tenant_id: str = "default") -> tuple[str | None, str | None]:
    effective_token = (session_token or "").strip() or os.getenv("PROEXP_MCP_SESSION_TOKEN", "").strip() or os.getenv("MCP_SESSION_TOKEN", "").strip()
    if not effective_token:
        return None, None
    return _resolve_session(effective_token, tenant_id), effective_token


def _get_user_project_ids(user_id: str, tenant_id: str = "default") -> list[str]:
    """返回用户作为成员的所有项目 ID 列表。"""
    db_module.get_engine()
    db = db_module.SessionLocal()
    try:
        return list(
            db.scalars(
                select(ProjectMember.project_id)
                .where(ProjectMember.tenant_id == tenant_id)
                .where(ProjectMember.user_id == user_id)
            )
        )
    finally:
        db.close()


def _load_owned_memory(memory_id: str, user_id: str, tenant_id: str = "default") -> dict[str, Any] | None:
    from app.models import MemoryItem

    db_module.get_engine()
    db = db_module.SessionLocal()
    try:
        memory = db.scalar(
            select(MemoryItem)
            .where(MemoryItem.tenant_id == tenant_id)
            .where(MemoryItem.id == memory_id)
            .where(MemoryItem.user_id == user_id)
        )
        if not memory:
            return None
        return {
            "memory_id": memory.id,
            "project_id": memory.project_id,
            "title": memory.title,
            "solutions": memory.solutions or "",
            "trouble_shooting": memory.trouble_shooting or "",
            "visibility": memory.visibility,
            "version": memory.version,
            "status": memory.status,
            "updated_at": memory.updated_at.isoformat(),
        }
    finally:
        db.close()


def _build_memory_conflict_guidance(*, conflict_type: str, conflict_memory: dict[str, Any], tool_name: str, retry_args: dict[str, Any] | None = None) -> dict[str, Any]:
    guidance = {
        "status": "confirmation_required",
        "conflict_type": conflict_type,
        "conflicting_memory": conflict_memory,
        "note": "If you decide to update an existing memory, always call `memory_get` first and reorganize the current memory into a new final version before `memory_update`.",
        "options": [
            {"action": "abandon", "description": "Do not submit this memory yet."},
            {
                "action": "update_existing",
                "tool": "memory_update",
                "required_params": ["session_token", "memory_id"],
                "optional_params": ["title", "solutions", "trouble_shooting", "visibility", "new_project_id"],
            },
        ],
    }
    if retry_args is not None:
        guidance["options"].append(
            {
                "action": "force_create",
                "tool": tool_name,
                "retry_params": retry_args,
            }
        )
    return guidance


def _build_session_context(
    *,
    tenant_id: str,
    user_id: str,
    project_id: str,
    session_id: str | None,
    conversation_window: list[dict[str, Any]] | None,
    tool_trace: list[dict[str, Any]] | None,
    artifact_diff: str | None,
    tags: list[str] | None,
    user_feedback: dict[str, Any] | None,
) -> SessionContext:
    return SessionContext(
        tenant_id=tenant_id,
        user_id=user_id,
        project_id=project_id,
        session_id=session_id,
        conversation_window=conversation_window or [],
        tool_trace=tool_trace or [],
        artifact_diff=artifact_diff,
        tags=tags or [],
        user_feedback=user_feedback,
    )


@mcp.tool(description="Health check for memory orchestrator MCP wrapper.")
def memory_health() -> dict[str, Any]:
    database_backend = db_module.get_engine().dialect.name
    return {
        "status": "ok",
        "service": settings.app_name,
        "env": settings.app_env,
        "database_backend": database_backend,
        "auth_enabled": settings.auth_enabled,
    }


@mcp.tool(
    description=(
        "Progressive help for memory authoring and retrieval. "
        "Start with the default brief overview, then request topic='write' or topic='search' with a higher detail_level if needed."
    )
)
def memory_help(topic: str = "overview", detail_level: str = "brief") -> dict[str, Any]:
    normalized_topic = _normalize_help_topic(topic)
    normalized_detail = _normalize_help_detail(detail_level)
    return _memory_help_payload(normalized_topic, normalized_detail)


@mcp.tool(description="Retrieve memory cards for current task context.")
def memory_retrieve(
    query: str,
    user_id: str,
    project_id: str,
    tenant_id: str = "default",
    top_k: int = 5,
    project_ids: list[str] | None = None,
) -> dict[str, Any]:
    req = RetrieveMemoryRequest(
        tenant_id=tenant_id,
        user_id=user_id,
        project_id=project_id,
        query=query,
        top_k=top_k,
        project_ids=project_ids or [],
    )
    with service_context() as service:
        resp = service.retrieve(req)
    return resp.model_dump(mode="json")


@mcp.tool(description="Generate a memory draft from session context.")
def memory_draft(
    user_id: str,
    project_id: str,
    conversation_window: list[dict[str, Any]],
    tenant_id: str = "default",
    session_id: str | None = None,
    tool_trace: list[dict[str, Any]] | None = None,
    artifact_diff: str | None = None,
    tags: list[str] | None = None,
    user_feedback: dict[str, Any] | None = None,
) -> dict[str, Any]:
    req = DraftMemoryRequest(
        session_context=_build_session_context(
            tenant_id=tenant_id,
            user_id=user_id,
            project_id=project_id,
            session_id=session_id,
            conversation_window=conversation_window,
            tool_trace=tool_trace,
            artifact_diff=artifact_diff,
            tags=tags,
            user_feedback=user_feedback,
        )
    )
    with service_context() as service:
        resp = service.create_draft(req)
    return resp.model_dump(mode="json")


@mcp.tool(description="Finalize session into memory draft, optionally auto-commit.")
def memory_finalize_session(
    user_id: str,
    project_id: str,
    conversation_window: list[dict[str, Any]],
    tenant_id: str = "default",
    session_id: str | None = None,
    tool_trace: list[dict[str, Any]] | None = None,
    artifact_diff: str | None = None,
    tags: list[str] | None = None,
    user_feedback: dict[str, Any] | None = None,
    auto_commit: bool = False,
    user_rating: int | None = None,
    edited_content: dict[str, Any] | None = None,
    visibility: str = "private",
) -> dict[str, Any]:
    req = SessionFinalizeRequest(
        session_context=_build_session_context(
            tenant_id=tenant_id,
            user_id=user_id,
            project_id=project_id,
            session_id=session_id,
            conversation_window=conversation_window,
            tool_trace=tool_trace,
            artifact_diff=artifact_diff,
            tags=tags,
            user_feedback=user_feedback,
        ),
        auto_commit=auto_commit,
        user_rating=user_rating,
        edited_content=MemoryCard(**edited_content) if edited_content else None,
        visibility=visibility,
    )
    with service_context() as service:
        resp = service.finalize_session(req)
    return resp.model_dump(mode="json")


@mcp.tool(description="Commit a memory draft with user rating and optional edits.")
def memory_commit(
    draft_id: str,
    user_rating: int,
    user_id: str,
    project_id: str,
    tenant_id: str = "default",
    edited_content: dict[str, Any] | None = None,
    visibility: str = "private",
    ignore_similar_conflict: bool = False,
) -> dict[str, Any]:
    card_payload = edited_content or None
    req = CommitMemoryRequest(
        tenant_id=tenant_id,
        user_id=user_id,
        project_id=project_id,
        draft_id=draft_id,
        user_rating=user_rating,
        edited_content=MemoryCard(**edited_content) if edited_content else None,
        visibility=visibility,
        ignore_similar_conflict=ignore_similar_conflict,
    )
    with service_context() as service:
        if card_payload:
            conflict = service.inspect_memory_conflict(
                tenant_id=tenant_id,
                user_id=user_id,
                project_id=project_id,
                title=card_payload["title"],
                solutions=card_payload.get("solutions", ""),
                trouble_shooting=card_payload.get("trouble_shooting", ""),
            )
            if conflict and conflict["type"] == "title_conflict":
                return {
                    "committed": False,
                    "action": "confirmation_required",
                    "reason": "title_conflict",
                    **_build_memory_conflict_guidance(
                        conflict_type="title_conflict",
                        conflict_memory=conflict["memory"],
                        tool_name="memory_commit",
                    ),
                }
            if conflict and conflict["type"] == "similar_memory_detected" and not ignore_similar_conflict:
                return {
                    "committed": False,
                    "action": "confirmation_required",
                    "reason": "similar_memory_detected",
                    **_build_memory_conflict_guidance(
                        conflict_type="similar_memory_detected",
                        conflict_memory=conflict["memory"],
                        tool_name="memory_commit",
                        retry_args={
                            "draft_id": draft_id,
                            "user_rating": user_rating,
                            "user_id": user_id,
                            "project_id": project_id,
                            "tenant_id": tenant_id,
                            "edited_content": edited_content,
                            "visibility": visibility,
                            "ignore_similar_conflict": True,
                        },
                    ),
                }
        try:
            resp = service.commit_draft(req)
        except DraftNotFoundError:
            resp = None
    if resp is None:
        return {"committed": False, "action": "error", "reason": "draft_not_found", "status": "not_found"}
    return resp.model_dump(mode="json")


@mcp.tool(description="Write usefulness feedback for a memory card.")
def memory_feedback(
    memory_id: str,
    useful: bool,
    score: int,
    user_id: str,
    project_id: str,
    tenant_id: str = "default",
) -> dict[str, Any]:
    req = MemoryFeedbackRequest(
        tenant_id=tenant_id,
        user_id=user_id,
        project_id=project_id,
        memory_id=memory_id,
        useful=useful,
        score=score,
    )
    with service_context() as service:
        try:
            resp = service.apply_feedback(req)
        except MemoryNotFoundError:
            resp = None
    if resp is None:
        return {"memory_id": memory_id, "status": "not_found"}
    return resp.model_dump(mode="json")


@mcp.tool(description="Share memory card in readonly mode.")
def memory_share(
    memory_id: str,
    from_user_id: str,
    tenant_id: str = "default",
    to_user_id: str | None = None,
    to_project_id: str | None = None,
    mode: str = "readonly",
) -> dict[str, Any]:
    req = ShareMemoryRequest(
        tenant_id=tenant_id,
        memory_id=memory_id,
        from_user_id=from_user_id,
        to_user_id=to_user_id,
        to_project_id=to_project_id,
        mode=mode,
    )
    with service_context() as service:
        try:
            resp = service.share_memory(req)
        except MemoryNotFoundError:
            return {"memory_id": memory_id, "status": "memory_not_found"}
        except UnsupportedShareModeError:
            return {"memory_id": memory_id, "status": "unsupported_mode"}
    return resp.model_dump(mode="json")


@mcp.tool(description="Accept shared readonly memory and clone to user's private memory.")
def memory_share_accept(
    share_id: str,
    user_id: str,
    project_id: str,
    tenant_id: str = "default",
) -> dict[str, Any]:
    req = AcceptShareRequest(tenant_id=tenant_id, share_id=share_id, user_id=user_id, project_id=project_id)
    with service_context() as service:
        try:
            resp = service.accept_share(req)
        except ShareNotFoundError:
            return {"share_id": share_id, "accepted": False, "status": "share_not_found"}
        except ShareNotVisibleError:
            return {"share_id": share_id, "accepted": False, "status": "forbidden"}
    return resp.model_dump(mode="json")


@mcp.tool(description="Return basic admin statistics.")
def memory_admin_stats(tenant_id: str = "default", user_id: str | None = None, project_id: str | None = None) -> dict[str, Any]:
    req = StatsRequest(tenant_id=tenant_id, user_id=user_id, project_id=project_id)
    with service_context() as service:
        resp = service.stats(req)
    return resp.model_dump(mode="json")


@mcp.tool(description="List memories visible to a user in one project.")
def memory_list_user(
    user_id: str,
    project_id: str,
    tenant_id: str = "default",
    project_ids: list[str] | None = None,
) -> dict[str, Any]:
    req = UserMemoryListRequest(
        tenant_id=tenant_id,
        user_id=user_id,
        project_id=project_id,
        project_ids=project_ids or [],
    )
    with service_context() as service:
        resp = service.list_user_memories(req)
    return resp.model_dump(mode="json")


@mcp.tool(description="User-side insights including heat score and update frequency.")
def memory_user_insights(
    user_id: str,
    project_id: str,
    tenant_id: str = "default",
    project_ids: list[str] | None = None,
    top_n: int = 10,
) -> dict[str, Any]:
    req = UserInsightsRequest(
        tenant_id=tenant_id,
        user_id=user_id,
        project_id=project_id,
        project_ids=project_ids or [],
        top_n=top_n,
    )
    with service_context() as service:
        resp = service.user_insights(req)
    return resp.model_dump(mode="json")


@mcp.tool(description="Admin list memories with filters.")
def memory_admin_list(
    tenant_id: str = "default",
    user_id: str | None = None,
    project_id: str | None = None,
    status: str | None = None,
    visibility: str | None = None,
    limit: int = 500,
) -> dict[str, Any]:
    req = AdminMemoryListRequest(
        tenant_id=tenant_id,
        user_id=user_id,
        project_id=project_id,
        status=status,
        visibility=visibility,
        limit=limit,
    )
    with service_context() as service:
        resp = service.list_admin_memories(req)
    return resp.model_dump(mode="json")


@mcp.tool(description="Admin update memory content/status/visibility.")
def memory_admin_update(
    memory_id: str,
    tenant_id: str = "default",
    title: str | None = None,
    solutions: str | None = None,
    trouble_shooting: str | None = None,
    applicability: list[str] | None = None,
    anti_patterns: list[str] | None = None,
    status: str | None = None,
    visibility: str | None = None,
) -> dict[str, Any]:
    req = AdminMemoryUpdateRequest(
        tenant_id=tenant_id,
        memory_id=memory_id,
        title=title,
        solutions=solutions,
        trouble_shooting=trouble_shooting,
        applicability=applicability,
        anti_patterns=anti_patterns,
        status=status,
        visibility=visibility,
    )
    with service_context() as service:
        try:
            resp = service.admin_update_memory(req)
        except MemoryNotFoundError:
            return {"memory_id": memory_id, "status": "not_found"}
    return resp.model_dump(mode="json")


@mcp.tool(description="List share records for admin/user.")
def memory_share_list(
    tenant_id: str = "default",
    user_id: str | None = None,
    project_id: str | None = None,
    status: str | None = None,
    limit: int = 200,
) -> dict[str, Any]:
    req = ShareListRequest(tenant_id=tenant_id, user_id=user_id, project_id=project_id, status=status, limit=limit)
    with service_context() as service:
        resp = service.list_shares(req)
    return resp.model_dump(mode="json")


@mcp.tool(
    description=(
        "Upload a new private memory experience. "
        "Requires a valid user session token. "
        "Always uploads into the user's dedicated `{user_id}_private_project`. "
        "Visibility is always 'private' and cannot be changed via this tool. "
        "Prefer English titles, commands, and original error text to improve future retrieval quality."
    )
)
def memory_upload(
    title: str,
    solutions: str = "",
    trouble_shooting: str = "",
    tenant_id: str = "default",
    ignore_similar_conflict: bool = False,
    session_token: str | None = None,
) -> dict[str, Any]:
    user_id, resolved_token = _resolve_session_from_input_or_env(session_token, tenant_id)
    if not user_id:
        return {
            "created": False,
            "memory_id": None,
            "status": "unauthorized",
            "user_id": None,
            "reason": "invalid, expired, or missing session token",
        }

    from app.schemas import UserDirectCreateMemoryRequest

    db_module.get_engine()
    db = db_module.SessionLocal()
    try:
        project_id = ensure_private_project(db, tenant_id, user_id)
        db.commit()
    finally:
        db.close()

    req = UserDirectCreateMemoryRequest(
        tenant_id=tenant_id,
        user_id=user_id,
        project_id=project_id,
        title=title,
        solutions=solutions,
        trouble_shooting=trouble_shooting,
        visibility="private",
    )
    with service_context() as service:
        conflict = service.inspect_memory_conflict(
            tenant_id=tenant_id,
            user_id=user_id,
            project_id=project_id,
            title=title,
            solutions=solutions,
            trouble_shooting=trouble_shooting,
        )
        if conflict and conflict["type"] == "title_conflict":
            return _build_memory_conflict_guidance(
                conflict_type="title_conflict",
                conflict_memory=conflict["memory"],
                tool_name="memory_upload",
            )
        if conflict and conflict["type"] == "similar_memory_detected" and not ignore_similar_conflict:
            return _build_memory_conflict_guidance(
                conflict_type="similar_memory_detected",
                conflict_memory=conflict["memory"],
                tool_name="memory_upload",
                retry_args={
                    "session_token": "<same_session_token>",
                    "title": title,
                    "solutions": solutions,
                    "trouble_shooting": trouble_shooting,
                    "tenant_id": tenant_id,
                    "ignore_similar_conflict": True,
                },
            )
        resp = service.user_direct_create_memory(req)
    result = resp.model_dump(mode="json")
    result["user_id"] = user_id
    result["project_id"] = project_id
    return result


@mcp.tool(
    description=(
        "Update one of the authenticated user's existing memories by exact `memory_id`. "
        "Before updating, call `memory_get` first and reorganize the current memory into a new final version."
    )
)
def memory_update(
    memory_id: str,
    title: str | None = None,
    solutions: str | None = None,
    trouble_shooting: str | None = None,
    visibility: str | None = None,
    new_project_id: str | None = None,
    tenant_id: str = "default",
    session_token: str | None = None,
) -> dict[str, Any]:
    user_id, resolved_token = _resolve_session_from_input_or_env(session_token, tenant_id)
    if not user_id:
        return {
            "updated": False,
            "memory_id": memory_id,
            "status": "unauthorized",
            "user_id": None,
            "reason": "invalid, expired, or missing session token",
        }

    owned_memory = _load_owned_memory(memory_id, user_id, tenant_id)
    if not owned_memory:
        return {
            "updated": False,
            "memory_id": memory_id,
            "status": "not_found",
            "user_id": user_id,
            "reason": "memory_not_found_or_not_owned",
        }

    req = UserMemoryUpdateRequest(
        tenant_id=tenant_id,
        user_id=user_id,
        project_id=owned_memory["project_id"],
        memory_id=memory_id,
        title=title,
        solutions=solutions,
        trouble_shooting=trouble_shooting,
        visibility=visibility,
        new_project_id=new_project_id,
    )
    with service_context() as service:
        try:
            resp = service.user_update_memory(req)
        except MemoryNotFoundError:
            return {"updated": False, "memory_id": memory_id, "status": "not_found", "user_id": user_id}
    result = resp.model_dump(mode="json")
    result["updated"] = True
    result["user_id"] = user_id
    return result


@mcp.tool(
    description=(
        "Search visible memory experiences and return lightweight hits only. "
        "Requires a valid user session token. "
        "Search returns only `memory_id`, `title`, and `score` so the caller can first identify the right memory. "
        "Use `memory_get` with a returned `memory_id` to fetch the full content. "
        "Searches across: user's own private memories, group memories in member projects, "
        "memories shared to the user (user-to-user), memories shared to user's projects. "
        "If project_ids is empty/None, searches ALL projects the user belongs to. "
        "If project_ids is specified, searches only those projects (must be a member). "
        "Deprecated memories are always excluded. "
        "Prefer English queries or original English error text for better retrieval hit rate."
    )
)
def memory_search(
    query: str,
    project_ids: list[str] | None = None,
    top_k: int = 5,
    tenant_id: str = "default",
    include_group: bool = True,
    include_shared: bool = True,
    session_token: str | None = None,
) -> dict[str, Any]:
    user_id, resolved_token = _resolve_session_from_input_or_env(session_token, tenant_id)
    if not user_id:
        return {
            "error": "unauthorized",
            "user_id": None,
            "items": [],
            "total": 0,
            "reason": "invalid, expired, or missing session token",
        }

    member_pids = _get_user_project_ids(user_id, tenant_id)
    if not member_pids:
        return {
            "user_id": user_id,
            "searched_projects": [],
            "items": [],
            "total": 0,
            "reason": "user has no project memberships",
        }

    if project_ids:
        member_set = set(member_pids)
        target_pids = [project_id for project_id in project_ids if project_id in member_set]
        if not target_pids:
            return {
                "user_id": user_id,
                "searched_projects": [],
                "items": [],
                "total": 0,
                "reason": "none of the requested projects are accessible",
            }
    else:
        target_pids = member_pids

    top_k_clamped = max(1, min(top_k, 50))

    seen: dict[str, dict[str, Any]] = {}
    with service_context() as service:
        for primary_pid in target_pids:
            req = RetrieveMemoryRequest(
                tenant_id=tenant_id,
                user_id=user_id,
                project_id=primary_pid,
                query=query,
                top_k=top_k_clamped * 3,
                project_ids=[],
                include_group_memories=include_group,
                include_shared_memories=include_shared,
            )
            resp = service.retrieve(req)
            for item in resp.items:
                memory_id = item.memory_id
                item_dict = item.model_dump(mode="json")
                if memory_id not in seen or item.score > seen[memory_id]["score"]:
                    seen[memory_id] = item_dict

    items = sorted(seen.values(), key=lambda item: item["score"], reverse=True)[:top_k_clamped]
    return {
        "user_id": user_id,
        "searched_projects": target_pids,
        "items": [
            {
                "memory_id": item["memory_id"],
                "title": item["title"],
                "score": item["score"],
            }
            for item in items
        ],
        "total": len(items),
    }


@mcp.tool(
    description=(
        "Fetch the full content of one visible memory by exact `memory_id`. "
        "Requires a valid user session token. "
        "Call this after `memory_search` once you decide which memory id you want to inspect."
    )
)
def memory_get(
    memory_id: str,
    tenant_id: str = "default",
    session_token: str | None = None,
) -> dict[str, Any]:
    user_id, resolved_token = _resolve_session_from_input_or_env(session_token, tenant_id)
    if not user_id:
        return {
            "memory_id": memory_id,
            "status": "unauthorized",
            "user_id": None,
            "reason": "invalid, expired, or missing session token",
        }

    member_pids = _get_user_project_ids(user_id, tenant_id)
    if not member_pids:
        return {
            "memory_id": memory_id,
            "status": "not_found_or_not_visible",
            "user_id": user_id,
            "reason": "user has no project memberships",
        }

    with service_context() as service:
        candidate = service.get_visible_memory(
            tenant_id=tenant_id,
            user_id=user_id,
            memory_id=memory_id,
            project_ids=member_pids,
        )

    if not candidate:
        return {
            "memory_id": memory_id,
            "status": "not_found_or_not_visible",
            "user_id": user_id,
        }

    memory = candidate.memory
    return {
        "memory_id": memory.id,
        "status": "ok",
        "user_id": user_id,
        "project_id": memory.project_id,
        "owner_user_id": memory.user_id,
        "title": memory.title,
        "solutions": memory.solutions or "",
        "trouble_shooting": memory.trouble_shooting or "",
        "applicability": list(memory.applicability or []),
        "anti_patterns": list(memory.anti_patterns or []),
        "visibility": memory.visibility,
        "rating": memory.rating,
        "confidence": round(memory.confidence, 4),
        "version": memory.version,
        "read_only": candidate.read_only,
        "from_share_id": candidate.from_share_id,
        "updated_at": memory.updated_at.isoformat(),
    }


def main() -> None:
    db_module.initialize_database(db_module.Base.metadata)
    transport = os.getenv("MCP_TRANSPORT", "stdio").strip().lower()
    if transport == "sse":
        host = os.getenv("MCP_HOST", "127.0.0.1")
        port = int(os.getenv("MCP_PORT", "8001"))
        mcp.run(transport="sse", host=host, port=port)
        return
    mcp.run(transport="stdio")


if __name__ == "__main__":
    main()
