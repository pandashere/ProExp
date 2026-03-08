# Iteration 13 - req4 主动排障补充（项目分享多用户接收）

Date: 2026-03-06

## 背景

在 req4 基线完成后，补做了一轮“未覆盖路径”核查，发现项目范围分享存在一个高风险一致性问题：

1. A 用户把项目分享转私有后，B 用户在 UI 可能看不到该分享（状态是 `accepted` 被过滤）。
2. 但 B 仍可通过接口继续 `accept`（如果知道 `share_id`），导致 UI 和后端语义不一致。
3. 原实现只有 `accepted_by_user_id` 单值字段，会被后续接收者覆盖，造成“已消费用户”判定不稳定。

## 修复策略

不引入新表，在现有 `memory_share` 上做兼容：

1. 对 `to_group_id`（项目范围）分享：
   - 原始 share 保持 `active`，不再在第一次接收时改成全局 `accepted`。
   - 每个接收用户生成一条“用户接收记录”（`to_user_id=<user>`、`status=accepted`、`accepted_memory_id=<cloned>`）。
2. 检索候选与分享列表：
   - 根据“用户接收记录”隐藏当前用户已消费的项目分享。
   - 其他用户仍可看到并接收同一条项目分享。
3. 前端分享表：
   - 只隐藏“当前用户自己已消费”的记录。
   - 对“他人接收导致的 accepted 状态”仍可继续执行“转为私有”。

## 代码变更

- `app/services/memory_service.py`
  - `accept_share`
  - `list_shares`
  - `_candidate_memories`
  - 新增辅助方法：
    - `_accepted_source_keys_for_user`
    - `_find_user_accept_marker`
  - `user_bootstrap` 的 `incoming_share_count` 改为仅统计 `active`。

- `ui/user.html`
  - `loadShares` 中的 incoming 过滤逻辑调整为“仅隐藏当前用户已消费项”。

- `tests/test_group_share_stats.py`
  - 新增 `test_project_share_accept_keeps_visibility_for_other_users`。

## 验证

- 全量测试：`15 passed`。
- 手工回归：
  - 同一项目分享，用户 A 接收后自己列表消失；
  - 用户 B 仍可看到并接收；
  - A/B 最终各自拥有独立私有副本，且列表一致。

