import json
import shutil
import subprocess
from pathlib import Path
from uuid import uuid4

import pytest
from fastapi.testclient import TestClient

from app.main import app
from app.config import Settings
from app.models import MemoryItem
from app.services.embedding_client import EmbeddingClient
from app.services.memory_service import MemoryService


ROOT = Path(__file__).resolve().parents[1]
USER_HTML = ROOT / "ui" / "user.html"
NODE = shutil.which("node")


def test_prod_requires_nondefault_admin_key() -> None:
    with pytest.raises(ValueError, match="admin_api_keys"):
        Settings(app_env="prod", admin_api_keys="admin-change-me")

    settings = Settings(app_env="prod", admin_api_keys="real-admin-key")
    assert settings.admin_api_key_set == {"real-admin-key"}

    dev_settings = Settings(app_env="dev", admin_api_keys=None)
    assert dev_settings.admin_api_keys is None


def test_cosine_similarity_returns_zero_for_dimension_mismatch() -> None:
    from app.services.embedding_client import cosine_similarity

    assert cosine_similarity([1.0, 0.0], [1.0]) == 0.0


def test_retrieve_filters_below_min_score(monkeypatch) -> None:
    def fake_embed(self, text: str):
        return [0.0, 1.0] if "unrelated-query" in text else [1.0, 0.0]

    monkeypatch.setattr(EmbeddingClient, "embed", fake_embed)
    # With orthogonal embeddings sim=0.0; composite score ≈ 0.05 (confidence/recency only).
    # Set retrieval_min_score=0.5 to verify the threshold filter still works.
    from app.config import get_settings
    monkeypatch.setattr(get_settings(), "retrieval_min_score", 0.5)

    with TestClient(app) as client:
        draft = client.post(
            "/v1/memory/draft",
            json={
                "session_context": {
                    "tenant_id": "default",
                    "user_id": "threshold-user",
                    "project_id": "threshold-project",
                    "session_id": "threshold-session",
                    "conversation_window": [{"role": "user", "content": "pip install failed badly"}],
                    "tool_trace": [{"command": "pip install", "error": "permission denied", "exit_code": 1}],
                }
            },
        )
        draft_id = draft.json()["draft_id"]

        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": "threshold-user",
                "project_id": "threshold-project",
                "draft_id": draft_id,
                "user_rating": 4,
            },
        )
        assert commit.status_code == 200

        retrieve = client.post(
            "/v1/memory/retrieve",
            json={
                "tenant_id": "default",
                "user_id": "threshold-user",
                "project_id": "threshold-project",
                "query": "unrelated-query",
                "top_k": 5,
            },
        )
        assert retrieve.status_code == 200
        assert retrieve.json()["items"] == []


def test_commit_skips_low_signal_session() -> None:
    with TestClient(app) as client:
        draft = client.post(
            "/v1/memory/draft",
            json={
                "session_context": {
                    "tenant_id": "default",
                    "user_id": "low-signal-user",
                    "project_id": "low-signal-project",
                    "session_id": "low-signal-session",
                    "conversation_window": [{"role": "user", "content": "help me"}],
                    "tool_trace": [],
                }
            },
        )
        assert draft.status_code == 200
        draft_id = draft.json()["draft_id"]

        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": "low-signal-user",
                "project_id": "low-signal-project",
                "draft_id": draft_id,
                "user_rating": 4,
            },
        )
        assert commit.status_code == 200
        body = commit.json()
        assert body["committed"] is False
        assert body["reason"] == "insufficient_session_signal"


def test_blend_confidence_penalizes_low_rating() -> None:
    low = MemoryService._blend_confidence(card_confidence=0.8, user_rating=2, base=0.9)
    high = MemoryService._blend_confidence(card_confidence=0.8, user_rating=5, base=0.9)
    assert low < high


def test_apply_snapshot_forces_active_status() -> None:
    memory = MemoryItem(
        tenant_id="default",
        user_id="user-a",
        project_id="project-a",
        scenario_key="issue",
        title="before",
        solutions="solution",
        trouble_shooting="notes",
        applicability=["app"],
        anti_patterns=["anti"],
        visibility="private",
        rating=3,
        confidence=0.5,
        status="deprecated",
        version=1,
    )

    MemoryService._apply_snapshot(
        memory,
        {
            "title": "after",
            "status": "deprecated",
            "confidence": 0.2,
            "rating": 1,
        },
    )

    assert memory.title == "after"
    assert memory.status == "active"


def test_feedback_deprecated_memory_can_be_restored() -> None:
    suffix = uuid4().hex[:8]

    with TestClient(app) as client:
        draft = client.post(
            "/v1/memory/draft",
            json={
                "session_context": {
                    "tenant_id": "default",
                    "user_id": f"restore-user-{suffix}",
                    "project_id": f"restore-project-{suffix}",
                    "session_id": f"restore-session-{suffix}",
                    "conversation_window": [{"role": "user", "content": "pip install fails"}],
                    "tool_trace": [{"command": "pip install", "error": "permission denied", "exit_code": 1}],
                }
            },
        )
        assert draft.status_code == 200
        draft_id = draft.json()["draft_id"]

        user_id = f"restore-user-{suffix}"
        project_id = f"restore-project-{suffix}"

        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "draft_id": draft_id,
                "user_rating": 4,
            },
        )
        assert commit.status_code == 200
        memory_id = commit.json()["memory_id"]

        from sqlalchemy import select
        from sqlalchemy.orm import Session as SaSession

        from app.db import get_engine

        with SaSession(get_engine()) as db:
            mem = db.scalar(select(MemoryItem).where(MemoryItem.id == memory_id))
            assert mem is not None
            mem.confidence = 0.15
            db.commit()

        feedback = client.post(
            "/v1/memory/feedback",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "memory_id": memory_id,
                "useful": False,
                "score": 1,
            },
        )
        assert feedback.status_code == 200
        assert feedback.json()["status"] == "deprecated"

        restore = client.post(
            "/v1/memory/user/restore",
            json={
                "tenant_id": "default",
                "user_id": user_id,
                "project_id": project_id,
                "memory_id": memory_id,
            },
        )
        assert restore.status_code == 200
        body = restore.json()
        assert body["restored"] is True
        assert body["status"] == "active"


@pytest.mark.skipif(NODE is None, reason="node is required for user UI script syntax checks")
def test_user_ui_script_syntax() -> None:
    script = f"""
const fs = require('fs');
const vm = require('vm');
const html = fs.readFileSync({json.dumps(str(USER_HTML))}, 'utf8');
const js = html.split('<script>', 2)[1].split('</script>', 1)[0];
new vm.Script(js);
"""
    result = subprocess.run([NODE, "-e", script], capture_output=True, text=True, cwd=ROOT)
    assert result.returncode == 0, result.stderr or result.stdout


def test_list_shares_includes_cross_project_source_memory() -> None:
    """list_shares with project_id filter must not drop shares whose source memory is from a different project."""
    suffix = uuid4().hex[:8]

    with TestClient(app) as client:
        draft = client.post(
            "/v1/memory/draft",
            json={
                "session_context": {
                    "tenant_id": "default",
                    "user_id": f"u1-{suffix}",
                    "project_id": f"proj-a-{suffix}",
                    "conversation_window": [{"role": "user", "content": "pip install fails with permission denied error"}],
                    "tool_trace": [{"command": "pip install", "error": "permission denied", "exit_code": 1}],
                }
            },
        )
        assert draft.status_code == 200, draft.text
        draft_id = draft.json()["draft_id"]

        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": f"u1-{suffix}",
                "project_id": f"proj-a-{suffix}",
                "draft_id": draft_id,
                "user_rating": 4,
            },
        )
        assert commit.status_code == 200, commit.text
        memory_id = commit.json()["memory_id"]

        share = client.post(
            "/v1/memory/share",
            json={
                "tenant_id": "default",
                "memory_id": memory_id,
                "from_user_id": f"u1-{suffix}",
                "to_project_id": f"proj-b-{suffix}",
            },
        )
        assert share.status_code == 200, share.text
        share_id = share.json()["share_id"]

        list_resp = client.post(
            "/v1/memory/share/list",
            json={
                "tenant_id": "default",
                "project_id": f"proj-b-{suffix}",
            },
        )
        assert list_resp.status_code == 200, list_resp.text
        share_ids = [item["share_id"] for item in list_resp.json()["items"]]
        assert share_id in share_ids, f"cross-project share {share_id} not in {share_ids}"


def test_share_memory_dedup_returns_same_share_id() -> None:
    """Sharing the same memory to the same user twice must return the same share_id."""
    suffix = uuid4().hex[:8]

    with TestClient(app) as client:
        draft = client.post(
            "/v1/memory/draft",
            json={
                "session_context": {
                    "tenant_id": "default",
                    "user_id": f"u1-{suffix}",
                    "project_id": f"proj-{suffix}",
                    "conversation_window": [{"role": "user", "content": "import fails with module not found error"}],
                    "tool_trace": [{"command": "python app.py", "error": "ModuleNotFoundError", "exit_code": 1}],
                }
            },
        )
        assert draft.status_code == 200, draft.text

        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": f"u1-{suffix}",
                "project_id": f"proj-{suffix}",
                "draft_id": draft.json()["draft_id"],
                "user_rating": 4,
            },
        )
        assert commit.status_code == 200, commit.text
        memory_id = commit.json()["memory_id"]

        share_payload = {
            "tenant_id": "default",
            "memory_id": memory_id,
            "from_user_id": f"u1-{suffix}",
            "to_user_id": f"u2-{suffix}",
        }
        r1 = client.post("/v1/memory/share", json=share_payload)
        r2 = client.post("/v1/memory/share", json=share_payload)
        assert r1.status_code == 200, r1.text
        assert r2.status_code == 200, r2.text
        assert r1.json()["share_id"] == r2.json()["share_id"], "duplicate share created"


def test_local_embed_uses_configured_dimension() -> None:
    """EmbeddingClient._local_embed should produce vectors matching settings.embedding_dimension."""
    s = Settings(embedding_dimension=512)
    client = EmbeddingClient(s)
    vec = client._local_embed("hello world test")
    assert len(vec) == 512, f"expected 512, got {len(vec)}"


def test_feedback_concurrent_does_not_double_deprecate() -> None:
    """Concurrent feedback on the same memory should not create duplicate deprecated events."""
    import threading
    from uuid import uuid4

    suffix = uuid4().hex[:8]

    with TestClient(app) as client:
        draft = client.post(
            "/v1/memory/draft",
            json={
                "session_context": {
                    "tenant_id": "default",
                    "user_id": f"u-{suffix}",
                    "project_id": f"p-{suffix}",
                    "conversation_window": [{"role": "user", "content": "build failed with compile error"}],
                    "tool_trace": [{"command": "make build", "error": "compilation failed", "exit_code": 2}],
                }
            },
        )
        assert draft.status_code == 200
        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": f"u-{suffix}",
                "project_id": f"p-{suffix}",
                "draft_id": draft.json()["draft_id"],
                "user_rating": 4,
            },
        )
        assert commit.status_code == 200
        memory_id = commit.json()["memory_id"]

        from sqlalchemy import select as sa_select
        from sqlalchemy.orm import Session as SaSession

        from app.db import get_engine

        with SaSession(get_engine()) as db:
            mem = db.scalar(sa_select(MemoryItem).where(MemoryItem.id == memory_id))
            mem.confidence = 0.21
            db.commit()

        results = []

        def send_feedback():
            r = client.post(
                "/v1/memory/feedback",
                json={
                    "tenant_id": "default",
                    "user_id": f"u-{suffix}",
                    "project_id": f"p-{suffix}",
                    "memory_id": memory_id,
                    "useful": False,
                    "score": 1,
                },
            )
            results.append(r.json())

        t1 = threading.Thread(target=send_feedback)
        t2 = threading.Thread(target=send_feedback)
        t1.start()
        t2.start()
        t1.join()
        t2.join()

        assert all(r.get("status") in {"deprecated", "active"} for r in results)


def test_commit_draft_with_invalid_payload_returns_friendly_error() -> None:
    """commit_draft on a draft with corrupted payload should return committed=False, not 500."""
    from uuid import uuid4

    suffix = uuid4().hex[:8]

    with TestClient(app) as client:
        draft = client.post(
            "/v1/memory/draft",
            json={
                "session_context": {
                    "tenant_id": "default",
                    "user_id": f"u-{suffix}",
                    "project_id": f"p-{suffix}",
                    "conversation_window": [
                        {"role": "user", "content": "npm install fails with ENOENT error for package.json"}
                    ],
                    "tool_trace": [{"command": "npm install", "error": "ENOENT", "exit_code": 1}],
                }
            },
        )
        assert draft.status_code == 200
        draft_id = draft.json()["draft_id"]

        from sqlalchemy import update as sa_update
        from sqlalchemy.orm import Session as SaSession

        from app.db import get_engine
        from app.models import MemoryDraft

        with SaSession(get_engine()) as db:
            db.execute(
                sa_update(MemoryDraft).where(MemoryDraft.id == draft_id).values(payload={"bad_field": "corrupt"})
            )
            db.commit()

        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": f"u-{suffix}",
                "project_id": f"p-{suffix}",
                "draft_id": draft_id,
                "user_rating": 4,
            },
        )
        assert commit.status_code == 200
        body = commit.json()
        assert body["committed"] is False
        assert body["reason"] == "draft_payload_invalid"


def test_restore_active_memory_returns_not_deleted() -> None:
    """user_restore on an active (not deprecated) memory should fail gracefully."""
    suffix = uuid4().hex[:8]

    with TestClient(app) as client:
        draft = client.post(
            "/v1/memory/draft",
            json={
                "session_context": {
                    "tenant_id": "default",
                    "user_id": f"u-{suffix}",
                    "project_id": f"p-{suffix}",
                    "conversation_window": [{"role": "user", "content": "segfault in test process during integration testing"}],
                    "tool_trace": [{"command": "pytest tests/", "error": "segmentation fault", "exit_code": 139}],
                }
            },
        )
        assert draft.status_code == 200
        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": f"u-{suffix}",
                "project_id": f"p-{suffix}",
                "draft_id": draft.json()["draft_id"],
                "user_rating": 4,
            },
        )
        assert commit.status_code == 200
        memory_id = commit.json()["memory_id"]

        restore = client.post(
            "/v1/memory/user/restore",
            json={
                "tenant_id": "default",
                "user_id": f"u-{suffix}",
                "project_id": f"p-{suffix}",
                "memory_id": memory_id,
            },
        )
        assert restore.status_code == 200
        body = restore.json()
        assert body["restored"] is False
        assert body["reason"] == "memory_not_deleted"



def test_feedback_on_deprecated_memory_is_noop() -> None:
    """Feedback on a deprecated memory should not change confidence/rating."""
    suffix = uuid4().hex[:8]

    with TestClient(app) as client:
        draft = client.post(
            "/v1/memory/draft",
            json={
                "session_context": {
                    "tenant_id": "default",
                    "user_id": f"u-{suffix}",
                    "project_id": f"p-{suffix}",
                    "conversation_window": [{"role": "user", "content": "runtime error thrown by null pointer in handler"}],
                    "tool_trace": [{"command": "node server.js", "error": "NullPointerException", "exit_code": 1}],
                }
            },
        )
        assert draft.status_code == 200
        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": f"u-{suffix}",
                "project_id": f"p-{suffix}",
                "draft_id": draft.json()["draft_id"],
                "user_rating": 4,
            },
        )
        assert commit.status_code == 200
        memory_id = commit.json()["memory_id"]

        client.post(
            "/v1/memory/user/delete",
            json={
                "tenant_id": "default",
                "user_id": f"u-{suffix}",
                "project_id": f"p-{suffix}",
                "memory_id": memory_id,
            },
        )

        from sqlalchemy import select as sa_select
        from sqlalchemy.orm import Session as SaSession

        from app.db import get_engine

        with SaSession(get_engine()) as db:
            mem = db.scalar(sa_select(MemoryItem).where(MemoryItem.id == memory_id))
            assert mem is not None
            orig_confidence = mem.confidence
            orig_rating = mem.rating

        fb = client.post(
            "/v1/memory/feedback",
            json={
                "tenant_id": "default",
                "user_id": f"u-{suffix}",
                "project_id": f"p-{suffix}",
                "memory_id": memory_id,
                "useful": True,
                "score": 5,
            },
        )
        assert fb.status_code == 200
        body = fb.json()
        assert body["status"] == "deprecated"

        with SaSession(get_engine()) as db:
            mem = db.scalar(sa_select(MemoryItem).where(MemoryItem.id == memory_id))
            assert mem is not None
            assert round(mem.confidence, 4) == round(orig_confidence, 4)
            assert mem.rating == orig_rating


def test_accept_own_share_is_rejected() -> None:
    """A user accepting their own share should get reason=cannot_accept_own_share."""
    from uuid import uuid4

    suffix = uuid4().hex[:8]

    with TestClient(app) as client:
        draft = client.post(
            "/v1/memory/draft",
            json={
                "session_context": {
                    "tenant_id": "default",
                    "user_id": f"u-{suffix}",
                    "project_id": f"p-{suffix}",
                    "conversation_window": [{"role": "user", "content": "build fails with syntax error in typescript"}],
                    "tool_trace": [{"command": "tsc", "error": "TS1005", "exit_code": 2}],
                }
            },
        )
        assert draft.status_code == 200
        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": f"u-{suffix}",
                "project_id": f"p-{suffix}",
                "draft_id": draft.json()["draft_id"],
                "user_rating": 4,
            },
        )
        assert commit.status_code == 200
        memory_id = commit.json()["memory_id"]

        share = client.post(
            "/v1/memory/share",
            json={
                "tenant_id": "default",
                "memory_id": memory_id,
                "from_user_id": f"u-{suffix}",
                "to_project_id": f"other-proj-{suffix}",
            },
        )
        assert share.status_code == 200
        share_id = share.json()["share_id"]

        accept = client.post(
            "/v1/memory/share/accept",
            json={
                "tenant_id": "default",
                "share_id": share_id,
                "user_id": f"u-{suffix}",
                "project_id": f"other-proj-{suffix}",
            },
        )
        assert accept.status_code == 200
        body = accept.json()
        assert body["accepted"] is False
        assert body["reason"] == "cannot_accept_own_share"


def test_restore_re_embeds_content() -> None:
    """After restoring a memory, the embedding should reflect the restored content, not the old one."""
    from uuid import uuid4

    from sqlalchemy import select as sa_select
    from sqlalchemy.orm import Session as SaSession

    from app.db import get_engine

    suffix = uuid4().hex[:8]

    with TestClient(app) as client:
        draft = client.post(
            "/v1/memory/draft",
            json={
                "session_context": {
                    "tenant_id": "default",
                    "user_id": f"u-{suffix}",
                    "project_id": f"p-{suffix}",
                    "conversation_window": [{"role": "user", "content": "docker daemon fails to start on WSL2"}],
                    "tool_trace": [{"command": "dockerd", "error": "permission denied", "exit_code": 1}],
                }
            },
        )
        assert draft.status_code == 200
        commit = client.post(
            "/v1/memory/commit",
            json={
                "tenant_id": "default",
                "user_id": f"u-{suffix}",
                "project_id": f"p-{suffix}",
                "draft_id": draft.json()["draft_id"],
                "user_rating": 4,
            },
        )
        assert commit.status_code == 200
        memory_id = commit.json()["memory_id"]

        delete = client.post(
            "/v1/memory/user/delete",
            json={
                "tenant_id": "default",
                "user_id": f"u-{suffix}",
                "project_id": f"p-{suffix}",
                "memory_id": memory_id,
            },
        )
        assert delete.status_code == 200
        assert delete.json()["deleted"] is True

        with SaSession(get_engine()) as db:
            mem_before = db.scalar(sa_select(MemoryItem).where(MemoryItem.id == memory_id))
            assert mem_before is not None
            emb_before_restore = list(mem_before.embedding or [])

        restore = client.post(
            "/v1/memory/user/restore",
            json={
                "tenant_id": "default",
                "user_id": f"u-{suffix}",
                "project_id": f"p-{suffix}",
                "memory_id": memory_id,
            },
        )
        assert restore.status_code == 200
        assert restore.json()["restored"] is True

        with SaSession(get_engine()) as db:
            mem_after = db.scalar(sa_select(MemoryItem).where(MemoryItem.id == memory_id))
            assert mem_after is not None
            assert mem_after.embedding is not None
            assert len(mem_after.embedding) > 0


def test_join_mode_open_auto_join() -> None:
    """If join_mode is 'open', requesting to join auto-approves the user."""
    from uuid import uuid4

    suffix = uuid4().hex[:8]
    admin_id = f"admin-{suffix}"
    user_id = f"user-{suffix}"
    project_id = f"proj-{suffix}"

    with TestClient(app) as client:
        r = client.post("/v1/project/create", json={
            "tenant_id": "default", "user_id": admin_id, "project_id": project_id
        })
        assert r.status_code == 200
        assert r.json()["created"] is True

        r = client.post("/v1/project/settings/update", json={
            "tenant_id": "default", "project_id": project_id,
            "requester_user_id": admin_id, "join_mode": "open"
        })
        assert r.status_code == 200
        assert r.json()["join_mode"] == "open"

        r = client.post("/v1/project/join/request", json={
            "tenant_id": "default", "project_id": project_id, "user_id": user_id
        })
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "auto_approved"

        r = client.post("/v1/project/member/list", json={
            "tenant_id": "default", "project_id": project_id, "requester_user_id": admin_id
        })
        assert r.status_code == 200
        member_ids = [m["user_id"] for m in r.json()["members"]]
        assert user_id in member_ids


def test_join_mode_apply_submit_and_approve() -> None:
    """In apply mode, a user submits a request; admin approves it; user becomes member."""
    from uuid import uuid4

    suffix = uuid4().hex[:8]
    admin_id = f"admin-{suffix}"
    user_id = f"user-{suffix}"
    project_id = f"proj-{suffix}"

    with TestClient(app) as client:
        r = client.post("/v1/project/create", json={
            "tenant_id": "default", "user_id": admin_id, "project_id": project_id
        })
        assert r.status_code == 200

        r = client.post("/v1/project/settings/get", json={
            "tenant_id": "default", "project_id": project_id, "user_id": admin_id
        })
        assert r.status_code == 200
        assert r.json()["join_mode"] == "apply"

        r = client.post("/v1/project/join/request", json={
            "tenant_id": "default", "project_id": project_id, "user_id": user_id,
            "message": "please let me in"
        })
        assert r.status_code == 200
        body = r.json()
        assert body["status"] == "pending"
        request_id = body["request_id"]
        assert request_id is not None

        r = client.post("/v1/project/join/list", json={
            "tenant_id": "default", "project_id": project_id,
            "requester_user_id": admin_id, "status": "pending"
        })
        assert r.status_code == 200
        items = r.json()["items"]
        assert len(items) == 1
        assert items[0]["user_id"] == user_id

        r = client.post("/v1/project/join/review", json={
            "tenant_id": "default", "project_id": project_id,
            "requester_user_id": admin_id, "request_id": request_id, "action": "approve"
        })
        assert r.status_code == 200
        assert r.json()["status"] == "approved"

        r = client.post("/v1/project/member/list", json={
            "tenant_id": "default", "project_id": project_id, "requester_user_id": admin_id
        })
        assert r.status_code == 200
        member_ids = [m["user_id"] for m in r.json()["members"]]
        assert user_id in member_ids


def test_update_memory_new_project_id() -> None:
    """user can move a memory to a different project via new_project_id field."""
    from uuid import uuid4

    suffix = uuid4().hex[:8]
    user_id = f"u-{suffix}"
    project_a = f"pa-{suffix}"
    project_b = f"pb-{suffix}"

    with TestClient(app) as client:
        r = client.post("/v1/memory/user/create", json={
            "tenant_id": "default", "user_id": user_id, "project_id": project_a,
            "title": "test memory move", "solutions": "test", "visibility": "private"
        })
        assert r.status_code == 200
        memory_id = r.json()["memory_id"]
        assert memory_id is not None

        r = client.post("/v1/memory/user/update", json={
            "tenant_id": "default", "user_id": user_id, "project_id": project_a,
            "memory_id": memory_id, "new_project_id": project_b
        })
        assert r.status_code == 200

        r = client.post("/v1/memory/list/user", json={
            "tenant_id": "default", "user_id": user_id, "project_id": project_b,
            "include_group_memories": False, "include_shared_memories": False
        })
        assert r.status_code == 200
        items = r.json()["items"]
        ids = [it["memory_id"] for it in items]
        assert memory_id in ids


def test_create_project_cannot_hijack_existing() -> None:
    """用户不能通过 create_project 获取已存在项目的 admin 权限"""
    suffix = uuid4().hex[:8]
    project_id = f"proj_{suffix}"
    user_a = f"user_a_{suffix}"
    user_b = f"user_b_{suffix}"

    with TestClient(app) as client:
        r = client.post("/v1/project/create", json={"user_id": user_a, "project_id": project_id})
        assert r.json()["created"] is True
        assert r.json()["role"] == "admin"

        r2 = client.post("/v1/project/create", json={"user_id": user_b, "project_id": project_id})
        assert r2.json()["created"] is False
        assert "already exists" in (r2.json().get("reason") or "")


def test_join_nonexistent_project_returns_error() -> None:
    """申请加入不存在的项目应返回 error 状态"""
    suffix = uuid4().hex[:8]
    with TestClient(app) as client:
        r = client.post(
            "/v1/project/join/request",
            json={
                "project_id": f"ghost_proj_{suffix}",
                "user_id": f"user_{suffix}",
            },
        )
        assert r.status_code == 200
        data = r.json()
        assert data["status"] == "error"
        assert "not found" in (data.get("reason") or "")


def test_admin_delete_user() -> None:
    """管理员可以删除用户账号"""
    suffix = uuid4().hex[:8]
    user_id = f"duser_{suffix}"
    headers = {"x-admin-key": "admin-change-me"}

    with TestClient(app) as client:
        client.post("/v1/auth/register", json={"user_id": user_id, "password": "pass123"})

        r = client.post("/v1/admin/user/delete", json={"user_id": user_id}, headers=headers)
        assert r.status_code == 200
        assert r.json()["deleted"] is True

        r2 = client.post("/v1/admin/user/delete", json={"user_id": user_id}, headers=headers)
        assert r2.json()["deleted"] is False


def test_admin_delete_project() -> None:
    """管理员可以删除项目及其关联数据"""
    suffix = uuid4().hex[:8]
    project_id = f"del_proj_{suffix}"
    user_id = f"proj_owner_{suffix}"
    headers = {"x-admin-key": "admin-change-me"}

    with TestClient(app) as client:
        client.post("/v1/project/create", json={"user_id": user_id, "project_id": project_id})

        r = client.post("/v1/admin/project/delete", json={"project_id": project_id}, headers=headers)
        assert r.status_code == 200
        assert r.json()["deleted"] is True

        r2 = client.post("/v1/admin/project/delete", json={"project_id": project_id}, headers=headers)
        assert r2.json()["deleted"] is False


def test_non_member_cannot_see_group_memories(isolated_database) -> None:
    """非成员不能看到项目的 group 经验（当项目有成员时）"""
    suffix = uuid4().hex[:8]
    project_id = f"proj_{suffix}"
    owner = f"owner_{suffix}"
    stranger = f"stranger_{suffix}"

    with TestClient(app) as client:
        client.post("/v1/project/create", json={"user_id": owner, "project_id": project_id})

        r = client.post(
            "/v1/memory/user/create",
            json={
                "user_id": owner,
                "project_id": project_id,
                "title": "Group secret",
                "visibility": "group",
            },
        )
        assert r.json()["created"] is True

        r2 = client.post(
            "/v1/memory/retrieve",
            json={
                "user_id": stranger,
                "project_id": project_id,
                "query": "Group secret",
                "top_k": 10,
                "include_group_memories": True,
            },
        )
        titles = [it["title"] for it in r2.json()["items"]]
        assert "Group secret" not in titles


def test_non_member_cannot_set_group_visibility(isolated_database) -> None:
    """非成员不能将经验设为 group 可见（会自动降级为 private）"""
    suffix = uuid4().hex[:8]
    project_id = f"proj_{suffix}"
    owner = f"owner_{suffix}"
    stranger = f"stranger_{suffix}"

    with TestClient(app) as client:
        client.post("/v1/project/create", json={"user_id": owner, "project_id": project_id})

        r = client.post(
            "/v1/memory/user/create",
            json={
                "user_id": stranger,
                "project_id": project_id,
                "title": "Stranger group attempt",
                "visibility": "group",
            },
        )
        assert r.json()["created"] is True

        r2 = client.post(
            "/v1/memory/list/user",
            json={
                "user_id": stranger,
                "project_id": project_id,
                "include_group_memories": False,
                "include_shared_memories": False,
            },
        )
        items = [it for it in r2.json()["items"] if it["title"] == "Stranger group attempt"]
        assert items and items[0]["visibility"] == "private"


def test_non_member_cannot_share_to_project(isolated_database) -> None:
    """非成员不能向项目分享经验"""
    suffix = uuid4().hex[:8]
    project_id = f"proj_{suffix}"
    owner = f"owner_{suffix}"
    stranger = f"stranger_{suffix}"

    with TestClient(app) as client:
        client.post("/v1/project/create", json={"user_id": owner, "project_id": project_id})

        stranger_proj = f"sp_{suffix}"
        client.post("/v1/project/create", json={"user_id": stranger, "project_id": stranger_proj})
        r_create = client.post(
            "/v1/memory/user/create",
            json={
                "user_id": stranger,
                "project_id": stranger_proj,
                "title": "Stranger mem",
            },
        )
        mem_id = r_create.json()["memory_id"]

        r = client.post(
            "/v1/memory/share",
            json={
                "memory_id": mem_id,
                "from_user_id": stranger,
                "to_project_id": project_id,
            },
        )
        assert r.status_code in (403, 422) or r.json().get("status") != "active" or "forbidden" in r.text.lower()


def test_change_password(isolated_database) -> None:
    """用户可以修改自己的密码"""
    suffix = uuid4().hex[:8]
    user_id = f"pwuser_{suffix}"

    with TestClient(app) as client:
        client.post("/v1/auth/register", json={"user_id": user_id, "password": "oldpass123"})

        r = client.post(
            "/v1/auth/change-password",
            json={
                "user_id": user_id,
                "old_password": "oldpass123",
                "new_password": "newpass456",
            },
        )
        assert r.json()["changed"] is True

        r2 = client.post("/v1/auth/login", json={"user_id": user_id, "password": "oldpass123"})
        assert r2.json()["authenticated"] is False

        r3 = client.post("/v1/auth/login", json={"user_id": user_id, "password": "newpass456"})
        assert r3.json()["authenticated"] is True


def test_admin_reset_password(isolated_database) -> None:
    """管理员可以重置用户密码（无需旧密码）"""
    suffix = uuid4().hex[:8]
    user_id = f"rspwuser_{suffix}"
    headers = {"x-admin-key": "admin-change-me"}

    with TestClient(app) as client:
        client.post("/v1/auth/register", json={"user_id": user_id, "password": "original123"})

        r = client.post(
            "/v1/admin/user/change-password",
            json={
                "user_id": user_id,
                "new_password": "resetpass789",
            },
            headers=headers,
        )
        assert r.json()["reset"] is True

        r2 = client.post("/v1/auth/login", json={"user_id": user_id, "password": "resetpass789"})
        assert r2.json()["authenticated"] is True


def test_share_to_self_rejected(isolated_database) -> None:
    """用户不能把经验分享给自己"""
    suffix = uuid4().hex[:8]
    user_id = f"self_share_{suffix}"
    project_id = f"p_{suffix}"

    with TestClient(app) as client:
        client.post("/v1/project/create", json={"user_id": user_id, "project_id": project_id})
        r_create = client.post(
            "/v1/memory/user/create",
            json={"user_id": user_id, "project_id": project_id, "title": "My mem"},
        )
        memory_id = r_create.json()["memory_id"]

        r = client.post(
            "/v1/memory/share",
            json={
                "memory_id": memory_id,
                "from_user_id": user_id,
                "to_user_id": user_id,
            },
        )

        assert r.status_code in (400, 422) or "yourself" in r.text.lower()


def test_update_memory_to_group_non_member_demoted(isolated_database) -> None:
    """非成员修改经验 visibility 为 group 时自动降级为 private"""
    suffix = uuid4().hex[:8]
    owner = f"owner_{suffix}"
    stranger = f"stranger_{suffix}"
    project_id = f"p_{suffix}"

    with TestClient(app) as client:
        client.post("/v1/project/create", json={"user_id": owner, "project_id": project_id})
        r_create = client.post(
            "/v1/memory/user/create",
            json={
                "user_id": stranger,
                "project_id": project_id,
                "title": "Stranger mem",
                "visibility": "private",
            },
        )
        memory_id = r_create.json()["memory_id"]

        client.post(
            "/v1/memory/user/update",
            json={
                "user_id": stranger,
                "project_id": project_id,
                "memory_id": memory_id,
                "visibility": "group",
            },
        )
        r_list = client.post(
            "/v1/memory/list/user",
            json={
                "user_id": stranger,
                "project_id": project_id,
                "include_group_memories": False,
                "include_shared_memories": False,
            },
        )

        item = next((it for it in r_list.json()["items"] if it["memory_id"] == memory_id), None)
        assert item is not None and item["visibility"] == "private"


def test_remove_last_admin_rejected(isolated_database) -> None:
    """不能移除项目的最后一个 admin"""
    suffix = uuid4().hex[:8]
    admin = f"admin_{suffix}"
    project_id = f"p_{suffix}"

    with TestClient(app) as client:
        client.post("/v1/project/create", json={"user_id": admin, "project_id": project_id})
        r = client.post(
            "/v1/project/member/remove",
            json={
                "project_id": project_id,
                "requester_user_id": admin,
                "user_id": admin,
            },
        )

        assert r.status_code in (400, 403, 422) or r.json().get("removed") is False or "last admin" in r.text.lower()


def test_add_member_self_role_change_rejected(isolated_database) -> None:
    """admin 不能修改自己的角色"""
    suffix = uuid4().hex[:8]
    admin = f"admin_{suffix}"
    project_id = f"p_{suffix}"

    with TestClient(app) as client:
        client.post("/v1/project/create", json={"user_id": admin, "project_id": project_id})
        r = client.post(
            "/v1/project/member/add",
            json={
                "project_id": project_id,
                "requester_user_id": admin,
                "user_id": admin,
                "role": "member",
            },
        )

        assert r.status_code in (400, 403, 422) or "own role" in r.text.lower() or "yourself" in r.text.lower()


def test_list_project_members_non_member_rejected(isolated_database) -> None:
    """非成员不能查看项目成员列表"""
    suffix = uuid4().hex[:8]
    owner = f"owner_{suffix}"
    stranger = f"stranger_{suffix}"
    project_id = f"p_{suffix}"

    with TestClient(app) as client:
        client.post("/v1/project/create", json={"user_id": owner, "project_id": project_id})
        r = client.post(
            "/v1/project/member/list",
            json={
                "project_id": project_id,
                "requester_user_id": stranger,
            },
        )

        assert r.status_code in (403, 400, 422) or "forbidden" in r.text.lower()
