# ProExp Code Agent 接入方案

## 目标

让 Code Agent 在不改核心推理逻辑的情况下，接入记忆闭环：
1. 会话开始先检索历史经验
2. 任务执行中持续采集上下文
3. 会话结束沉淀草稿并在用户确认后提交

## 接入方式选择

### 1. MCP facade 接入（当前推荐）

- 直接运行 `python -m app.mcp_server`
- agent 侧只需注册 MCP server，不需要把每个记忆能力都写成独立工具
- 当前对外 MCP tool 只有：`help`、`call`
- 常用 action：
  - `project_list`
  - `search`
  - `get`
  - `draft`
  - `finalize_session`
  - `commit`
  - `feedback`
  - `upload`
  - `update`

推荐原因：
- 与仓库当前实现一致
- 支持 `help(action="...")` 做渐进式说明
- 适合通用 agent 或多模型场景

### 2. 直接 HTTP 工具接入（备选）

在 agent 的工具层直接接这些 HTTP 接口：
- `POST /v1/memory/retrieve`
- `POST /v1/memory/session/finalize`
- `POST /v1/memory/commit`
- `POST /v1/memory/feedback`

需要用户协作 / 项目能力时，还可以补充：
- `POST /v1/memory/share`
- `POST /v1/memory/share/accept`
- `POST /v1/project/create`
- `POST /v1/project/join/request`
- `POST /v1/project/join/review`
- `POST /v1/project/settings/update`

## 最小接入时序

### 1. 会话开始

推荐两种做法：

- MCP：
  - `call(action="search", arguments={...})`
  - 对高分结果再 `call(action="get", arguments={...})`

- HTTP：
  - 调 `POST /v1/memory/retrieve`
  - 将 TopK 结果注入 system/tool context

### 2. 会话执行中

持续累积：
- `conversation_window`
- `tool_trace`
- `artifact_diff`
- 用户是否已解决问题等反馈信号

### 3. 会话结束

推荐：
- 调 `POST /v1/memory/session/finalize`，设置 `auto_commit=false`
- 让用户确认草稿并评分后，再调 `POST /v1/memory/commit`

### 4. 任务后反馈（可选）

若用户明确表达“有帮助 / 无帮助”：
- 调 `POST /v1/memory/feedback`

## 请求映射规范

### 1. `tenant_id`

- 单租户先固定 `default`

### 2. `user_id`

- 使用当前登录用户 ID 或平台 UID

### 3. `project_id`

- 建议优先使用仓库标识、workspace ID 或业务项目 ID
- 对于项目经验，`project_id` 就是其作用域边界
- 不再使用旧的 `group_id` 概念

### 4. `session_id`

- 使用单次任务会话 UUID 或平台会话 ID

## 检索参数建议

### HTTP 直接接入时

`/v1/memory/retrieve` 当前关键参数包括：
- `project_id`
- `query`
- `top_k`
- `project_ids`
- `include_group_memories`
- `include_shared_memories`

建议：
- 当前项目检索时：`project_ids=[]`
- 跨多个项目检索时：显式传 `project_ids`
- 根据场景决定是否包含项目经验和分享经验

### MCP facade 接入时

推荐：
- 先 `search(query=..., top_k=...)`
- 再用 `get(memory_id=...)` 拉取全文

说明：
- `retrieve` 仍然可用，但属于兼容动作
- 新接入更推荐 `search + get`

## Agent 侧工具定义建议

### MCP 模式

建议在 agent 内部封装以下高层动作：
- `memory_search_context`
- `memory_finalize_draft`
- `memory_commit_after_confirmation`
- `memory_feedback_if_available`

它们底层分别调用：
- `call(action="search")`
- `call(action="get")`
- `call(action="finalize_session")`
- `call(action="commit")`
- `call(action="feedback")`

### HTTP 模式

建议工具签名：
1. `memory_retrieve(query, user_id, project_id, tenant_id="default", top_k=5, project_ids=None, include_group_memories=True, include_shared_memories=True)`
2. `memory_finalize(session_context, auto_commit=False, user_rating=None)`
3. `memory_commit(draft_id, user_rating, edited_content=None, tenant_id="default", user_id=None, project_id=None, visibility="private")`
4. `memory_feedback(memory_id, useful, score, tenant_id="default", user_id=None, project_id=None)`

## 伪代码示例（Python / HTTP）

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
        "project_ids": [],
        "include_group_memories": True,
        "include_shared_memories": True,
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
            "visibility": "private",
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
- 检索阶段先轻量命中，再按需拉全文

3. 失败兜底
- 任何记忆接口失败都不能阻断主任务
- 失败时只记录 warning，继续 agent 主流程

## 与现有后端接口对应

- 草稿：`POST /v1/memory/draft`
- 会话结束：`POST /v1/memory/session/finalize`
- 提交：`POST /v1/memory/commit`
- 检索：`POST /v1/memory/retrieve`
- 反馈：`POST /v1/memory/feedback`
- 分享：`POST /v1/memory/share`
- 项目创建：`POST /v1/project/create`

## 推荐上线顺序

1. 先接 `retrieve` 或 `search + get`
2. 再接 `finalize(draft-only)`
3. 然后接 `commit(用户评分后)`
4. 最后接 `feedback`
