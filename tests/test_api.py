from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.orm import Session as SaSession

from app.db import get_engine
from app.main import app
from app.models import MemoryEmbedding, MemoryItem, ProjectConfig, ProjectMember
from app.projects import private_project_id_for_user


ADMIN_HEADERS = {"X-Admin-Key": "admin-change-me"}


def _draft_payload(user_id: str, project_id: str, session_id: str) -> dict:
    return {
        "session_context": {
            "tenant_id": "default",
            "user_id": user_id,
            "project_id": project_id,
            "session_id": session_id,
            "conversation_window": [
                {"role": "user", "content": "pip install fails with module not found"},
                {"role": "assistant", "content": "share the traceback"},
            ],
            "tool_trace": [
                {
                    "command": "pip install -r requirements.txt",
                    "error": "ModuleNotFoundError: No module named 'x'",
                    "exit_code": 1,
                    "changed_files": ["requirements.txt"],
                }
            ],
        }
    }


def test_full_memory_flow() -> None:
    user_id = "test-user-1"
    project_id = "test-project-1"

    with TestClient(app) as client:
        draft_resp = client.post("/v1/memory/draft", json=_draft_payload(user_id, project_id, "s1"))
        assert draft_resp.status_code == 200
        draft_data = draft_resp.json()
        draft_id = draft_data["draft_id"]

        commit_resp = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "draft_id": draft_id,
                "user_rating": 4,
            },
        )
        assert commit_resp.status_code == 200
        commit_data = commit_resp.json()
        assert commit_data["committed"] is True
        memory_id = commit_data["memory_id"]
        assert memory_id

        retrieve_resp = client.post(
            "/v1/memory/retrieve",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "query": "module not found while pip install",
                "top_k": 3,
            },
        )
        assert retrieve_resp.status_code == 200
        items = retrieve_resp.json()["items"]
        assert items
        assert any(item["memory_id"] == memory_id for item in items)

        feedback_resp = client.post(
            "/v1/memory/feedback",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "memory_id": memory_id,
                "useful": True,
                "score": 5,
            },
        )
        assert feedback_resp.status_code == 200
        feedback_data = feedback_resp.json()
        assert feedback_data["status"] in {"active", "deprecated"}


def test_low_rating_skip_commit() -> None:
    user_id = "test-user-2"
    project_id = "test-project-2"

    with TestClient(app) as client:
        draft_resp = client.post("/v1/memory/draft", json=_draft_payload(user_id, project_id, "s2"))
        assert draft_resp.status_code == 200
        draft_id = draft_resp.json()["draft_id"]

        commit_resp = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "draft_id": draft_id,
                "user_rating": 1,
            },
        )
        assert commit_resp.status_code == 200
        body = commit_resp.json()
        assert body["committed"] is False
        assert body["action"] == "skipped"


def test_finalize_endpoint_auto_commit() -> None:
    user_id = "test-user-3"
    project_id = "test-project-3"

    payload = _draft_payload(user_id, project_id, "s3")
    payload["auto_commit"] = True
    payload["user_rating"] = 4

    with TestClient(app) as client:
        finalize_resp = client.post("/v1/memory/session/finalize", json=payload)
        assert finalize_resp.status_code == 200
        data = finalize_resp.json()
        assert "draft" in data
        assert data["commit"] is not None
        assert data["commit"]["committed"] is True


def test_admin_endpoint_requires_admin_key() -> None:
    with TestClient(app) as client:
        no_key_resp = client.post("/v1/admin/stats", json={"tenant_id": "default"})
        assert no_key_resp.status_code == 401

        ok_resp = client.post("/v1/admin/stats", json={"tenant_id": "default"}, headers=ADMIN_HEADERS)
        assert ok_resp.status_code == 200


def test_user_bootstrap_endpoint() -> None:
    with TestClient(app) as client:
        resp = client.post(
            "/v1/user/bootstrap",
            json={
                "tenant_id": "default",
                "user_id": "bootstrap-user",
                "preferred_project_id": "demo-project",
            },
        )
        assert resp.status_code == 200
        body = resp.json()
        assert body["verified"] is True
        assert body["user_id"] == "bootstrap-user"
        assert body["selected_project_id"] == "demo-project"
        assert "project_ids" in body
        assert "user_options" in body


def test_register_endpoint_creates_private_project() -> None:
    user_id = "bootstrap-private-user"

    with TestClient(app) as client:
        resp = client.post(
            "/v1/auth/register",
            json={"tenant_id": "default", "user_id": user_id, "password": "pass1234"},
        )
        assert resp.status_code == 200
        assert resp.json()["registered"] is True

    private_project_id = private_project_id_for_user(user_id)
    db = SaSession(get_engine())
    try:
        config = db.scalar(
            select(ProjectConfig)
            .where(ProjectConfig.tenant_id == "default")
            .where(ProjectConfig.project_id == private_project_id)
        )
        member = db.scalar(
            select(ProjectMember)
            .where(ProjectMember.tenant_id == "default")
            .where(ProjectMember.project_id == private_project_id)
            .where(ProjectMember.user_id == user_id)
        )
        assert config is not None
        assert member is not None
        assert member.role == "admin"
    finally:
        db.close()


def test_admin_bootstrap_requires_admin_key() -> None:
    with TestClient(app) as client:
        no_key_resp = client.post("/v1/admin/bootstrap", json={"tenant_id": "default"})
        assert no_key_resp.status_code == 401

        ok_resp = client.post("/v1/admin/bootstrap", json={"tenant_id": "default"}, headers=ADMIN_HEADERS)
        assert ok_resp.status_code == 200
        body = ok_resp.json()
        assert "project_ids" in body
        assert "user_ids" in body
        assert "memories" in body


def test_admin_embedding_spaces_and_preview_skip_existing() -> None:
    user_id = "embed-admin-user"
    project_id = "embed-admin-project"

    with TestClient(app) as client:
        draft_resp = client.post("/v1/memory/draft", json=_draft_payload(user_id, project_id, "embed-s1"))
        draft_id = draft_resp.json()["draft_id"]
        commit_resp = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "draft_id": draft_id,
                "user_rating": 4,
            },
        )
        memory_id = commit_resp.json()["memory_id"]

        spaces_resp = client.post(
            "/v1/admin/embedding/spaces/list",
            json={"tenant_id": "default"},
            headers=ADMIN_HEADERS,
        )
        assert spaces_resp.status_code == 200
        items = spaces_resp.json()["items"]
        assert items
        default_space = next(item for item in items if item["is_default_write"])

        preview = client.post(
            "/v1/admin/embedding/rebuild/preview",
            json={"tenant_id": "default", "memory_ids": [memory_id], "space_id": default_space["space_id"]},
            headers=ADMIN_HEADERS,
        )
        assert preview.status_code == 200
        body = preview.json()
        assert body["rebuild_count"] == 0
        assert body["skipped_count"] == 1
        assert body["items"][0]["reason"] == "same_hash_active_exists"


def test_admin_embedding_preview_detects_content_change_and_rebuilds() -> None:
    user_id = "embed-change-user"
    project_id = "embed-change-project"

    with TestClient(app) as client:
        draft_resp = client.post("/v1/memory/draft", json=_draft_payload(user_id, project_id, "embed-s2"))
        draft_id = draft_resp.json()["draft_id"]
        commit_resp = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "draft_id": draft_id,
                "user_rating": 4,
            },
        )
        memory_id = commit_resp.json()["memory_id"]

        db = SaSession(get_engine())
        try:
            memory = db.scalar(select(MemoryItem).where(MemoryItem.id == memory_id))
            assert memory is not None
            memory.title = "changed title after embedding"
            db.commit()
        finally:
            db.close()

        preview = client.post(
            "/v1/admin/embedding/rebuild/preview",
            json={"tenant_id": "default", "memory_ids": [memory_id]},
            headers=ADMIN_HEADERS,
        )
        assert preview.status_code == 200
        assert preview.json()["rebuild_count"] == 1
        assert preview.json()["items"][0]["reason"] == "content_changed_since_last_embedding"

        rebuild = client.post(
            "/v1/admin/embedding/rebuild",
            json={"tenant_id": "default", "memory_ids": [memory_id]},
            headers=ADMIN_HEADERS,
        )
        assert rebuild.status_code == 200
        assert rebuild.json()["rebuilt_count"] == 1

        db = SaSession(get_engine())
        try:
            row = db.scalar(select(MemoryEmbedding).where(MemoryEmbedding.memory_id == memory_id).where(MemoryEmbedding.status == "active"))
            assert row is not None
        finally:
            db.close()


def test_admin_embedding_rebuild_force_rebuilds_even_when_current() -> None:
    user_id = "embed-force-user"
    project_id = "embed-force-project"

    with TestClient(app) as client:
        draft_resp = client.post("/v1/memory/draft", json=_draft_payload(user_id, project_id, "embed-s3"))
        draft_id = draft_resp.json()["draft_id"]
        commit_resp = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "draft_id": draft_id,
                "user_rating": 4,
            },
        )
        memory_id = commit_resp.json()["memory_id"]

        rebuild = client.post(
            "/v1/admin/embedding/rebuild",
            json={"tenant_id": "default", "memory_ids": [memory_id], "force": True},
            headers=ADMIN_HEADERS,
        )
        assert rebuild.status_code == 200
        body = rebuild.json()
        assert body["rebuilt_count"] == 1
        assert body["items"][0]["reason"] == "rebuilt"


def test_missing_resources_and_invalid_share_mode_are_mapped() -> None:
    with TestClient(app) as client:
        missing_draft = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": "nobody",
                "project_id": "demo-project",
                "draft_id": "missing-draft",
                "user_rating": 4,
            },
        )
        assert missing_draft.status_code == 404
        assert missing_draft.json()["detail"] == "draft not found"

        missing_memory = client.post(
            "/v1/memory/feedback",
            json={
                "tenant_id": "default",
                "user_id": "nobody",
                "project_id": "demo-project",
                "memory_id": "missing-memory",
                "useful": True,
                "score": 5,
            },
        )
        assert missing_memory.status_code == 404
        assert missing_memory.json()["detail"] == "memory not found"

        invalid_share = client.post(
            "/v1/memory/share",
            json={
                "tenant_id": "default",
                "memory_id": "missing-memory",
                "from_user_id": "user-a",
                "to_user_id": "user-b",
                "mode": "copy",
            },
        )
        assert invalid_share.status_code == 404
        assert invalid_share.json()["detail"] == "source memory not found"


def test_share_revoke_and_dismiss_endpoints() -> None:
    owner = "share-owner-api"
    member = "share-member-api"
    project = "share-project-api"

    with TestClient(app) as client:
        draft_resp = client.post("/v1/memory/draft", json=_draft_payload(owner, project, "share-api-s1"))
        draft_id = draft_resp.json()["draft_id"]
        commit_resp = client.post(
            "/v1/memory/commit",
            json={"tenant_id": "default", "user_id": owner, "project_id": project, "draft_id": draft_id, "user_rating": 4},
        )
        memory_id = commit_resp.json()["memory_id"]

        share_resp = client.post(
            "/v1/memory/share",
            json={"tenant_id": "default", "memory_id": memory_id, "from_user_id": owner, "to_user_id": member, "mode": "readonly"},
        )
        share_id = share_resp.json()["share_id"]

        dismiss_resp = client.post(
            "/v1/memory/share/dismiss",
            json={"tenant_id": "default", "share_id": share_id, "user_id": member, "project_id": project},
        )
        assert dismiss_resp.status_code == 200
        assert dismiss_resp.json()["dismissed"] is True

        share_resp_2 = client.post(
            "/v1/memory/share",
            json={"tenant_id": "default", "memory_id": memory_id, "from_user_id": owner, "to_user_id": member, "mode": "readonly"},
        )
        share_id_2 = share_resp_2.json()["share_id"]

        revoke_resp = client.post(
            "/v1/memory/share/revoke",
            json={"tenant_id": "default", "share_id": share_id_2, "requester_user_id": owner},
        )
        assert revoke_resp.status_code == 200
        assert revoke_resp.json()["revoked"] is True


def test_user_update_endpoint() -> None:
    user_id = "user-update-api"
    project_id = "user-update-project"

    with TestClient(app) as client:
        draft_resp = client.post("/v1/memory/draft", json=_draft_payload(user_id, project_id, "update-s1"))
        draft_id = draft_resp.json()["draft_id"]
        commit_resp = client.post(
            "/v1/memory/commit",
            json={"tenant_id": "default", "user_id": user_id, "project_id": project_id, "draft_id": draft_id, "user_rating": 4},
        )
        memory_id = commit_resp.json()["memory_id"]

        update_resp = client.post(
            "/v1/memory/user/update",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "memory_id": memory_id,
                "title": "更新后的标题",
                "solutions": "解决方案内容",
                "trouble_shooting": "排查过程",
                "visibility": "group",
            },
        )
        assert update_resp.status_code == 200
        assert update_resp.json()["visibility"] == "group"

        list_resp = client.post(
            "/v1/memory/list/user",
            json={"tenant_id": "default", "user_id": user_id, "project_id": project_id, "include_deprecated": True},
        )
        items = list_resp.json()["items"]
        updated = next(item for item in items if item["memory_id"] == memory_id)
        assert updated["title"] == "更新后的标题"
        assert updated["solutions"] == "解决方案内容"


def test_register_login_session_logout_flow() -> None:
    with TestClient(app) as client:
        register = client.post(
            "/v1/auth/register",
            json={"tenant_id": "default", "user_id": "auth-user", "password": "secret-123"},
        )
        assert register.status_code == 200
        register_body = register.json()
        assert register_body["registered"] is True
        token = register_body["session_token"]
        assert token

        session = client.post("/v1/auth/session", json={"tenant_id": "default", "session_token": token})
        assert session.status_code == 200
        assert session.json()["authenticated"] is True
        assert session.json()["user_id"] == "auth-user"

        logout = client.post("/v1/auth/logout", json={"tenant_id": "default", "session_token": token})
        assert logout.status_code == 200
        assert logout.json()["logged_out"] is True

        session_after = client.post("/v1/auth/session", json={"tenant_id": "default", "session_token": token})
        assert session_after.status_code == 200
        assert session_after.json()["authenticated"] is False

        login = client.post(
            "/v1/auth/login",
            json={"tenant_id": "default", "user_id": "auth-user", "password": "secret-123"},
        )
        assert login.status_code == 200
        assert login.json()["authenticated"] is True


def test_duplicate_title_overwrite_delete_and_restore() -> None:
    user_id = "title-merge-user"
    project_id = "title-merge-project"

    card_v1 = {
        "title": "重复标题经验",
        "solutions": "first version solution",
        "trouble_shooting": "first version notes",
        "applicability": ["p"],
        "anti_patterns": ["none"],
        "confidence": 0.6,
    }
    card_v2 = {
        "title": "重复标题经验",
        "solutions": "second version solution",
        "trouble_shooting": "second version notes",
        "applicability": ["p"],
        "anti_patterns": ["none"],
        "confidence": 0.7,
    }

    with TestClient(app) as client:
        draft_1 = client.post("/v1/memory/draft", json=_draft_payload(user_id, project_id, "same-title-s1"))
        assert draft_1.status_code == 200
        draft_1_id = draft_1.json()["draft_id"]

        commit_1 = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "draft_id": draft_1_id,
                "user_rating": 5,
                "edited_content": card_v1,
            },
        )
        assert commit_1.status_code == 200
        memory_id = commit_1.json()["memory_id"]
        assert memory_id

        draft_2 = client.post("/v1/memory/draft", json=_draft_payload(user_id, project_id, "same-title-s2"))
        assert draft_2.status_code == 200
        draft_2_id = draft_2.json()["draft_id"]

        commit_2 = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "draft_id": draft_2_id,
                "user_rating": 5,
                "edited_content": card_v2,
            },
        )
        assert commit_2.status_code == 200
        commit_2_data = commit_2.json()
        assert commit_2_data["committed"] is False
        assert commit_2_data["action"] == "confirmation_required"
        assert commit_2_data["reason"] == "title_conflict"
        assert commit_2_data["conflict_memory"]["memory_id"] == memory_id

        confirm_update = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "draft_id": draft_2_id,
                "user_rating": 5,
                "edited_content": card_v2,
                "confirm_existing_memory_id": memory_id,
            },
        )
        assert confirm_update.status_code == 200
        confirm_update_data = confirm_update.json()
        assert confirm_update_data["memory_id"] == memory_id
        assert confirm_update_data["action"] == "confirmed_update"

        delete_resp = client.post(
            "/v1/memory/user/delete",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "memory_id": memory_id,
            },
        )
        assert delete_resp.status_code == 200
        assert delete_resp.json()["deleted"] is True

        retrieve_deleted = client.post(
            "/v1/memory/retrieve",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "query": "second version solution",
                "top_k": 10,
            },
        )
        assert retrieve_deleted.status_code == 200
        assert all(item["memory_id"] != memory_id for item in retrieve_deleted.json()["items"])

        restore_resp = client.post(
            "/v1/memory/user/restore",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "memory_id": memory_id,
            },
        )
        assert restore_resp.status_code == 200
        assert restore_resp.json()["restored"] is True

        retrieve_restored = client.post(
            "/v1/memory/retrieve",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "query": "first version solution",
                "top_k": 10,
            },
        )
        assert retrieve_restored.status_code == 200
        assert any(item["memory_id"] == memory_id for item in retrieve_restored.json()["items"])


def test_user_direct_create_title_conflict_requires_confirmation() -> None:
    user_id = "direct-title-user"
    project_id = "direct-title-project"

    with TestClient(app) as client:
        first = client.post(
            "/v1/memory/user/create",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "title": "重复标题直接上传",
                "solutions": "first solution",
                "trouble_shooting": "first troubleshooting",
                "visibility": "private",
            },
        )
        assert first.status_code == 200
        memory_id = first.json()["memory_id"]

        conflict = client.post(
            "/v1/memory/user/create",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "title": "重复标题直接上传",
                "solutions": "second solution",
                "trouble_shooting": "second troubleshooting",
                "visibility": "private",
            },
        )
        assert conflict.status_code == 200
        conflict_data = conflict.json()
        assert conflict_data["created"] is False
        assert conflict_data["status"] == "confirmation_required"
        assert conflict_data["reason"] == "title_conflict"
        assert conflict_data["conflict_memory"]["memory_id"] == memory_id

        confirmed = client.post(
            "/v1/memory/user/create",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "title": "重复标题直接上传",
                "solutions": "second solution",
                "trouble_shooting": "second troubleshooting",
                "visibility": "private",
                "confirm_existing_memory_id": memory_id,
            },
        )
        assert confirmed.status_code == 200
        confirmed_data = confirmed.json()
        assert confirmed_data["created"] is True
        assert confirmed_data["memory_id"] == memory_id
        assert confirmed_data["action"] == "confirmed_update"


def test_user_draft_list_and_delete_endpoints() -> None:
    user_id = "draft-box-user"
    project_id = "draft-box-project"

    with TestClient(app) as client:
        first = client.post("/v1/memory/draft", json=_draft_payload(user_id, project_id, "draft-box-s1"))
        second = client.post("/v1/memory/draft", json=_draft_payload(user_id, project_id, "draft-box-s2"))
        assert first.status_code == 200
        assert second.status_code == 200

        draft_list = client.post(
            "/v1/memory/draft/list",
            json={"tenant_id": "default", "user_id": user_id, "project_id": project_id},
        )
        assert draft_list.status_code == 200
        items = draft_list.json()["items"]
        assert len(items) >= 2
        draft_ids = {item["draft_id"] for item in items}
        assert first.json()["draft_id"] in draft_ids
        assert second.json()["draft_id"] in draft_ids

        delete_resp = client.post(
            "/v1/memory/draft/delete",
            json={"tenant_id": "default", "user_id": user_id, "draft_id": first.json()["draft_id"]},
        )
        assert delete_resp.status_code == 200
        assert delete_resp.json()["deleted"] is True

        draft_list_after = client.post(
            "/v1/memory/draft/list",
            json={"tenant_id": "default", "user_id": user_id, "project_id": project_id},
        )
        assert draft_list_after.status_code == 200
        remaining_ids = {item["draft_id"] for item in draft_list_after.json()["items"]}
        assert first.json()["draft_id"] not in remaining_ids
