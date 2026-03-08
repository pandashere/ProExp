# Iteration 12 - req4 主动排障与语义统一

Date: 2026-03-06

## 主动排查结论

1. 分享页“无匹配分组”并非只由前端造成：
- 新用户在无历史分组/成员关系时，后端返回的 group 列表为空。
- 结果是前端搜索框再怎么输入也只能看到“无匹配”。

2. 管理端重复分组根因在数据层：
- 分组创建缺少幂等约束，重复创建同名分组会持续累积。
- 后台 `admin_bootstrap` 直接返回原始列表，重复被完整展示。

3. “分享转私有后仍显示分享经验”属于双层问题：
- 后端检索候选仍可包含当前用户已接受的 share。
- 分享列表接口默认不隐藏“已被当前用户消费”的 incoming 记录。

4. “项目/分组语义冲突”会引发体验错位：
- 用户操作上以 project 为主，但分组能力又要求单独 membership，造成可见范围不一致。

## 本次改动

### 1) 统一用户流 scope 语义（project 主导）

- 在用户侧检索候选中，`visibility=group` 经验改为按 `project_id` 作用域纳入（不再依赖 group membership）。
- share 可见性加入 `to_group_id == project_id` 规则，兼容“按项目范围分享”。
- 兼容保留：原有 group membership 判定仍保留在 legacy 分支逻辑中。

相关文件：
- `app/services/memory_service.py`:
  - `_candidate_memories`
  - `_share_visible_to_user`
  - `bookmark_memory`
  - `list_shares`

### 2) 修复分享转私有后残留

- 检索候选阶段忽略“当前用户已 accepted 的 share”。
- `share/list` 对当前用户 + 当前项目请求隐藏已消费 incoming 记录。
- UI 层再次保护：收到分享列表仅显示 incoming `active` 项。

### 3) 分组重复与空列表修复

- `create_group` 改为同名分组幂等（返回已有分组并补齐 owner membership）。
- `admin_bootstrap` 对分组按名称去重后返回，避免管理端重复条目。
- `list_user_groups` 加入 project 回退项（`project_id` -> pseudo group），新用户也可看到可选“项目范围”。
- `user_bootstrap` 进一步确保每个 project 都有对应范围项。

### 4) 标题重复覆盖 + 留档 + 恢复

- `commit_draft` 新增按标题优先匹配逻辑（同用户同项目同标题）：
  - 发现重复标题时直接覆盖已有经验（action=`overwritten_title`）。
- update/overwrite/delete/restore 事件中写入 `before_snapshot` / `after_snapshot`，形成可恢复留档。
- 新增用户管理接口：
  - `POST /v1/memory/user/delete`（软删除）
  - `POST /v1/memory/user/restore`（从最近留档恢复）

### 5) User UI 调整（按 req4）

- 侧边栏改为：
  - `新增经验`
  - `我的经验`（包含检索）
  - `分享与项目`
- 将检索区域从“新增页”迁移到“我的经验”页。
- 我的经验支持：
  - 语义检索
  - 最近更新/最近使用筛选
  - 删除与恢复上一版
  - 外部经验“转私有 / 加入只读”
- 分享页：
  - 文案统一为“项目”语义
  - 项目经验列表增加搜索输入
- 图表首屏加载：
  - canvas 在布局未完成时自动延迟重绘，避免首次空白需手动刷新。

## 测试

- 全量：`14 passed`
- 新增覆盖：
  - `tests/test_api.py`
    - duplicate-title overwrite + user delete/restore
  - `tests/test_group_share_stats.py`
    - share accepted 后用户分享列表自动清理

