# ProExp Code Agent 接入方案

## 目标

让 Code Agent 在不改核心推理逻辑的情况下，接入记忆闭环：
1. 会话开始先检索历史经验
2. 任务执行中持续采集上下文
3. 会话结束沉淀草稿并按评分提交

## 接入方式选择

1. MCP 封装接入（当前推荐）
- 直接使用 `python -m app.mcp_server`
- 在 agent 侧只需增加 MCP server 配置，不改业务代码
- 工具名：`memory_retrieve/memory_finalize_session/memory_commit/memory_feedback`
- 分组/分享/统计可用扩展工具：`memory_group_create/memory_group_add_member/memory_share/memory_share_accept/memory_admin_stats`

2. 直接 HTTP 工具接入（备选）
- 在 agent 的工具层新增 4 个 HTTP 工具：
  - `memory_retrieve`
  - `memory_finalize`
  - `memory_commit`
  - `memory_feedback`
- 优点：最小改造、上线快

## 最小接入时序

1. 会话开始（before first response）
- 调 `POST /v1/memory/retrieve`
- query 由当前任务目标 + 初始错误线索组成
- 将 TopK 结果注入 system/tool context

2. 会话执行中（after each tool run）
- 累积 `tool_trace`:
  - `command`
  - `error`
  - `exit_code`
  - `changed_files`
  - `duration_ms`
- 累积最近 `conversation_window`

3. 会话结束（task resolved/abort/idle timeout）
- 调 `POST /v1/memory/session/finalize`，建议 `auto_commit=false`
- 让用户确认草稿并评分后再调 `POST /v1/memory/commit`

4. 任务后反馈（可选）
- 若用户明确“有帮助/无帮助”，调 `POST /v1/memory/feedback`

5. 分组筛选（可选）
- 检索时可传 `group_ids`，实现用户侧按分组筛选

## 请求映射规范

1. `tenant_id`
- 单租户先固定 `default`

2. `user_id`
- 用当前登录用户 ID 或平台 UID

3. `project_id`
- 建议优先使用仓库标识（如 repo slug）
- 兜底可用 workspace id

4. `session_id`
- 用一次任务会话 UUID

## Agent 侧工具定义建议

1. `memory_retrieve(query, user_id, project_id, tenant_id="default", top_k=5)`
- 返回经验列表，注入上下文

2. `memory_finalize(session_context, auto_commit=false, user_rating=null)`
- 返回 draft（以及可选 commit 结果）

3. `memory_commit(draft_id, user_rating, edited_content=null, tenant_id, user_id, project_id)`
- 正式提交记忆

4. `memory_feedback(memory_id, useful, score, tenant_id, user_id, project_id)`
- 回写效果

## 伪代码示例（Python）

```python
import requests

BASE = "http://127.0.0.1:8080"


def on_session_start(state):
    query = state.task + "\n" + (state.initial_error or "")
    payload = {
        "tenant_id": state.tenant_id,
        "user_id": state.user_id,
        "project_id": state.project_id,
        "query": query,
        "top_k": 5,
    }
    memories = requests.post(f"{BASE}/v1/memory/retrieve", json=payload, timeout=10).json()["items"]
    state.inject_memory_context(memories)


def on_session_end(state):
    session_context = {
        "tenant_id": state.tenant_id,
        "user_id": state.user_id,
        "project_id": state.project_id,
        "session_id": state.session_id,
        "conversation_window": state.recent_messages[-20:],
        "tool_trace": state.tool_trace,
        "artifact_diff": state.diff_summary,
        "user_feedback": {"resolved": state.resolved},
    }
    draft = requests.post(
        f"{BASE}/v1/memory/session/finalize",
        json={"session_context": session_context, "auto_commit": False},
        timeout=20,
    ).json()["draft"]

    rating = state.ask_user_rating(draft)
    requests.post(
        f"{BASE}/v1/memory/commit",
        json={
            "tenant_id": state.tenant_id,
            "user_id": state.user_id,
            "project_id": state.project_id,
            "draft_id": draft["draft_id"],
            "user_rating": rating,
        },
        timeout=10,
    )
```

## 30B 场景下的建议

1. 必做
- 默认 `auto_commit=false`
- 强制用户评分后再入库

2. 建议
- `conversation_window` 控制在最近 12~20 轮
- `tool_trace` 传结构化字段，不传超长原始日志

3. 失败兜底
- 任何记忆接口失败都不能阻断主任务
- 失败时只记录 warning，继续 agent 主流程

## 与现有后端接口对应

- 草稿：`POST /v1/memory/draft`
- 会话结束：`POST /v1/memory/session/finalize`
- 提交：`POST /v1/memory/commit`
- 检索：`POST /v1/memory/retrieve`
- 反馈：`POST /v1/memory/feedback`

## 推荐上线顺序

1. 先接 `retrieve + finalize(draft-only)`
2. 再接 `commit(用户评分后)`
3. 最后接 `feedback`
