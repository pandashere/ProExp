"""
tests/test_mcp_server.py — MCP server 全功能测试

测试覆盖：
  1. memory_health
  2. 旧工具回归（finalize→commit→retrieve→feedback）
  3. memory_upload: 成功上传、无效 token 拒绝、visibility 固定 private
  4. memory_search:
     a. 无效 token 拒绝
     b. 自己的 private 经验
     c. deprecated 经验不出现
     d. 所属项目其他成员的 group 经验
     e. 非成员无法看到 group 经验
     f. 已接受的用户间分享（user-to-user accepted）
     g. 项目定向分享（to_project_id）
     h. 全量跨项目检索（project_ids=None）
     i. 指定项目子集
     j. 无权限项目被过滤
     k. 无成员关系时返回空
"""
import math
from uuid import uuid4

from sqlalchemy import select
from sqlalchemy.orm import Session as SaSession

from app.config import get_settings
from app.db import get_engine
from app.mcp_server import (
    facade_call,
    facade_help,
    memory_admin_stats,
    memory_commit,
    memory_feedback,
    memory_finalize_session,
    memory_get,
    memory_health,
    memory_help,
    memory_retrieve,
    memory_search,
    memory_share,
    memory_share_accept,
    memory_update,
    memory_upload,
    mcp,
)
from app.models import MemoryItem, MemoryShare, ProjectConfig, ProjectMember
from app.projects import private_project_id_for_user
from app.schemas import UserRegisterRequest
from app.services.memory_service import MemoryService
from app.services.preprocessor import card_to_embedding_text
from app.services.user_auth_service import UserAuthService


# ─── helpers ──────────────────────────────────────────────────────────────────


def register_and_login(user_id: str, password: str = "test1234") -> str:
    """注册用户并返回 session_token。"""
    db = SaSession(get_engine())
    try:
        svc = UserAuthService(db, get_settings())
        resp = svc.register(UserRegisterRequest(user_id=user_id, password=password))
        assert resp.registered, f"register failed for {user_id}: {resp.reason}"
        return resp.session_token
    finally:
        db.close()



def make_embedding(seed: int, dim: int = 1024) -> list[float]:
    return [math.sin(seed + i * 0.1) for i in range(dim)]



def inject_memory(
    user_id: str,
    project_id: str,
    title: str,
    visibility: str = "private",
    status: str = "active",
    tenant_id: str = "default",
    embedding_seed: int = 42,
) -> str:
    """直接插入 MemoryItem，返回 memory_id。"""
    mem_id = str(uuid4())
    db = SaSession(get_engine())
    try:
        mem = MemoryItem(
            id=mem_id,
            tenant_id=tenant_id,
            user_id=user_id,
            project_id=project_id,
            scenario_key="test",
            title=title,
            solutions=f"solution for {title}",
            trouble_shooting=f"troubleshoot for {title}",
            applicability=[],
            anti_patterns=[],
            problem="",
            root_cause="",
            solution_steps=[],
            verification="",
            visibility=visibility,
            status=status,
            rating=4,
            confidence=0.8,
            version=1,
            embedding=make_embedding(embedding_seed),
        )
        db.add(mem)
        db.commit()
        return mem_id
    finally:
        db.close()



def inject_project(project_id: str, members: dict, tenant_id: str = "default") -> None:
    """创建项目配置 + 成员记录。members: {user_id: role}"""
    db = SaSession(get_engine())
    try:
        creator = next((uid for uid, role in members.items() if role == "admin"), list(members.keys())[0])
        existing = db.get(ProjectConfig, project_id) if hasattr(db, "get") else None
        if not existing:
            from sqlalchemy import select

            existing = db.scalar(
                select(ProjectConfig)
                .where(ProjectConfig.project_id == project_id)
                .where(ProjectConfig.tenant_id == tenant_id)
            )
        if not existing:
            db.add(
                ProjectConfig(
                    id=str(uuid4()),
                    tenant_id=tenant_id,
                    project_id=project_id,
                    join_mode="apply",
                    created_by=creator,
                )
            )
        for uid, role in members.items():
            db.add(
                ProjectMember(
                    id=str(uuid4()),
                    tenant_id=tenant_id,
                    project_id=project_id,
                    user_id=uid,
                    role=role,
                )
            )
        db.commit()
    finally:
        db.close()



def inject_share(
    memory_id: str,
    from_user_id: str,
    to_user_id: str | None = None,
    to_project_id: str | None = None,
    status: str = "active",
    accepted_by_user_id: str | None = None,
    accepted_memory_id: str | None = None,
    tenant_id: str = "default",
) -> str:
    """插入 MemoryShare，返回 share_id。"""
    share_id = str(uuid4())
    db = SaSession(get_engine())
    try:
        share = MemoryShare(
            id=share_id,
            tenant_id=tenant_id,
            memory_id=memory_id,
            from_user_id=from_user_id,
            to_user_id=to_user_id,
            to_project_id=to_project_id,
            mode="readonly",
            status=status,
            accepted_by_user_id=accepted_by_user_id,
            accepted_memory_id=accepted_memory_id,
        )
        db.add(share)
        db.commit()
        return share_id
    finally:
        db.close()


# ─── 基础 ─────────────────────────────────────────────────────────────────────


def test_mcp_health():
    health = memory_health()
    assert health["status"] == "ok"
    assert health["database_backend"] in {"sqlite", "postgresql"}


def test_mcp_facade_exposes_only_help_and_call() -> None:
    tools = mcp._tool_manager.list_tools()
    names = sorted(tool.name for tool in tools)
    assert names == ["call", "help"]


def test_mcp_facade_help_and_call_project_list() -> None:
    uid = "facade-proj-" + uuid4().hex[:6]
    token = register_and_login(uid)

    help_resp = facade_help(action="project_list", detail_level="guide")
    assert help_resp["action"] == "project_list"
    assert help_resp["call_shape"]["tool"] == "call"

    result = facade_call("project_list", {"session_token": token})
    assert result["authenticated"] is True
    assert private_project_id_for_user(uid) in result["project_ids"]


def test_mcp_help_overview_is_progressive() -> None:
    help_resp = memory_help()
    assert help_resp["topic"] == "overview"
    assert help_resp["detail_level"] == "brief"
    assert help_resp["next_topics"] == ["write", "search"]
    assert "English" in help_resp["language_tip"]
    assert "steps" not in help_resp


def test_mcp_help_write_examples_mentions_english() -> None:
    help_resp = memory_help(topic="写经验", detail_level="示例")
    assert help_resp["topic"] == "write"
    assert help_resp["detail_level"] == "examples"
    assert help_resp["recommended_tool"] == "memory_upload"
    assert any("English" in tip for tip in help_resp["tips"])
    assert len(help_resp["examples"]) >= 1
    assert "conflict_flow" in help_resp
    assert help_resp["conflict_flow"]["title_conflict"]["options"] == ["abandon", "memory_update"]


def test_mcp_help_search_alias_normalization() -> None:
    help_resp = memory_help(topic="检索经验", detail_level="详细")
    assert help_resp["topic"] == "search"
    assert help_resp["detail_level"] == "guide"
    assert help_resp["recommended_tool"] == "memory_search"
    assert any("English" in tip for tip in help_resp["tips"])
    assert len(help_resp["steps"]) >= 3


# ─── 旧工具回归 ───────────────────────────────────────────────────────────────


def test_mcp_legacy_flow():
    """旧工具 finalize→commit→retrieve→feedback 回归。"""
    user_id = "legacy-" + uuid4().hex[:6]
    project_id = "proj-legacy-" + uuid4().hex[:6]

    finalized = memory_finalize_session(
        tenant_id="default",
        user_id=user_id,
        project_id=project_id,
        session_id=uuid4().hex,
        conversation_window=[
            {"role": "user", "content": "pnpm install failed EACCES"},
            {"role": "assistant", "content": "check chown"},
        ],
        tool_trace=[{"command": "pnpm install", "error": "EACCES", "exit_code": 1, "changed_files": []}],
        auto_commit=False,
    )
    draft_id = finalized["draft"]["draft_id"]
    assert draft_id

    commit_resp = memory_commit(
        tenant_id="default",
        user_id=user_id,
        project_id=project_id,
        draft_id=draft_id,
        user_rating=4,
    )
    assert commit_resp["committed"] is True
    memory_id = commit_resp["memory_id"]

    retrieved = memory_retrieve(
        tenant_id="default",
        user_id=user_id,
        project_id=project_id,
        query="permission denied pnpm install",
        top_k=3,
    )
    assert retrieved["items"]

    fb = memory_feedback(
        tenant_id="default",
        user_id=user_id,
        project_id=project_id,
        memory_id=memory_id,
        useful=True,
        score=5,
    )
    assert fb["memory_id"] == memory_id


# ─── memory_upload ────────────────────────────────────────────────────────────


def test_memory_upload_success():
    uid = "uploader-" + uuid4().hex[:6]
    token = register_and_login(uid)

    result = memory_upload(
        session_token=token,
        title="Git rebase 冲突快速解决",
        solutions="git rerere 记录历史解法。",
        trouble_shooting="检查 .git/rr-cache。",
    )
    assert result["created"] is True, f"upload failed: {result}"
    assert result["memory_id"] is not None
    assert result["user_id"] == uid
    assert result["project_id"] == private_project_id_for_user(uid)



def test_memory_upload_invalid_token():
    result = memory_upload(session_token="invalid-xyz", title="title")
    assert result["created"] is False
    assert result["status"] == "unauthorized"
    assert result["user_id"] is None



def test_memory_upload_always_private():
    uid = "uploader2-" + uuid4().hex[:6]
    token = register_and_login(uid)

    result = memory_upload(
        session_token=token,
        title="私有经验验证",
        solutions="always private",
    )
    assert result["created"] is True
    mem_id = result["memory_id"]

    db = SaSession(get_engine())
    try:
        mem = db.get(MemoryItem, mem_id)
        assert mem is not None
        assert mem.visibility == "private", f"expected private, got {mem.visibility}"
        assert mem.project_id == private_project_id_for_user(uid)
    finally:
        db.close()


def test_memory_upload_title_conflict_requires_confirmation():
    uid = "upload-conflict-" + uuid4().hex[:6]
    token = register_and_login(uid)

    created = memory_upload(
        session_token=token,
        title="pnpm install fails with EACCES in CI",
        solutions="first solution",
        trouble_shooting="first troubleshooting",
    )
    assert created["created"] is True

    conflict = memory_upload(
        session_token=token,
        title="pnpm install fails with EACCES in CI",
        solutions="second solution",
        trouble_shooting="second troubleshooting",
    )
    assert conflict["status"] == "confirmation_required"
    assert conflict["confirmation_required"] is True
    assert conflict["conflict_type"] == "title_conflict"
    assert conflict["conflict_memory"]["memory_id"] == created["memory_id"]
    assert conflict["similar_memories"][0]["memory_id"] == created["memory_id"]
    assert "personally confirm" in conflict["recommendation"]
    assert any(option["action"] == "search_existing" and option["tool"] == "memory_get" for option in conflict["options"])
    assert any(option["action"] == "update_existing" and option["tool"] == "memory_update" for option in conflict["options"])


def test_memory_upload_similar_conflict_can_force_create():
    uid = "upload-similar-" + uuid4().hex[:6]
    token = register_and_login(uid)
    project_id = private_project_id_for_user(uid)
    settings = get_settings()

    db = SaSession(get_engine())
    try:
        service = MemoryService(db, settings)
        card_text = card_to_embedding_text(
            service._memory_card_for_embedding(
                MemoryItem(
                    tenant_id="default",
                    user_id=uid,
                    project_id=project_id,
                    scenario_key="tmp",
                    title="pnpm install EACCES in CI workaround",
                    solutions="Reset ownership and use a writable cache directory before install.",
                    trouble_shooting="Keep the original EACCES wording for retrieval.",
                    applicability=[],
                    anti_patterns=[],
                    visibility="private",
                    rating=4,
                    confidence=0.8,
                    status="active",
                    version=1,
                    embedding=[],
                )
            )
        )
        embedding = service.embedding_client.embed(card_text)
        mem = MemoryItem(
            id=str(uuid4()),
            tenant_id="default",
            user_id=uid,
            project_id=project_id,
            scenario_key="seed",
            title="pnpm permission issue seed",
            solutions="Reset ownership and use a writable cache directory before install.",
            trouble_shooting="Keep the original EACCES wording for retrieval.",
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
            embedding=embedding,
        )
        db.add(mem)
        db.commit()
    finally:
        db.close()

    conflict = memory_upload(
        session_token=token,
        title="pnpm install EACCES in CI workaround",
        solutions="Reset ownership and use a writable cache directory before install.",
        trouble_shooting="Keep the original EACCES wording for retrieval.",
    )
    assert conflict["status"] == "confirmation_required"
    assert conflict["confirmation_required"] is True
    assert conflict["conflict_type"] == "similar_memory_detected"
    assert conflict["conflict_memory"]["memory_id"] == conflict["similar_memories"][0]["memory_id"]
    assert "Strong recommendation" in conflict["recommendation"]
    assert any(option["action"] == "search_existing" and option["tool"] == "memory_get" for option in conflict["options"])
    assert any(option["action"] == "force_create" for option in conflict["options"])

    forced = memory_upload(
        session_token=token,
        title="pnpm install EACCES in CI workaround",
        solutions="Reset ownership and use a writable cache directory before install.",
        trouble_shooting="Keep the original EACCES wording for retrieval.",
        ignore_similar_conflict=True,
    )
    assert forced["created"] is True


def test_memory_update_updates_existing_memory():
    uid = "update-own-" + uuid4().hex[:6]
    token = register_and_login(uid)
    created = memory_upload(
        session_token=token,
        title="original title",
        solutions="old solution",
        trouble_shooting="old ts",
    )
    memory_id = created["memory_id"]

    updated = memory_update(
        session_token=token,
        memory_id=memory_id,
        title="updated title",
        solutions="new solution",
    )
    assert updated["updated"] is True

    details = memory_get(session_token=token, memory_id=memory_id)
    assert details["title"] == "updated title"
    assert details["solutions"] == "new solution"


def test_memory_commit_conflict_requires_confirmation():
    user_id = "commit-conflict-" + uuid4().hex[:6]
    project_id = private_project_id_for_user(user_id)
    token = register_and_login(user_id)

    uploaded = memory_upload(
        session_token=token,
        title="pnpm install fails with EACCES in CI",
        solutions="first solution",
        trouble_shooting="first troubleshooting",
    )
    assert uploaded["created"] is True

    finalized = memory_finalize_session(
        tenant_id="default",
        user_id=user_id,
        project_id=project_id,
        session_id=uuid4().hex,
        conversation_window=[
            {"role": "user", "content": "pnpm install failed EACCES"},
            {"role": "assistant", "content": "check permissions"},
        ],
        tool_trace=[{"command": "pnpm install", "error": "EACCES", "exit_code": 1, "changed_files": []}],
        auto_commit=False,
    )

    second = memory_commit(
        tenant_id="default",
        user_id=user_id,
        project_id=project_id,
        draft_id=finalized["draft"]["draft_id"],
        user_rating=4,
        edited_content={
            "title": "pnpm install fails with EACCES in CI",
            "solutions": "second solution",
            "trouble_shooting": "second troubleshooting",
            "applicability": [],
            "anti_patterns": [],
            "confidence": 0.8,
        },
    )
    assert second["action"] == "confirmation_required"
    assert second["reason"] == "title_conflict"
    assert second["confirmation_required"] is True
    assert second["conflict_memory"]["memory_id"] == uploaded["memory_id"]
    assert any(option["action"] == "search_existing" for option in second["options"])
    assert any(option["action"] == "update_existing" for option in second["options"])


def test_register_creates_private_project_membership():
    uid = "private-proj-" + uuid4().hex[:6]
    token = register_and_login(uid)
    assert token

    private_project_id = private_project_id_for_user(uid)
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
            .where(ProjectMember.user_id == uid)
        )
        assert config is not None
        assert member is not None
        assert member.role == "admin"
    finally:
        db.close()


# ─── memory_search ────────────────────────────────────────────────────────────


def test_memory_search_invalid_token():
    result = memory_search(session_token="bad", query="anything")
    assert result.get("error") == "unauthorized"
    assert result["items"] == []



def test_memory_search_own_private_memories():
    uid = "srch-priv-" + uuid4().hex[:6]
    pid = "proj-sp-" + uuid4().hex[:6]
    token = register_and_login(uid)
    inject_project(pid, {uid: "admin"})
    inject_memory(uid, pid, "Docker bridge 网络 DNS 失效排查", embedding_seed=10)

    result = memory_search(session_token=token, query="Docker 网络 DNS", top_k=10)
    assert result["user_id"] == uid
    assert pid in result["searched_projects"]
    titles = [it["title"] for it in result["items"]]
    assert "Docker bridge 网络 DNS 失效排查" in titles
    assert set(result["items"][0].keys()) <= {"memory_id", "title", "score"}



def test_memory_search_excludes_deprecated():
    uid = "srch-dep-" + uuid4().hex[:6]
    pid = "proj-dep-" + uuid4().hex[:6]
    token = register_and_login(uid)
    inject_project(pid, {uid: "admin"})
    inject_memory(uid, pid, "活跃：Redis 缓存穿透防护", status="active", embedding_seed=20)
    inject_memory(uid, pid, "过期：旧版 Redis API 写法", status="deprecated", embedding_seed=21)

    result = memory_search(session_token=token, query="Redis 缓存", top_k=10)
    titles = [it["title"] for it in result["items"]]
    assert "活跃：Redis 缓存穿透防护" in titles
    assert "过期：旧版 Redis API 写法" not in titles



def test_memory_search_group_memories_from_members():
    """alice 和 bob 在同一项目，bob 发布 group 经验，alice 能检索到。"""
    alice = "alice-grp-" + uuid4().hex[:6]
    bob = "bob-grp-" + uuid4().hex[:6]
    pid = "proj-grp-" + uuid4().hex[:6]
    token_alice = register_and_login(alice)
    register_and_login(bob)
    inject_project(pid, {alice: "admin", bob: "member"})
    inject_memory(bob, pid, "团队 CI/CD 规范：branch 保护配置", visibility="group", embedding_seed=30)

    result = memory_search(session_token=token_alice, query="CI/CD branch 保护", top_k=10, include_group=True)
    titles = [it["title"] for it in result["items"]]
    assert "团队 CI/CD 规范：branch 保护配置" in titles, f"group memory missing: {titles}"



def test_memory_search_group_not_visible_to_non_member():
    """非成员无法检索到项目的 group 经验。"""
    owner = "owner-nm-" + uuid4().hex[:6]
    stranger = "stranger-" + uuid4().hex[:6]
    pid = "proj-nm-" + uuid4().hex[:6]
    register_and_login(owner)
    token_stranger = register_and_login(stranger)
    inject_project(pid, {owner: "admin"})
    inject_memory(owner, pid, "内部 group 机密经验", visibility="group", embedding_seed=40)

    # stranger 没有任何项目成员关系，返回 no memberships
    result = memory_search(session_token=token_stranger, query="内部 group 机密")
    assert result["items"] == []
    titles = [it["title"] for it in result["items"]]
    assert "内部 group 机密经验" not in titles



def test_memory_search_user_to_user_share_accepted():
    """
    bob 分享给 alice 且已 accepted，alice 能检索到克隆副本。
    注意：_candidate_memories 对 accepted share 跳过原始 share，只返回克隆副本（accepted_memory_id）。
    所以测试注入克隆副本作为 alice 的 MemoryItem，验证 alice 能检索到。
    """
    alice = "alice-uu-" + uuid4().hex[:6]
    bob = "bob-uu-" + uuid4().hex[:6]
    pid_a = "proj-a-uu-" + uuid4().hex[:6]
    pid_b = "proj-b-uu-" + uuid4().hex[:6]
    token_alice = register_and_login(alice)
    register_and_login(bob)
    inject_project(pid_a, {alice: "admin"})
    inject_project(pid_b, {bob: "admin"})

    # bob 的原始经验
    bob_mem_id = inject_memory(bob, pid_b, "TypeScript 泛型约束最佳实践", embedding_seed=50)
    # alice 已接受并克隆的副本
    cloned_id = inject_memory(alice, pid_a, "TypeScript 泛型约束最佳实践（副本）", embedding_seed=51)
    # 注入 accepted share 记录
    inject_share(
        memory_id=bob_mem_id,
        from_user_id=bob,
        to_user_id=alice,
        status="accepted",
        accepted_by_user_id=alice,
        accepted_memory_id=cloned_id,
    )

    result = memory_search(session_token=token_alice, query="TypeScript 泛型约束", top_k=10, include_shared=True)
    titles = [it["title"] for it in result["items"]]
    assert "TypeScript 泛型约束最佳实践（副本）" in titles, f"cloned memory missing: {titles}"



def test_memory_search_project_targeted_share():
    """
    bob 将经验分享到 alice 所在项目（status=active），alice 能检索到该经验。
    """
    alice = "alice-pts-" + uuid4().hex[:6]
    bob = "bob-pts-" + uuid4().hex[:6]
    alice_pid = "proj-apt-" + uuid4().hex[:6]
    bob_pid = "proj-bpt-" + uuid4().hex[:6]
    token_alice = register_and_login(alice)
    register_and_login(bob)
    inject_project(alice_pid, {alice: "admin"})
    inject_project(bob_pid, {bob: "admin"})

    bob_mem_id = inject_memory(bob, bob_pid, "React useMemo 与 useCallback 性能优化", embedding_seed=60)
    inject_share(memory_id=bob_mem_id, from_user_id=bob, to_project_id=alice_pid, status="active")

    result = memory_search(
        session_token=token_alice,
        query="React useMemo 性能优化",
        top_k=10,
        include_shared=True,
    )
    titles = [it["title"] for it in result["items"]]
    assert "React useMemo 与 useCallback 性能优化" in titles, f"project-share missing: {titles}"



def test_memory_search_all_projects_cross_project():
    """project_ids=None 时跨项目全量检索。"""
    user = "cross-" + uuid4().hex[:6]
    pid1 = "proj-c1-" + uuid4().hex[:6]
    pid2 = "proj-c2-" + uuid4().hex[:6]
    token = register_and_login(user)
    inject_project(pid1, {user: "admin"})
    inject_project(pid2, {user: "admin"})
    inject_memory(user, pid1, "项目一：Nginx upstream 负载均衡", embedding_seed=70)
    inject_memory(user, pid2, "项目二：PostgreSQL EXPLAIN ANALYZE 用法", embedding_seed=71)

    result = memory_search(session_token=token, query="项目", top_k=10)
    assert pid1 in result["searched_projects"]
    assert pid2 in result["searched_projects"]
    titles = [it["title"] for it in result["items"]]
    assert "项目一：Nginx upstream 负载均衡" in titles
    assert "项目二：PostgreSQL EXPLAIN ANALYZE 用法" in titles



def test_memory_search_specific_project_subset():
    """指定 project_ids 时只搜索指定项目。"""
    user = "subset-" + uuid4().hex[:6]
    pid1 = "proj-sub1-" + uuid4().hex[:6]
    pid2 = "proj-sub2-" + uuid4().hex[:6]
    token = register_and_login(user)
    inject_project(pid1, {user: "admin"})
    inject_project(pid2, {user: "admin"})
    inject_memory(user, pid1, "仅项目1：Kafka 消费者组配置", embedding_seed=80)
    inject_memory(user, pid2, "仅项目2：RabbitMQ 死信队列", embedding_seed=81)

    result = memory_search(session_token=token, query="消息队列配置", top_k=10, project_ids=[pid1])
    assert result["searched_projects"] == [pid1]
    titles = [it["title"] for it in result["items"]]
    assert "仅项目1：Kafka 消费者组配置" in titles
    assert "仅项目2：RabbitMQ 死信队列" not in titles



def test_memory_search_inaccessible_project_filtered():
    """无权限的项目被过滤，不出现在 searched_projects。"""
    user = "access-" + uuid4().hex[:6]
    own_pid = "proj-own-" + uuid4().hex[:6]
    other_pid = "proj-oth-" + uuid4().hex[:6]
    other_user = "other-" + uuid4().hex[:6]
    token = register_and_login(user)
    register_and_login(other_user)
    inject_project(own_pid, {user: "admin"})
    inject_project(other_pid, {other_user: "admin"})
    inject_memory(user, own_pid, "自己的经验：Linux 权限管理", embedding_seed=90)

    result = memory_search(session_token=token, query="权限管理", top_k=10, project_ids=[own_pid, other_pid])
    assert other_pid not in result["searched_projects"]
    assert own_pid in result["searched_projects"]



def test_memory_search_no_membership():
    """无成员关系的用户，返回空结果。"""
    lone = "lone-" + uuid4().hex[:6]
    token = register_and_login(lone)
    result = memory_search(session_token=token, query="anything")
    assert result["items"] == []
    assert result["total"] == 0
    assert result["user_id"] == lone


def test_memory_get_returns_full_content_for_search_hit():
    uid = "get-hit-" + uuid4().hex[:6]
    token = register_and_login(uid)

    upload = memory_upload(
        session_token=token,
        title="pnpm install fails with EACCES in CI",
        solutions="Reset ownership before install",
        trouble_shooting="Keep the original EACCES wording",
    )
    memory_id = upload["memory_id"]

    search = memory_search(session_token=token, query="pnpm install EACCES", top_k=5)
    hit_ids = [item["memory_id"] for item in search["items"]]
    assert memory_id in hit_ids

    details = memory_get(session_token=token, memory_id=memory_id)
    assert details["status"] == "ok"
    assert details["memory_id"] == memory_id
    assert details["title"] == "pnpm install fails with EACCES in CI"
    assert details["solutions"] == "Reset ownership before install"
    assert details["trouble_shooting"] == "Keep the original EACCES wording"


def test_memory_get_invalid_token():
    result = memory_get(session_token="bad-token", memory_id="missing")
    assert result["status"] == "unauthorized"
    assert result["user_id"] is None


def test_mcp_env_session_token_fallback(monkeypatch) -> None:
    uid = "env-token-" + uuid4().hex[:6]
    token = register_and_login(uid)
    monkeypatch.setenv("PROEXP_MCP_SESSION_TOKEN", token)

    upload = memory_upload(
        title="env token upload",
        solutions="created via env token",
        trouble_shooting="no explicit token passed",
    )
    assert upload["created"] is True

    search = memory_search(query="env token upload", top_k=5)
    assert any(item["memory_id"] == upload["memory_id"] for item in search["items"])
