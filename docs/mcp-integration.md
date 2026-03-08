# ProExp MCP 接入说明（Agent 侧零代码改动）

## 结论

当前仓库提供独立 MCP Server：`app/mcp_server.py`。

与旧版本不同，当前 MCP 只对外暴露两个 facade 工具：
- `help`
- `call`

也就是说，客户端看到的 `list_tools` 结果应只有这两个工具；具体业务能力通过 `call(action="...")` 分发。

## 当前可用 action

### 基础

- `health`
- `auth_session`
- `project_list`

### 用户读写

- `upload`
- `update`
- `search`
- `get`
- `retrieve`（兼容旧流程，返回完整检索项；新接入更推荐 `search + get`）
- `draft`
- `finalize_session`
- `commit`
- `feedback`

### 协作

- `share`
- `share_accept`
- `share_list`
- `list_user`
- `user_insights`

### 管理

- `admin_stats`
- `admin_list`
- `admin_update`

## 启动方式

默认 stdio（推荐）：

```bash
python -m app.mcp_server
```

可选 transport：

```bash
MCP_TRANSPORT=sse python -m app.mcp_server
MCP_TRANSPORT=streamable-http MCP_MOUNT_PATH=/mcp python -m app.mcp_server
```

说明：
- `sse` 默认挂载路径是 `/sse`
- `streamable-http` 默认挂载路径是 `/mcp`

## 常见 MCP 配置示例

```json
{
  "mcpServers": {
    "proexp": {
      "command": "python",
      "args": ["-m", "app.mcp_server"],
      "env": {
        "DATABASE_URL": "sqlite:///./memory.db",
        "LLM_BASE_URL": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "LLM_API_KEY": "<your_key>",
        "LLM_MODEL": "qwen3.5-35b-a3b",
        "EMBEDDING_MODEL": "text-embedding-v4",
        "EMBEDDING_DIMENSION": "1024"
      }
    }
  }
}
```

## 推荐使用方式

### 1. 先用 `help` 做渐进暴露

推荐顺序：
- `help(topic="overview")`
- `help(action="project_list", detail_level="guide")`
- `help(action="search", detail_level="guide")`
- `help(action="upload", detail_level="examples")`

### 2. 再用 `call` 真正执行

示例：

```python
call(action="project_list", arguments={"session_token": "<token>"})
call(action="search", arguments={"session_token": "<token>", "query": "pnpm install EACCES", "top_k": 5})
call(action="get", arguments={"session_token": "<token>", "memory_id": "..."})
call(action="upload", arguments={"session_token": "<token>", "title": "...", "solutions": "...", "trouble_shooting": "..."})
```

### 3. 检索建议

新接入优先：
1. `search`：拿轻量命中项（`memory_id` / `title` / `score`）
2. `get`：读取完整经验内容

这样做的好处：
- 减少首轮上下文体积
- 让 agent 先判断是否真的需要拉全文
- 与当前 facade 的帮助文档和调用形态一致

### 4. 写入建议

常见写入路径：
- `upload`：直接创建一条私有经验
- `update`：按 `memory_id` 更新自己拥有的经验
- `draft` / `finalize_session` / `commit`：做完整的会话沉淀闭环

注意：
- `upload` 会自动写入 `{user_id}_private_project`
- `upload` 固定创建 `private` 经验
- 如果你要创建项目经验，应走 Web UI 或 HTTP 接口 `/v1/memory/user/create`

## session token 与身份解析

以下用户态 action 支持通过 `session_token` 或环境变量解析当前用户：
- `auth_session`
- `project_list`
- `upload`
- `update`
- `search`
- `get`

可用环境变量：
- `PROEXP_MCP_SESSION_TOKEN`
- `MCP_SESSION_TOKEN`

说明：
- 某些协作 / 管理 action 直接映射服务方法，因此采用显式 `user_id` / `project_id` 参数，而不是自动解析 `session_token`
- `AUTH_ENABLED` 只影响 FastAPI HTTP 接口，不影响 MCP 直连模式

## 会话沉淀推荐策略

1. 会话开始先 `search`
2. 对高分候选再 `get`
3. 会话结束优先 `finalize_session(auto_commit=false)`
4. 用户确认并评分后再 `commit`
5. 若用户明确“有帮助 / 无帮助”，再写 `feedback`

## 注意事项

1. 当前 facade 已不再把每个业务能力都直接暴露成 MCP tool 名称。
2. 如果你的客户端还在调用 `memory_search`、`memory_upload` 这类旧工具名，需要迁移到 `call(action="search")`、`call(action="upload")`。
3. `retrieve` 为兼容动作，仍可使用，但新的 agent 流程更推荐 `search + get`。
4. 若数据库是 PostgreSQL 且启用 pgvector，启动时仍会尝试创建 `vector` 扩展。
