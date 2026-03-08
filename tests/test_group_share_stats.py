from fastapi.testclient import TestClient
from uuid import uuid4

from app.main import app

ADMIN_HEADERS = {"X-Admin-Key": "admin-change-me"}


def _make_draft(client: TestClient, user_id: str, project_id: str, session_id: str, error_text: str) -> str:
    resp = client.post(
        "/v1/memory/draft",
        json={
            "session_context": {
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "session_id": session_id,
                "conversation_window": [
                    {"role": "user", "content": f"Need help: {error_text}"},
                    {"role": "assistant", "content": "collect trace"},
                ],
                "tool_trace": [
                    {
                        "command": "pytest -q",
                        "error": error_text,
                        "exit_code": 1,
                        "changed_files": ["app/main.py"],
                    }
                ],
            }
        },
    )
    assert resp.status_code == 200
    return resp.json()["draft_id"]


def test_project_filter_and_shared_accept_flow() -> None:
    with TestClient(app) as client:
        owner = "project-owner"
        member = "project-member"
        project = "project-scope"

        draft_id = _make_draft(client, owner, project, "project-session-1", "EACCES: permission denied")
        commit_resp = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": owner,
                "project_id": project,
                "draft_id": draft_id,
                "user_rating": 4,
                "visibility": "group",
            },
        )
        assert commit_resp.status_code == 200
        project_memory_id = commit_resp.json()["memory_id"]

        retrieve_member = client.post(
            "/v1/memory/retrieve",
            json={
                "tenant_id": "default",
                "user_id": member,
                "project_id": project,
                "query": "permission denied",
                "project_ids": [project],
                "top_k": 5,
            },
        )
        assert retrieve_member.status_code == 200
        assert any(item["memory_id"] == project_memory_id for item in retrieve_member.json()["items"])

        retrieve_without_project_scope = client.post(
            "/v1/memory/retrieve",
            json={
                "tenant_id": "default",
                "user_id": member,
                "project_id": project,
                "query": "permission denied",
                "project_ids": [project],
                "top_k": 5,
                "include_group_memories": False,
                "include_shared_memories": False,
            },
        )
        assert retrieve_without_project_scope.status_code == 200
        assert all(item["memory_id"] != project_memory_id for item in retrieve_without_project_scope.json()["items"])

        bookmark_resp = client.post(
            "/v1/memory/bookmark",
            json={
                "tenant_id": "default",
                "user_id": member,
                "project_id": project,
                "memory_id": project_memory_id,
            },
        )
        assert bookmark_resp.status_code == 200
        assert bookmark_resp.json()["bookmarked"] is True

        stats_resp = client.post(
            "/v1/admin/stats",
            json={"tenant_id": "default", "project_id": project},
            headers=ADMIN_HEADERS,
        )
        assert stats_resp.status_code == 200
        stats = stats_resp.json()
        assert stats["total_projects"] >= 1
        assert stats["group_memories"] >= 1


def test_project_share_accept_keeps_visibility_for_other_users() -> None:
    with TestClient(app) as client:
        suffix = uuid4().hex[:8]
        owner = f"project-share-owner-{suffix}"
        member_1 = f"project-share-member-1-{suffix}"
        member_2 = f"project-share-member-2-{suffix}"
        project = f"project-share-project-{suffix}"

        private_draft_id = _make_draft(client, owner, project, "project-share-session-1", "TLS handshake timeout")
        commit_private_resp = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": owner,
                "project_id": project,
                "draft_id": private_draft_id,
                "user_rating": 5,
                "visibility": "private",
            },
        )
        assert commit_private_resp.status_code == 200
        private_memory_id = commit_private_resp.json()["memory_id"]

        project_share_resp = client.post(
            "/v1/memory/share",
            json={
                "tenant_id": "default",
                "memory_id": private_memory_id,
                "from_user_id": owner,
                "to_project_id": project,
                "mode": "readonly",
            },
        )
        assert project_share_resp.status_code == 200
        share_id = project_share_resp.json()["share_id"]

        for user_id in (member_1, member_2):
            pre_list = client.post(
                "/v1/memory/share/list",
                json={"tenant_id": "default", "user_id": user_id, "project_id": project, "limit": 50},
            )
            assert pre_list.status_code == 200
            assert any(item["share_id"] == share_id for item in pre_list.json()["items"])

        accept_1 = client.post(
            "/v1/memory/share/accept",
            json={"tenant_id": "default", "share_id": share_id, "user_id": member_1, "project_id": project},
        )
        assert accept_1.status_code == 200
        assert accept_1.json()["accepted"] is True
        cloned_1 = accept_1.json()["memory_id"]

        list_m1_after = client.post(
            "/v1/memory/share/list",
            json={"tenant_id": "default", "user_id": member_1, "project_id": project, "limit": 50},
        )
        assert list_m1_after.status_code == 200
        assert all(item["share_id"] != share_id for item in list_m1_after.json()["items"])

        list_m2_after = client.post(
            "/v1/memory/share/list",
            json={"tenant_id": "default", "user_id": member_2, "project_id": project, "limit": 50},
        )
        assert list_m2_after.status_code == 200
        assert any(item["share_id"] == share_id for item in list_m2_after.json()["items"])

        accept_2 = client.post(
            "/v1/memory/share/accept",
            json={"tenant_id": "default", "share_id": share_id, "user_id": member_2, "project_id": project},
        )
        assert accept_2.status_code == 200
        assert accept_2.json()["accepted"] is True
        cloned_2 = accept_2.json()["memory_id"]
        assert cloned_1 != cloned_2


def test_share_revoke_and_dismiss_flow() -> None:
    with TestClient(app) as client:
        suffix = uuid4().hex[:8]
        owner = f"revoke-owner-{suffix}"
        member = f"revoke-member-{suffix}"
        project = f"revoke-project-{suffix}"

        draft_id = _make_draft(client, owner, project, "revoke-session-1", "socket timeout")
        memory_id = client.post(
            "/v1/memory/commit",
            json={"tenant_id": "default", "user_id": owner, "project_id": project, "draft_id": draft_id, "user_rating": 4},
        ).json()["memory_id"]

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

        second_share = client.post(
            "/v1/memory/share",
            json={"tenant_id": "default", "memory_id": memory_id, "from_user_id": owner, "to_user_id": member, "mode": "readonly"},
        ).json()["share_id"]
        revoke_resp = client.post(
            "/v1/memory/share/revoke",
            json={"tenant_id": "default", "share_id": second_share, "requester_user_id": owner},
        )
        assert revoke_resp.status_code == 200
        assert revoke_resp.json()["revoked"] is True


def test_cross_project_share_is_retrievable() -> None:
    with TestClient(app) as client:
        suffix = uuid4().hex[:8]
        owner = f"cross-owner-{suffix}"
        member = f"cross-member-{suffix}"
        project_a = f"project-a-{suffix}"
        project_b = f"project-b-{suffix}"

        draft_id = _make_draft(client, owner, project_a, f"cross-session-{suffix}", "ImportError: cannot import name X")
        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": owner,
                "project_id": project_a,
                "draft_id": draft_id,
                "user_rating": 4,
                "visibility": "private",
            },
        )
        assert commit.status_code == 200
        memory_id = commit.json()["memory_id"]

        share = client.post(
            "/v1/memory/share",
            json={
                "tenant_id": "default",
                "memory_id": memory_id,
                "from_user_id": owner,
                "to_project_id": project_b,
            },
        )
        assert share.status_code == 200

        retrieve = client.post(
            "/v1/memory/retrieve",
            json={
                "tenant_id": "default",
                "user_id": member,
                "project_id": project_b,
                "query": "ImportError cannot import name",
                "top_k": 5,
                "include_shared_memories": True,
            },
        )
        assert retrieve.status_code == 200
        assert any(item["memory_id"] == memory_id for item in retrieve.json()["items"])
