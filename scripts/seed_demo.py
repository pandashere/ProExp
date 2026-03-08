"""
seed_demo.py — 清库 + 注入全功能演示数据

用法：
    cd /home/zhaochen/humanity
    python scripts/seed_demo.py

数据概览
========
用户（密码均为 demo123）：
  alice  — team-alpha 管理员，team-beta 成员
  bob    — team-alpha 成员，team-beta 管理员
  carol  — team-alpha 成员，team-beta 待审申请
  dave   — solo-project 管理员（独立用户）

项目：
  team-alpha  — 审批制 (apply)，alice 是 admin，bob+carol 是 member
  team-beta   — 开放制 (open)，bob 是 admin，alice 是 member
  solo-project— 审批制 (apply)，dave 是 admin

经验（MemoryItem）：
  alice  — team-alpha: 4 private(active), 1 private(deprecated), 2 group(active)
  bob    — team-alpha: 2 private(active), 1 group(active)
           team-beta : 2 private(active), 1 group(active)
  carol  — team-alpha: 2 private(active)
  dave   — solo-project: 3 private(active)

分享（MemoryShare）：
  alice → bob      : 1 条用户分享 (active, 待 bob 接受)
  alice → team-beta: 1 条项目分享 (active, 待接受)
  bob   → alice    : 1 条已接受分享 (accepted)
  bob   → carol    : 1 条用户分享 (active, 待 carol 接受)
  carol → alice    : 1 条已被 alice 撤销 (revoked)

加入申请（ProjectJoinRequest）：
  carol → team-beta: 1 条待审 (pending)
  dave  → team-alpha: 1 条已拒绝 (rejected)

草稿（MemoryDraft）：
  alice — 1 条草稿 in team-alpha
  bob   — 1 条草稿 in team-beta
"""

import hashlib
import os
import secrets
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path
from uuid import uuid4

# 把项目根目录加入 sys.path
ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))

from sqlalchemy import text
from sqlalchemy.orm import Session

# 确保使用正式数据库（不被测试 conftest 覆盖）
os.environ.pop("DATABASE_URL", None)

from app.db import Base, get_engine, initialize_database  # noqa: E402
from app.models import (  # noqa: E402
    MemoryDraft,
    MemoryItem,
    MemoryShare,
    ProjectConfig,
    ProjectJoinRequest,
    ProjectMember,
    UserAccount,
    UserSession,
)

TENANT = "default"
PASSWORD = "demo123"


# ─────────────────────────── helpers ────────────────────────────────────────

def utcnow() -> datetime:
    return datetime.now(timezone.utc)


def ts(offset_hours: float = 0) -> datetime:
    return utcnow() - timedelta(hours=offset_hours)


def uid() -> str:
    return str(uuid4())


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), 200_000)
    return f"{salt}${digest.hex()}"


def make_embedding(seed: int, dim: int = 1024) -> list[float]:
    """简单确定性向量，足够让相似度查询工作"""
    import math
    return [math.sin(seed + i * 0.1) for i in range(dim)]


def make_session(tenant: str, user_id: str) -> UserSession:
    return UserSession(
        token=secrets.token_urlsafe(32),
        tenant_id=tenant,
        user_id=user_id,
        status="active",
        expires_at=utcnow() + timedelta(hours=168),
        created_at=ts(1),
    )


# ─────────────────────────── wipe ───────────────────────────────────────────

def wipe_all(db: Session) -> None:
    tables = [
        "memory_draft", "memory_event", "memory_share", "memory_item",
        "project_join_request", "project_member", "project_config",
        "user_session", "user_account",
    ]
    for t in tables:
        try:
            db.execute(text(f"DELETE FROM {t}"))
        except Exception as e:
            print(f"  [WARN] wipe {t}: {e}")
    db.commit()
    print("✓ 数据库已清空")


# ─────────────────────────── seed ───────────────────────────────────────────

def seed(db: Session) -> None:
    # ── 用户账户 ──────────────────────────────────────────────────
    users = {
        "alice": UserAccount(id=uid(), tenant_id=TENANT, user_id="alice", password_hash=hash_password(PASSWORD), status="active", created_at=ts(200)),
        "bob":   UserAccount(id=uid(), tenant_id=TENANT, user_id="bob",   password_hash=hash_password(PASSWORD), status="active", created_at=ts(190)),
        "carol": UserAccount(id=uid(), tenant_id=TENANT, user_id="carol", password_hash=hash_password(PASSWORD), status="active", created_at=ts(180)),
        "dave":  UserAccount(id=uid(), tenant_id=TENANT, user_id="dave",  password_hash=hash_password(PASSWORD), status="active", created_at=ts(170)),
    }
    for u in users.values():
        db.add(u)

    # 活跃 session（可直接在 UI 登录用）
    for uid_name in ["alice", "bob", "carol", "dave"]:
        db.add(make_session(TENANT, uid_name))

    print("✓ 用户账户 + session 已创建")

    # ── 项目配置 + 成员 ───────────────────────────────────────────
    projects_cfg = [
        ("team-alpha",   "apply", "alice"),
        ("team-beta",    "open",  "bob"),
        ("solo-project", "apply", "dave"),
    ]
    for pid, join_mode, creator in projects_cfg:
        db.add(ProjectConfig(id=uid(), tenant_id=TENANT, project_id=pid, join_mode=join_mode, created_by=creator, created_at=ts(200)))

    members_cfg = [
        # project_id,    user_id,  role
        ("team-alpha",  "alice",  "admin"),
        ("team-alpha",  "bob",    "member"),
        ("team-alpha",  "carol",  "member"),
        ("team-beta",   "bob",    "admin"),
        ("team-beta",   "alice",  "member"),
        ("solo-project","dave",   "admin"),
    ]
    for pid, uid_name, role in members_cfg:
        db.add(ProjectMember(id=uid(), tenant_id=TENANT, project_id=pid, user_id=uid_name, role=role, joined_at=ts(195)))

    print("✓ 项目配置 + 成员已创建")

    # ── 加入申请 ──────────────────────────────────────────────────
    join_requests = [
        # project_id,   user_id,  status,    message
        ("team-beta",  "carol",  "pending",  "希望加入 team-beta 参与协作"),
        ("team-alpha", "dave",   "rejected", "希望加入 team-alpha"),
    ]
    for pid, uid_name, status, msg in join_requests:
        db.add(ProjectJoinRequest(
            id=uid(), tenant_id=TENANT, project_id=pid, user_id=uid_name,
            status=status, message=msg, created_at=ts(50),
        ))

    print("✓ 加入申请已创建")

    # ── 经验（MemoryItem）──────────────────────────────────────────
    # 辅助：创建 MemoryItem 并返回
    def mem(user_id, project_id, title, solutions, trouble_shooting,
            visibility="private", status="active", rating=4, confidence=0.7,
            hours_ago=100, embedding_seed=None):
        m_id = uid()
        e_seed = embedding_seed or abs(hash(title)) % 1000
        return MemoryItem(
            id=m_id, tenant_id=TENANT, user_id=user_id, project_id=project_id,
            scenario_key="manual",
            title=title, solutions=solutions, trouble_shooting=trouble_shooting,
            applicability=["相关场景"], anti_patterns=["避免反模式"],
            problem="", root_cause="", solution_steps=[], verification="",
            visibility=visibility, status=status, rating=rating,
            confidence=confidence, version=1,
            embedding=make_embedding(e_seed),
            created_at=ts(hours_ago), updated_at=ts(hours_ago),
        )

    # alice — team-alpha
    a1 = mem("alice", "team-alpha", "FastAPI 依赖注入最佳实践",
              "使用 Depends() 组合依赖，避免全局状态。",
              "依赖循环时检查 forward reference。", hours_ago=120)
    a2 = mem("alice", "team-alpha", "SQLAlchemy Session 线程安全",
              "每个请求独立 Session，不跨线程共享。",
              "出现 DetachedInstanceError 时检查 expire_on_commit。", hours_ago=110)
    a3 = mem("alice", "team-alpha", "Pydantic v2 model_validator 用法",
              "用 @model_validator(mode='after') 进行跨字段验证。",
              "mode='before' 接收原始 dict，mode='after' 接收 model 实例。", hours_ago=100)
    a4 = mem("alice", "team-alpha", "pytest fixture 隔离数据库",
              "用 tmp_path 创建临时 SQLite，configure_database() 切换。",
              "注意 lru_cache 缓存 Settings 需 cache_clear()。", hours_ago=90)
    a5_dep = mem("alice", "team-alpha", "旧版 ORM 查询写法（已过期）",
                 "不再推荐 session.query() 风格。",
                 "迁移到 select() + scalars()。",
                 status="deprecated", rating=2, confidence=0.3, hours_ago=200)
    a6_grp = mem("alice", "team-alpha", "团队代码审查规范",
                 "PR 必须有 2 人 review，功能分支命名 feat/xxx。",
                 "直接 push main 会触发保护规则。",
                 visibility="group", hours_ago=80)
    a7_grp = mem("alice", "team-alpha", "CI/CD 流水线故障排查",
                 "检查 docker buildx cache 配置，--cache-from 要指定正确。",
                 "本地 act 模拟 GitHub Actions 时注意 secrets 注入方式。",
                 visibility="group", rating=5, confidence=0.9, hours_ago=70)

    # bob — team-alpha
    b1 = mem("bob", "team-alpha", "Docker 多阶段构建优化",
             "builder 阶段安装依赖，final 只复制 dist。",
             "注意 .dockerignore 排除 .git 和 node_modules。", hours_ago=115)
    b2 = mem("bob", "team-alpha", "Git rebase 冲突解决技巧",
             "用 git rerere 记录历史解法，减少重复操作。",
             "rebase 中途 --abort 可回滚。", hours_ago=105)
    b3_grp = mem("bob", "team-alpha", "团队数据库迁移规范",
                 "迁移脚本必须幂等，用 IF NOT EXISTS 保护。",
                 "回滚脚本与前向脚本一同提交。",
                 visibility="group", hours_ago=95)

    # bob — team-beta
    b4 = mem("bob", "team-beta", "React Query 缓存策略",
             "staleTime=5min 配合 refetchOnWindowFocus=false。",
             "避免过于频繁的 invalidateQueries。", hours_ago=85)
    b5 = mem("bob", "team-beta", "TypeScript 类型断言最佳实践",
             "优先用类型守卫而不是 as 断言。",
             "unknown 比 any 更安全，配合 typeof/instanceof 使用。", hours_ago=75)
    b6_grp = mem("bob", "team-beta", "前端性能优化 checklist",
                 "code splitting, lazy import, 图片 webp 格式。",
                 "Lighthouse 分数低于 80 必须优化再上线。",
                 visibility="group", hours_ago=65)

    # carol — team-alpha
    c1 = mem("carol", "team-alpha", "Python 异步编程 asyncio 要点",
             "避免在 async 函数中调用同步阻塞 IO。",
             "使用 asyncio.run_in_executor 封装同步库。", hours_ago=108)
    c2 = mem("carol", "team-alpha", "Redis 缓存穿透防护",
             "布隆过滤器 + 空值缓存双重保护。",
             "缓存击穿用分布式锁，缓存雪崩用随机过期时间。", hours_ago=98)

    # dave — solo-project
    d1 = mem("dave", "solo-project", "Nginx 反向代理配置",
             "upstream 块 + proxy_pass，开启 keepalive。",
             "gzip 压缩级别 6 是性能与压缩率的平衡点。", hours_ago=130)
    d2 = mem("dave", "solo-project", "Linux 性能排查工具链",
             "top/htop/vmstat/iostat/strace/perf 组合使用。",
             "perf stat 分析 CPU 事件，perf record+report 找热点。", hours_ago=120)
    d3 = mem("dave", "solo-project", "SSL 证书自动续期 Certbot",
             "certbot renew --pre-hook / --post-hook 配合 nginx reload。",
             "Let's Encrypt 频率限制：每域名每周 5 次。", hours_ago=110)

    all_mems = [a1, a2, a3, a4, a5_dep, a6_grp, a7_grp,
                b1, b2, b3_grp, b4, b5, b6_grp,
                c1, c2,
                d1, d2, d3]
    for m in all_mems:
        db.add(m)

    print(f"✓ {len(all_mems)} 条经验已创建")

    # ── 草稿（MemoryDraft）────────────────────────────────────────
    drafts = [
        MemoryDraft(
            id=uid(), tenant_id=TENANT, user_id="alice", project_id="team-alpha",
            session_id=uid(), scenario_key="bug_fix",
            payload={"title": "待完善：Alembic 迁移回滚策略", "solutions": "草稿内容...", "trouble_shooting": "", "applicability": [], "anti_patterns": [], "confidence": 0.5},
            raw_context={"messages": [{"role": "user", "content": "如何回滚 alembic migration？"}]},
            status="draft", created_at=ts(5),
        ),
        MemoryDraft(
            id=uid(), tenant_id=TENANT, user_id="bob", project_id="team-beta",
            session_id=uid(), scenario_key="feature",
            payload={"title": "待完善：Vite 热更新配置", "solutions": "草稿...", "trouble_shooting": "", "applicability": [], "anti_patterns": [], "confidence": 0.5},
            raw_context={"messages": [{"role": "user", "content": "vite hmr 在容器里不工作？"}]},
            status="draft", created_at=ts(3),
        ),
    ]
    for d in drafts:
        db.add(d)

    print(f"✓ {len(drafts)} 条草稿已创建")

    # ── 分享（MemoryShare）────────────────────────────────────────
    # 1. alice → bob: 分享 a1（用户分享，待接受）
    share_alice_to_bob = MemoryShare(
        id=uid(), tenant_id=TENANT, memory_id=a1.id,
        from_user_id="alice", to_user_id="bob", to_project_id=None,
        mode="readonly", status="active", created_at=ts(30),
    )
    # 2. alice → team-beta: 分享 a6_grp（项目分享，待接受）
    share_alice_to_teambeta = MemoryShare(
        id=uid(), tenant_id=TENANT, memory_id=a6_grp.id,
        from_user_id="alice", to_user_id=None, to_project_id="team-beta",
        mode="readonly", status="active", created_at=ts(25),
    )
    # 3. bob → alice: 分享 b4（用户分享，alice 已接受）
    share_bob_to_alice = MemoryShare(
        id=uid(), tenant_id=TENANT, memory_id=b4.id,
        from_user_id="bob", to_user_id="alice", to_project_id=None,
        mode="readonly", status="accepted",
        accepted_by_user_id="alice", accepted_memory_id=uid(),  # 克隆副本 id（仅示意）
        created_at=ts(40),
    )
    # 4. bob → carol: 分享 b1（用户分享，待接受）
    share_bob_to_carol = MemoryShare(
        id=uid(), tenant_id=TENANT, memory_id=b1.id,
        from_user_id="bob", to_user_id="carol", to_project_id=None,
        mode="readonly", status="active", created_at=ts(15),
    )
    # 5. carol → alice: 已被 alice 撤销
    share_carol_to_alice = MemoryShare(
        id=uid(), tenant_id=TENANT, memory_id=c1.id,
        from_user_id="carol", to_user_id="alice", to_project_id=None,
        mode="readonly", status="revoked", created_at=ts(60),
    )

    shares = [share_alice_to_bob, share_alice_to_teambeta, share_bob_to_alice,
              share_bob_to_carol, share_carol_to_alice]
    for s in shares:
        db.add(s)

    print(f"✓ {len(shares)} 条分享已创建")

    db.commit()
    print()
    print("=" * 56)
    print("  演示数据注入完成！")
    print("=" * 56)
    print()
    print("  登录账户（密码均为 demo123）：")
    print("    alice  — team-alpha 管理员，team-beta 成员")
    print("    bob    — team-alpha 成员，team-beta 管理员")
    print("    carol  — team-alpha 成员，有待审入组申请")
    print("    dave   — solo-project 管理员（独立）")
    print()
    print("  功能验证清单（UI 侧）：")
    print("  ✓ 登录/注销/修改密码")
    print("  ✓ 总览：经验统计、待收分享数量")
    print("  ✓ 我的经验：private/group、active/deprecated")
    print("  ✓ 搜索/检索经验")
    print("  ✓ 创建经验（手动 + group 可见）")
    print("  ✓ 编辑/删除/恢复经验")
    print("  ✓ 分享经验（用户/项目）")
    print("  ✓ 接受/拒绝/撤销分享")
    print("  ✓ 项目列表：切换项目、已加入/待加入标签")
    print("  ✓ 退出项目（member 退出，admin 唯一则拒绝）")
    print("  ✓ 项目管理：成员列表、审批申请、加入模式")
    print("  ✓ 项目经验：group 可见经验、过期/恢复操作")
    print("  ✓ carol 的待审加入申请（用 bob 登录审批）")
    print("  ✓ dave 独立项目，无法查看 team-* 数据")
    print("=" * 56)


# ─────────────────────────── main ───────────────────────────────────────────

if __name__ == "__main__":
    engine = get_engine()
    initialize_database(Base.metadata)

    with Session(engine) as db:
        print("正在清空数据库...")
        wipe_all(db)
        print("正在注入演示数据...")
        seed(db)
