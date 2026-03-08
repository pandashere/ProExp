# ProExp 管理员指南

版本：`v0.4.0`

## 1. 管理入口

默认管理员入口：
- `http://127.0.0.1:8080/ui/admin`

管理员主要能力：
- 查看统计数据
- 查看项目和用户概览
- 管理分享记录
- 管理经验内容和状态
- 查看经验向量状态
- 预览和执行向量重建

## 2. 管理员配置

管理员接口默认开启 key 校验。

关键环境变量：
- `ADMIN_AUTH_ENABLED=true`
- `ADMIN_API_KEYS=admin-change-me`

生产环境必须替换默认 key。

## 3. 经验管理

管理员可在“经验管理”页中：
- 按用户 / 项目 / 状态 / 可见范围筛选经验
- 编辑标题、解决方案、排查过程
- 调整状态和可见性
- 废弃或恢复经验

## 4. 向量状态与重建

### 4.1 为什么需要管理员关注

embedding 对普通用户是透明的，但管理员需要处理：
- 新增模型或切换默认模型
- 迁移到新的 embedding space
- 检测旧经验是否缺失该 space 的向量
- 发现内容已变更但向量未同步的情况

### 4.2 当前管理页能力

在经验管理页中，管理员可以看到：
- 当前向量状态
- 目标 space 下是否已有可用 embedding
- 内容 hash 是否与当前经验一致

批量栏支持：
- 选择目标 embedding space
- 开启“强制全部重建”
- 先做 `preview`
- 再执行 `rebuild`

单条编辑区支持：
- 查看当前向量状态
- 直接“重建当前向量”

### 4.3 预览重建的意义

`preview` 会告诉管理员：
- 哪些经验需要重建
- 哪些经验会被跳过
- 跳过原因是什么

典型跳过原因：
- `same_hash_active_exists`
  - 说明该经验在当前 space 已有可复用向量，不需要重复生成

典型重建原因：
- `embedding_missing_for_space`
- `content_changed_since_last_embedding`

### 4.4 强制重建

如果开启 `force=true`：
- 即使当前 space 已有有效 embedding
- 也会重新生成

推荐仅在以下场景使用：
- 模型参数发生变化
- 需要全量重刷索引
- 已确认要重建整批 embedding

## 5. embedding space 的管理原则

管理员应把 embedding space 当作系统内部能力，而不是用户概念。

当前 space 命名规则：
- `{model}__{dimension}__card_v1`

例子：
- `text-embedding-v4__1024__card_v1`
- `text-embedding-v3__1024__card_v1`
- `text-embedding-v2__1536__card_v1`

## 6. 模型切换建议

切换 embedding 模型时建议：
1. 先在新模型下创建或启用新 space
2. 先做 preview
3. 再分批 rebuild
4. 验证检索质量
5. 再全面切换默认查询空间

## 7. 推荐运维动作

### 7.1 服务启动

API 服务：
- `./scripts/restart_service.sh`

MCP HTTP 服务：
- `MCP_TRANSPORT=streamable-http MCP_PORT=8001 python -m app.mcp_server`

### 7.2 健康检查

- API：`GET /health`
- MCP：通过 HTTP MCP 客户端做 `initialize` / `list_tools`

### 7.3 变更后验证

每次做以下变更后建议执行回归：
- 更换 embedding 模型
- 重建大批量经验向量
- 修改冲突处理逻辑
- 修改 MCP facade 接口

## 8. 风险提示

- 不要让普通用户直接操作 embedding space
- 不要在没有 preview 的情况下做大批量强制重建
- 不要把管理员 key 和用户 token 混用
- 生产环境不要使用默认 `admin-change-me`
