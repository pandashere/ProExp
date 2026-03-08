# Req5 测试报告

## 1. 测试目标

本轮测试围绕以下目标展开：

- 修复并验证 admin 管理界面“验证并进入”失效问题。
- 对核心接口进行更完整的功能测试与回归测试。
- 构造多用户、多项目范围、多分享关系，验证分享、共享、检索、书签、接受分享等场景。
- 进行小规模并发测试，重点识别竞态与重复写入风险，不做性能压测。
- 根据测试结果修复缺陷、完成两轮重构，并在每轮重构后重新回归。

## 2. 测试环境

- 项目路径：`/home/zhaochen/humanity`
- 服务框架：FastAPI
- 数据库：SQLite
- 测试执行方式：`pytest`
- 前端脚本校验：`node --check`
- 管理员认证：`X-Admin-Key`

## 3. 测试范围

### 3.1 API 覆盖范围

已覆盖以下接口或能力：

- `POST /v1/memory/draft`
- `POST /v1/memory/session/finalize`
- `POST /v1/memory/commit`
- `POST /v1/memory/retrieve`
- `POST /v1/memory/feedback`
- `POST /v1/group/create`
- `POST /v1/group/member/add`
- `POST /v1/group/list`
- `POST /v1/memory/share`
- `POST /v1/memory/share/accept`
- `POST /v1/memory/bookmark`
- `POST /v1/memory/share/list`
- `POST /v1/memory/user/delete`
- `POST /v1/memory/user/restore`
- `POST /v1/memory/list/user`
- `POST /v1/memory/insights`
- `POST /v1/user/bootstrap`
- `POST /v1/admin/bootstrap`
- `POST /v1/admin/stats`
- `POST /v1/admin/memory/list`
- `POST /v1/admin/memory/update`
- `POST /v1/admin/share/list`
- `GET /health`
- `GET /ui/user`
- `GET /ui/admin`
- MCP 包装层工具调用

### 3.2 前端覆盖范围

- `ui/admin.html` 脚本语法有效性
- Admin 入口页基础元素存在性
- 管理端脚本中的 API base 归一化逻辑
- 管理端验证动作的请求头拼装行为
- 管理端验证成功后的页面切换与状态更新行为

### 3.3 并发覆盖范围

- 同名项目范围并发创建
- 同一项目范围成员并发添加
- 同一只读分享并发接受

## 4. 测试方法

### 4.1 功能测试

通过 `pytest` + `fastapi.testclient.TestClient` 构造业务流程，验证：

- draft -> commit -> retrieve -> feedback 主流程
- 分享、接受分享、项目范围可见、书签、管理员管理流程
- 用户视角与管理员视角的数据一致性

### 4.2 矩阵测试

构造多用户、多分组、多分享场景，验证：

- 多 owner、多 member 的可见性
- 用户 bootstrap 返回的用户/项目/组上下文是否完整
- 检索结果是否包含项目范围记忆和分享记忆
- share list 与 memory list 过滤是否符合预期

### 4.3 并发测试

使用 `ThreadPoolExecutor` 做小规模并发，观察是否出现：

- 重复 group
- 重复 group member
- 同一 share 被克隆出多份私有 memory

### 4.4 回归测试

每轮修复和重构后重新执行全量测试，确保无行为回退。

## 5. 缺陷与分析

### 缺陷 1：admin 界面点击验证无效

现象：

- 页面点击“验证并进入”后无效果。

根因：

- `ui/admin.html` 中 `normalizeBase()` 使用了错误转义的正则字面量，导致整段脚本在浏览器中 parse 失败。
- 由于脚本未成功加载，`verifyAdmin()` 事件处理函数实际上不可执行。

修复：

- 更正正则字面量。
- 增加 Node 级脚本检查，防止未来再次提交不可解析的前端脚本。

### 缺陷 2：group/create 存在并发重复创建风险

复现结果：

- 同名项目范围并发创建时，曾复现一次请求簇写出 `8` 个不同 group。

根因：

- 先查后写，没有并发保护。

修复：

- 增加 keyed lock，在同一 tenant + group name 维度上串行化创建流程。

### 缺陷 3：group/member/add 存在并发重复成员风险

复现结果：

- 同一个 group/user 并发加成员时，曾复现写出 `2` 条成员记录。

根因：

- 先查后写，没有并发保护。

修复：

- 增加 keyed lock，在 tenant + group_id + user_id 维度上串行化成员 upsert。

### 缺陷 4：share accept 存在并发重复克隆风险

复现结果：

- 同一个 direct share 被并发接受时，曾复现生成 `6` 份 clone memory。

根因：

- share accept 流程在 clone memory 前后缺少并发互斥，多个请求都认为自己首次接受成功。

修复：

- 增加 keyed lock，在 tenant + share_id + user_id 维度上串行化接受流程。

### 缺陷 5：测试隔离不足

现象：

- 原测试默认复用 `memory.db`，新增大规模矩阵与并发测试后会降低结果可重复性。

修复：

- 为每个测试用例动态切换到独立 SQLite 文件。
- MCP 测试同步改为读取动态数据库会话工厂。

## 6. 重构记录

### 第一轮重构

目标：

- 让并发修复与测试隔离具备稳定基础设施。

措施：

- 新增 `app/locks.py`
- 重构 `app/db.py` 支持测试态动态切库
- 修正 `app/mcp_server.py` 的数据库会话获取方式
- 抽出测试 helper，减少测试样板代码

结果：

- 全量测试通过

### 第二轮重构

目标：

- 收敛 group / member 相关重复查询逻辑，降低后续维护成本。

措施：

- 抽取 `_find_active_group_by_name()`
- 抽取 `_upsert_group_member()`

结果：

- 全量测试通过

## 7. 测试结果

### 7.1 结果汇总

- 基线测试：`15 passed`
- 扩展后专项测试：`8 passed`
- 当前全量测试：`23 passed`

### 7.2 关键验证结果

- Admin 前端脚本可解析
- Admin 验证路径恢复正常
- Admin 前端验证行为已具备脚本级自动回归检查
- 大量用户/分组/分享/检索测试通过
- 小规模并发下未再复现重复 group / member / clone memory
- 两轮重构后无回归

## 8. 结论

当前版本在 req5 范围内已完成：

- 缺陷修复
- 接口扩展测试
- 多角色多场景业务验证
- 小规模并发竞态验证与修复
- 两轮重构与全量回归

当前代码状态可以继续进入下一阶段的增强工作。

## 9. 后续改进建议

建议继续推进以下改进：

- 已补充 admin 前端脚本行为测试，覆盖请求头拼装、base 归一化、验证入口状态切换。
- 若未来采用多 worker / 多实例部署，应继续引入数据库级唯一约束或分布式锁，补强跨进程并发安全。
- 在条件允许时引入浏览器级 E2E 测试，覆盖真实点击与页面状态切换。
