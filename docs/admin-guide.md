# ProExp 管理员指南

版本：`v0.5.0`

## 1. 管理入口

默认管理员入口：
- `http://127.0.0.1:8080/ui/admin`

当前管理员主要能力：
- 查看统计总览
- 查看用户、项目、分享和经验概览
- 删除用户、重置用户密码、删除项目
- 管理分享记录
- 管理经验内容、状态、可见范围、置信度与热度相关信息
- 查看 embedding space 与向量状态
- 预览和执行向量重建

## 2. 管理员鉴权与配置

当前代码中的管理员鉴权逻辑如下：
- `ADMIN_AUTH_ENABLED=true` 时会尝试校验管理员请求
- 如果配置了 `ADMIN_API_KEYS`，管理员接口要求合法的 `X-Admin-Key`
- 如果没有 `ADMIN_API_KEYS`，但配置了 `AUTH_API_KEYS`，管理员接口会退回使用用户 API key 集合
- 如果两者都未配置，当前实现会记录 warning，并放行管理员接口

这意味着：
- 代码默认并没有内置固定的 `admin-change-me`
- `admin-change-me` 只出现在测试或示例场景中，不应被当成运行时默认值
- 生产环境必须显式配置 `ADMIN_API_KEYS`

推荐环境变量：
- `ADMIN_AUTH_ENABLED=true`
- `ADMIN_API_KEYS=<strong-random-key>[,<another-key>]`

如需同时开启普通 API key 鉴权，可再配置：
- `AUTH_ENABLED=true`
- `AUTH_API_KEYS=<user-api-key>[,<another-key>]`

## 3. 管理页面能做什么

### 3.1 统计总览

总览页会展示：
- 总经验数 / 活跃经验 / 已过期经验
- 私有 / 项目 / 分享经验分布
- 草稿数、项目数、项目成员数、分享数、已接受分享数
- 平均评分、平均置信度

### 3.2 用户管理

“用户管理”页支持：
- 查看用户经验数、分享进出数、最近活跃时间
- 查看某个用户的经验
- 删除用户账号及其登录会话
- 直接重置用户密码

相关接口：
- `/v1/admin/user/delete`
- `/v1/admin/user/change-password`

### 3.3 项目总览

“项目总览”页支持：
- 查看当前系统中的项目 ID
- 删除项目配置和成员关系

删除项目后的当前行为：
- 该项目的成员关系和配置会被移除
- 原先属于该项目且可见范围为 `group` 的经验会回落为 `private`

相关接口：
- `/v1/admin/project/delete`

### 3.4 分享管理

“分享管理”页支持：
- 查看全部分享记录
- 按状态筛选分享
- 直接创建只读分享
- 撤回分享

分享目标支持：
- `to_user_id`
- `to_project_id`

相关接口：
- `/v1/admin/share/list`
- `/v1/admin/share/revoke`
- `/v1/memory/share`

### 3.5 经验管理

“经验管理”页支持：
- 按用户 / 项目 / 状态 / 可见范围筛选经验
- 编辑标题、解决方案、排查过程
- 调整 `status` 和 `visibility`
- 执行“过期 / 恢复”
- 查看 embedding 状态、版本、热度、更新频次等信息
- 直接点击修改经验的置信度与热度覆盖值

从 `v0.5.0` 开始：
- 经验列表中的置信度按区间着色显示
- 经验列表中的热度支持直接点击后手动修改
- 这两项修改会通过 `/v1/admin/memory/update` 落库

相关接口：
- `/v1/admin/memory/list`
- `/v1/admin/memory/update`
- `/v1/admin/embedding/spaces/list`
- `/v1/admin/embedding/rebuild/preview`
- `/v1/admin/embedding/rebuild`

## 4. 草稿与冲突流程的管理视角

### 4.1 draft 流程

系统仍保留 draft 流程：
- `/v1/memory/draft` 生成草稿
- `/v1/memory/commit` 提交草稿

当前产品策略是：
- 用户自己在用户页“草稿箱”查看和删除 draft
- 管理员侧主要通过统计总览感知草稿规模，不额外提供复杂的草稿后台

### 4.2 同标题与相似经验冲突

从 `v0.5.0` 开始，后端冲突处理策略为：
- 同标题：不再静默覆盖，必须返回确认提示
- 相似经验：必须返回相似经验的标题和 `memory_id`
- 系统会强烈建议先检索并阅读已有经验，再决定是否更新已有经验或仍然新建

管理员在处理用户反馈或排查问题时，应优先确认：
- 用户是否看到了冲突提醒
- 用户是否先查看了已有经验
- 是否存在 agent 未经用户确认就直接覆盖或强制新建的误用

## 5. 向量状态与重建

### 5.1 为什么管理员需要关注

embedding 对普通用户基本透明，但管理员需要处理：
- 新增或切换 embedding 模型
- 迁移到新的 embedding space
- 检测旧经验是否缺失当前 space 的向量
- 发现经验内容已变更但向量尚未同步的情况

### 5.2 当前管理页能力

在经验管理页中，管理员可以看到：
- 当前向量状态
- 当前目标 space 下是否已有可用 embedding
- 内容 hash 是否与当前经验一致
- 经验是否仍仅依赖 legacy embedding

批量栏支持：
- 选择目标 embedding space
- 开启“强制全部重建”
- 先做 `preview`
- 再执行 `rebuild`

单条编辑区支持：
- 查看当前向量状态
- 直接“重建当前向量”

### 5.3 预览重建的意义

`preview` 会告诉管理员：
- 哪些经验需要重建
- 哪些经验会被跳过
- 跳过原因是什么

典型跳过原因：
- `same_hash_active_exists`

典型重建原因：
- `embedding_missing_for_space`
- `content_changed_since_last_embedding`

### 5.4 强制重建

如果开启 `force=true`：
- 即使当前 space 已有有效 embedding，也会重新生成

推荐仅在以下场景使用：
- 模型参数发生变化
- 需要全量重刷索引
- 已确认要重建整批 embedding

## 6. embedding space 的管理原则

embedding space 是系统内部概念，不应直接暴露为普通用户心智模型。

当前命名规则：
- `{model}__{dimension}__card_v1`

例子：
- `text-embedding-v4__1024__card_v1`
- `text-embedding-v3__1024__card_v1`
- `text-embedding-v2__1536__card_v1`

## 7. 推荐运维动作

### 7.1 服务启动

API 服务：
- `./scripts/restart_service.sh`

MCP 服务：
- `python -m app.mcp_server`

HTTP MCP 服务示例：
- `MCP_TRANSPORT=streamable-http MCP_PORT=8001 python -m app.mcp_server`

### 7.2 健康检查

- API：`GET /health`
- UI 配置：`GET /v1/ui-config`
- MCP：通过客户端执行 `initialize` 与 `list_tools`

### 7.3 变更后验证

每次做以下变更后建议执行回归：
- 更换 embedding 模型
- 重建大批量经验向量
- 修改冲突处理逻辑
- 修改 draft 生命周期逻辑
- 修改用户点击编辑置信度 / 热度逻辑
- 修改项目加入 / 分享 / 删除恢复逻辑

## 8. 风险提示

- 生产环境不要依赖“未配置 key 时自动放行”的当前退化行为
- 不要把管理员 key 和用户 `session token` 混用
- 不要在没有 preview 的情况下做大批量强制重建
- 不要让普通用户直接操作 embedding space
- 删除项目和删除用户都是不可恢复动作，执行前应二次确认
- 即使相似经验允许继续新建，也不应绕过用户确认直接执行
