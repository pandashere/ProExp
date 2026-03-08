import shutil
import subprocess
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

from fastapi.testclient import TestClient

from app import db as db_module
from app.main import app
from app.models import MemoryItem, MemoryShare
from tests.helpers import ADMIN_HEADERS, commit_memory, make_draft, unique_name


def test_admin_html_script_is_valid_javascript() -> None:
    node = shutil.which("node")
    if not node:
        return

    html = Path("ui/admin.html").read_text(encoding="utf-8")
    script = html.split("<script>", 1)[1].split("</script>", 1)[0]
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False) as handle:
        handle.write(script)
        script_path = handle.name

    result = subprocess.run([node, "--check", script_path], capture_output=True, text=True)
    assert result.returncode == 0, result.stderr


def test_admin_memory_management_and_project_share_filters() -> None:
    tenant_id = unique_name("tenant")
    owner = unique_name("owner")
    member = unique_name("member")
    project_id = unique_name("project")

    with TestClient(app) as client:
        private_draft = make_draft(
            client,
            tenant_id=tenant_id,
            user_id=owner,
            project_id=project_id,
            session_id="admin-private-1",
            question="pip install 超时",
            error="ReadTimeout: request timed out",
        )
        private_memory = commit_memory(
            client,
            tenant_id=tenant_id,
            user_id=owner,
            project_id=project_id,
            draft_id=private_draft,
            visibility="private",
        )["memory_id"]

        project_draft = make_draft(
            client,
            tenant_id=tenant_id,
            user_id=owner,
            project_id=project_id,
            session_id="admin-project-1",
            question="pytest 找不到模块",
            error="ModuleNotFoundError: foo",
        )
        project_memory = commit_memory(
            client,
            tenant_id=tenant_id,
            user_id=owner,
            project_id=project_id,
            draft_id=project_draft,
            visibility="group",
            edited_content={
                "title": "项目共享经验",
                "problem": "pytest 找不到模块 foo",
                "root_cause": "测试环境缺少依赖",
                "solution_steps": ["安装依赖", "重新运行 pytest"],
                "verification": "pytest -q 通过",
                "applicability": [project_id],
                "anti_patterns": ["跳过依赖安装"],
                "confidence": 0.75,
            },
        )["memory_id"]

        direct_share_resp = client.post(
            "/v1/memory/share",
            json={
                "tenant_id": tenant_id,
                "memory_id": private_memory,
                "from_user_id": owner,
                "to_user_id": member,
                "mode": "readonly",
            },
        )
        assert direct_share_resp.status_code == 200

        project_share_resp = client.post(
            "/v1/memory/share",
            json={
                "tenant_id": tenant_id,
                "memory_id": private_memory,
                "from_user_id": owner,
                "to_project_id": project_id,
                "mode": "readonly",
            },
        )
        assert project_share_resp.status_code == 200

        bootstrap_resp = client.post(
            "/v1/admin/bootstrap",
            json={"tenant_id": tenant_id},
            headers=ADMIN_HEADERS,
        )
        assert bootstrap_resp.status_code == 200
        bootstrap = bootstrap_resp.json()
        assert project_id in bootstrap["project_ids"]
        assert owner in bootstrap["user_ids"]
        assert any(item["memory_id"] == private_memory for item in bootstrap["memories"])

        memory_list_resp = client.post(
            "/v1/admin/memory/list",
            json={"tenant_id": tenant_id, "project_id": project_id, "visibility": "group"},
            headers=ADMIN_HEADERS,
        )
        assert memory_list_resp.status_code == 200
        group_ids = {item["memory_id"] for item in memory_list_resp.json()["items"]}
        assert project_memory in group_ids
        if private_memory != project_memory:
            assert private_memory not in group_ids

        update_resp = client.post(
            "/v1/admin/memory/update",
            json={"tenant_id": tenant_id, "memory_id": private_memory, "status": "deprecated"},
            headers=ADMIN_HEADERS,
        )
        assert update_resp.status_code == 200
        assert update_resp.json()["status"] == "deprecated"

        share_list_resp = client.post(
            "/v1/admin/share/list",
            json={"tenant_id": tenant_id, "limit": 50},
            headers=ADMIN_HEADERS,
        )
        assert share_list_resp.status_code == 200
        shares = share_list_resp.json()["items"]
        assert any(item["to_user_id"] == member for item in shares)
        assert any(item["to_project_id"] == project_id for item in shares)

        stats_resp = client.post(
            "/v1/admin/stats",
            json={"tenant_id": tenant_id, "project_id": project_id},
            headers=ADMIN_HEADERS,
        )
        assert stats_resp.status_code == 200
        stats = stats_resp.json()
        assert stats["total_projects"] >= 1
        assert stats["group_memories"] >= 1
        assert stats["total_shares"] >= 2


def test_project_share_accept_concurrency_is_deduplicated() -> None:
    tenant_id = unique_name("tenant")
    owner = unique_name("owner")
    member = unique_name("member")
    project_id = unique_name("project")

    with TestClient(app) as client:
        draft_id = make_draft(
            client,
            tenant_id=tenant_id,
            user_id=owner,
            project_id=project_id,
            session_id="accept-race-1",
            question="npm 权限错误",
            error="EACCES",
        )
        memory_id = commit_memory(
            client,
            tenant_id=tenant_id,
            user_id=owner,
            project_id=project_id,
            draft_id=draft_id,
            visibility="private",
        )["memory_id"]

        share_resp = client.post(
            "/v1/memory/share",
            json={
                "tenant_id": tenant_id,
                "memory_id": memory_id,
                "from_user_id": owner,
                "to_user_id": member,
                "mode": "readonly",
            },
        )
        assert share_resp.status_code == 200
        share_id = share_resp.json()["share_id"]

        def accept_once() -> tuple[int, dict]:
            response = client.post(
                "/v1/memory/share/accept",
                json={"tenant_id": tenant_id, "share_id": share_id, "user_id": member, "project_id": project_id},
            )
            return response.status_code, response.json()

        with ThreadPoolExecutor(max_workers=6) as pool:
            results = list(pool.map(lambda _: accept_once(), range(6)))

        assert all(status == 200 for status, _ in results)
        accepted_ids = {body["memory_id"] for _, body in results}
        assert len(accepted_ids) == 1

        with db_module.SessionLocal() as db:
            cloned = (
                db.query(MemoryItem)
                .filter(MemoryItem.tenant_id == tenant_id)
                .filter(MemoryItem.user_id == member)
                .all()
            )
            assert len(cloned) == 1
            markers = (
                db.query(MemoryShare)
                .filter(MemoryShare.tenant_id == tenant_id)
                .filter(MemoryShare.to_user_id == member)
                .filter(MemoryShare.accepted_memory_id.isnot(None))
                .all()
            )
            assert len(markers) == 1
