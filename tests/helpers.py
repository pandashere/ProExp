from uuid import uuid4

ADMIN_HEADERS = {"X-Admin-Key": "admin-change-me"}


def unique_name(prefix: str) -> str:
    return f"{prefix}-{uuid4().hex[:8]}"


def draft_payload(
    *,
    tenant_id: str,
    user_id: str,
    project_id: str,
    session_id: str,
    question: str,
    error: str,
    changed_files: list[str] | None = None,
) -> dict:
    return {
        "session_context": {
            "tenant_id": tenant_id,
            "user_id": user_id,
            "project_id": project_id,
            "session_id": session_id,
            "conversation_window": [
                {"role": "user", "content": question},
                {"role": "assistant", "content": "share the traceback"},
            ],
            "tool_trace": [
                {
                    "command": "pytest -q",
                    "error": error,
                    "exit_code": 1,
                    "changed_files": changed_files or ["requirements.txt"],
                }
            ],
        }
    }


def make_draft(
    client,
    *,
    tenant_id: str,
    user_id: str,
    project_id: str,
    session_id: str,
    question: str,
    error: str,
) -> str:
    response = client.post(
        "/v1/memory/draft",
        json=draft_payload(
            tenant_id=tenant_id,
            user_id=user_id,
            project_id=project_id,
            session_id=session_id,
            question=question,
            error=error,
        ),
    )
    assert response.status_code == 200
    return response.json()["draft_id"]


def commit_memory(
    client,
    *,
    tenant_id: str,
    user_id: str,
    project_id: str,
    draft_id: str,
    user_rating: int = 5,
    visibility: str = "private",
    edited_content: dict | None = None,
) -> dict:
    response = client.post(
        "/v1/memory/commit",
        json={
            "tenant_id": tenant_id,
            "user_id": user_id,
            "project_id": project_id,
            "draft_id": draft_id,
            "user_rating": user_rating,
            "visibility": visibility,
            "edited_content": edited_content,
        },
    )
    assert response.status_code == 200
    return response.json()
