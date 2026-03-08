# ProExp MCP 接入说明（Agent 侧零代码改动）

## 结论

已提供独立 MCP Server：`app/mcp_server.py`。

你不需要改 agent 业务代码，只需在 agent 的 MCP 配置里注册一个 server 进程。

## 提供的 MCP Tools

1. `memory_health`
2. `memory_help`
3. `memory_retrieve`
4. `memory_draft`
5. `memory_finalize_session`
6. `memory_commit`
7. `memory_feedback`
8. `memory_group_create`
9. `memory_group_add_member`
10. `memory_group_list_for_user`
11. `memory_share`
12. `memory_share_accept`
13. `memory_admin_stats`
14. `memory_list_user`
15. `memory_user_insights`
16. `memory_admin_list`
17. `memory_admin_update`
18. `memory_share_list`
19. `memory_get`

这些工具直接复用后端 `MemoryService`，不会经过 HTTP 二次代理。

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

## 常见 Agent MCP 配置示例

```json
{
  "mcpServers": {
    "proexp": {
      "command": "python",
      "args": ["-m", "app.mcp_server"],
      "env": {
        "DATABASE_URL": "postgresql+psycopg://postgres:postgres@127.0.0.1:5432/memory_orchestrator",
        "DATABASE_ENABLE_PGVECTOR": "true",
        "LLM_BASE_URL": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "LLM_API_KEY": "<your_key>",
        "LLM_MODEL": "qwen3.5-35b-a3b",
        "EMBEDDING_BASE_URL": "https://dashscope.aliyuncs.com/compatible-mode/v1",
        "EMBEDDING_API_KEY": "<your_key>",
        "EMBEDDING_MODEL": "text-embedding-v4",
        "EMBEDDING_DIMENSION": "1024"
      }
    }
  }
}
```

## 推荐使用策略（30B场景）

1. 首次接入或用户不熟悉时，先调用 `memory_help()`，默认只返回简短总览。
2. 若用户想继续看写法或检索技巧，再调用 `memory_help(topic="write")` 或 `memory_help(topic="search")`。
3. 会话结束优先调用 `memory_finalize_session(auto_commit=false)`。
4. 用户确认并评分后再调用 `memory_commit`。
5. 会话开始先调用 `memory_retrieve` 注入经验。

## 渐进暴露的 help 用法

1. 默认：`memory_help()`
- 返回最短总览，只告诉用户可以继续看“写经验”或“检索经验”。

2. 查看如何编写经验：`memory_help(topic="write")`
- 会说明标题、解决方案、排查信息分别怎么写。
- 会提示：尽量保留英文命令、报错原文、包名/框架名，以提升后续检索命中率。
- 通过 `memory_upload` 上传时不再指定 `project_id`，系统会自动写入该用户的专属项目：`{user_id}_private_project`。

3. 查看如何检索经验：`memory_help(topic="search")`
- 会说明查询词应优先包含原始报错、命令、框架名。
- 同样建议优先传英文 query 或英文错误片段。

5. 检索与查看详情分两步：
- 先用 `memory_search(...)` 获取轻量命中项，只返回 `memory_id`、`title`、`score`。
- 再用 `memory_get(session_token=..., memory_id=...)` 精确获取该条经验的完整内容。

4. 需要更细说明时，再追加 `detail_level="guide"` 或 `detail_level="examples"`。

## 分组与分享建议

1. 用 `memory_group_create` + `memory_group_add_member` 维护用户分组。
2. 群组场景提交时使用 `memory_commit(... visibility=\"group\", group_id=\"...\")`。
3. 分享使用 `memory_share(mode=\"readonly\")`，接收方通过 `memory_share_accept` 克隆成私有经验。
4. 统计看板用 `memory_admin_stats`。

## 注意事项

1. `AUTH_ENABLED` 仅用于 FastAPI HTTP 接口，不影响 MCP 直连模式。
2. MCP 进程和 API 进程可共存，也可只运行 MCP 进程。
3. 若数据库是 Postgres 且启用 pgvector，启动时会尝试创建 `vector` 扩展。
4. 用户态 MCP 工具可直接传 `session_token`；如果不想每次传，也可在 MCP server 进程环境里设置 `PROEXP_MCP_SESSION_TOKEN`（或兼容 `MCP_SESSION_TOKEN`）作为默认 token。
