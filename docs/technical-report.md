# ProExp 技术报告

版本：`v0.4.0`

## 1. 概览

ProExp 是一个面向工程经验沉淀与复用的轻量系统，支持：
- HTTP API
- Web 用户/管理员页面
- MCP 接入
- 经验上传、检索、更新、分享
- 基于 embedding 的检索与多 space 管理

## 2. 系统组成

### 2.1 接入面
- `app/main.py`：FastAPI HTTP 服务
- `app/mcp_server.py`：MCP 服务
- `ui/user.html`：用户 UI
- `ui/admin.html`：管理员 UI

### 2.2 核心服务
- `app/services/memory_service.py`：经验生命周期主服务
- `app/retrieval/`：候选加载、middleware、打分与检索调度
- `app/services/embedding_client.py`：embedding 生成
- `app/services/llm_client.py`：草稿抽取

## 3. MCP facade 设计

当前 MCP 采用 facade 模式，只暴露：
- `help`
- `call`

设计目标：
- 控制对外 surface area
- 通过渐进暴露降低接口学习成本
- 避免普通 agent 直接面对大量原子工具

### 3.1 渐进暴露原则

- `help(topic="overview")`：只给简要目录
- `help(action="...")`：只展开一个动作
- `call(action="...", arguments={...})`：真正执行

## 4. 检索与 embedding 设计

### 4.1 检索流程

当前检索流程：
1. 加载候选经验
2. 生成 query embedding
3. 优先读取当前 active embedding space 下的 `memory_embedding`
4. 若缺失，则 fallback 到 `memory_item.embedding`
5. 按相似度、置信度和时间衰减打分

### 4.2 embedding space

space ID 规则：
- `{normalized_model}__{embedding_dimension}__card_v1`

### 4.3 当前默认模型配置

默认值：
- `EMBEDDING_MODEL=text-embedding-v4`
- `EMBEDDING_DIMENSION=1024`

可切换为：
- `text-embedding-v3`
- `text-embedding-v2`

### 4.4 重建策略

系统支持：
- preview
- rebuild
- force rebuild
- 跳过 `same_hash_active_exists`
- 混合场景下“已有则跳过，缺失则新增”

## 5. 冲突处理

### 5.1 用户侧原则

冲突不是自动覆盖用户知识，而是要求显式确认。

### 5.2 MCP 行为

- 标题冲突：
  - 只允许放弃或更新
- 相似度过高：
  - 允许放弃、更新、强行提交

### 5.3 安全更新流程

推荐顺序：
1. `get`
2. 阅读当前经验
3. 重组为最终版本
4. `update`

## 6. 用户 token 机制

### 6.1 Web UI

- 登录成功后，浏览器本地保存 `session token`
- 页面顶部和侧边栏展示 token 缩略信息
- 支持一键复制 token

### 6.2 MCP

用户态动作支持：
- 显式 `session_token`
- 或通过环境变量注入：
  - `PROEXP_MCP_SESSION_TOKEN`
  - `MCP_SESSION_TOKEN`

## 7. 测试覆盖概况

当前重点验证包含：
- API 基础流程
- MCP facade 与渐进暴露
- 冲突确认与更新
- embedding space 切换 / 重建 / fallback
- 用户 UI / 管理 UI 基础路由
- 真实 DashScope embedding 模型兼容性
- 真实 Codex agent 使用 `help/call` 的能力

## 8. 当前限制

- 更适合内网、小团队、单节点部署
- embedding space 管理仍偏管理员内部能力
- 用户侧不应理解 space 细节
- 当前没有完整后台任务队列支撑超大规模重建
