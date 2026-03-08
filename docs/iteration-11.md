# Iteration 11 - req3 主动排障与交互重构

Date: 2026-03-06

## 主动发现的问题（实现层 + 逻辑层）

1. 用户页“验证页和主页面同时出现”的根因不是接口，而是 CSS：
- `appView` 使用了 `hidden` class，但页面没有全局 `.hidden` 样式（只有 `.tab-panel.hidden`）。
- 结果是验证区和主界面同时渲染，页面变成长滚动。

2. 深色模式圆环图中心字体看不清的根因：
- 切换主题后仅修改 CSS 变量，没有重绘 canvas，图仍保留切换前颜色。

3. 管理端“Failed to fetch”缺少可用反馈：
- 输入地址不规范时（协议缺失、路径格式不一致）无法自动纠正；
- 网络层异常没有转成可理解提示，只显示通用失败。

4. 用户流程与需求不一致：
- 新增与检索分散在两个页面，不利于串联操作。
- “同组经验加入我的经验列表（只读）”缺少后端能力支撑。
- “我的经验”无法明确区分自己经验 vs 外部经验（同组/分享）。
- 分享目标只能单选用户或分组，且用户目标仍偏手工输入。

## 本次实现

### 1) 后端新增只读加入能力（bookmark）

- 新增 `POST /v1/memory/bookmark`
  - 将当前用户可见的外部经验加入自己的只读列表（通过 share 记录落地）
  - 支持幂等返回（已加入时返回 `already_bookmarked`）
- 相关文件：
  - `app/schemas.py`：`BookmarkMemoryRequest/Response`
  - `app/services/memory_service.py`：`bookmark_memory`
  - `app/main.py`：路由 `POST /v1/memory/bookmark`

### 2) 用户列表指标增强，支持前端分栏和转化动作

- `MemoryMetricItem` 增加：
  - `source_kind` (`own/group/shared`)
  - `read_only`
  - `from_share_id`
- `list_user_memories` 改为按 memory 去重并保留候选来源优先级：
  - 自有可写 > 显式分享 > 同组只读
- `user_bootstrap` 返回 `user_options`，用于分享用户点选列表。

### 3) User UI 重构（`ui/user.html`）

- 修复显示问题：
  - 增加全局 `.hidden { display: none !important; }`
- 顶部改为窄条吸附信息栏：
  - 展示用户、项目、分组数、收到分享数
- 新增与检索合并：
  - 左侧“新增经验”，右侧“检索经验”
  - 检索支持“按钮式启用同组检索”
  - 对同组结果支持“加入只读列表”
- 我的经验重构：
  - 按“我的经验 / 外部经验”分开
  - 外部经验支持“转为私有”或“加入只读列表”
  - 新增筛选：最近更新（7/30/90天）、最近使用（7/30/90天、30天未使用）
- 分享与分组重构：
  - 分享记录、分组列表、分组经验列表分开
  - 分享目标支持用户+分组同时选择
  - 用户/分组目标使用“搜索 + 滚动点选”面板
- 深色模式图表修复：
  - 切换主题后自动重绘图表
  - 圆环中心文字读取当前主题变量颜色

### 4) Admin UI 稳定性与视觉补强（`ui/admin.html`）

- 增加背景渐变层，降低单调感。
- 增加 `normalizeBase`，标准化 API 地址输入。
- 网络异常转为清晰提示（包含当前 API 地址）。
- 入口默认填充 `window.location.origin`。

## 测试与验证

- 自动化测试：`13 passed`
- 新增/更新覆盖：
  - `tests/test_group_share_stats.py`
    - 新增 bookmark 流程断言
    - 校验 `list/user` 返回 `read_only/source_kind`
  - `tests/test_api.py`
    - `user/bootstrap` 增加 `user_options` 断言

