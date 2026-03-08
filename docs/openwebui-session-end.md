# Open WebUI 会话结束触发对接（具体方案）

## 目标

在不重构现有前端的前提下，让会话结束时自动进入“经验沉淀”流程，并保留用户确认环节。

## 推荐触发策略（MVP）

优先采用“显式触发 + 兜底自动触发”双通道：

1. 显式触发
- 在会话 UI 增加一个按钮：`结束并沉淀经验`
- 点击后调用 `POST /v1/memory/session/finalize`

2. 兜底自动触发
- 会话超过闲置阈值（例如 10 分钟）时，前端后台自动触发同一接口
- 如果用户重新发言，保留最新一次草稿并允许覆盖

这样可以避免纯自动触发导致的误沉淀，同时确保用户忘记点击时也不丢经验。

## 对接时序

1. 用户点击“结束并沉淀经验”
2. Open WebUI 组装结构化上下文包：
- `conversation_window`：最近 12~20 轮
- `tool_trace`：命令、错误、退出码、改动文件
- `artifact_diff`：本会话关键文件变更摘要
- `user_feedback`：是否解决（可选）
3. 调用 `/v1/memory/session/finalize`
- 参数建议：`auto_commit=false`（先生成草稿）
4. 前端弹出草稿确认框（可编辑）+ 评分（1~5）
5. 用户确认后调用 `/v1/memory/commit`
- 可附带 `visibility`
- 若要提交为项目经验，设置 `visibility="group"`，并保持当前 `project_id` 为目标项目
6. 下一次同项目会话开始时调用 `/v1/memory/retrieve` 回注 TopK 经验

## 为什么不建议 session-end 直接 auto commit

1. 30B 模型在复杂长会话上可能提炼偏差。
2. 无确认直接入库会污染长期记忆。
3. 用户评分是当前质量控制的关键门控（<=2 默认不入库）。

如果必须全自动，可用：
- `/v1/memory/session/finalize` + `auto_commit=true`
- 同时要求 `user_rating` 由前端默认策略给出（例如 3）

## Open WebUI 请求字段映射建议

1. `tenant_id`
- 单租户先固定 `default`

2. `user_id`
- 使用 Open WebUI 当前登录用户 ID

3. `project_id`
- 建议来源优先级：
  1) 当前工作区/项目标识
  2) 对话标签中的 project tag
  3) 回退到 chat_id

4. `session_id`
- 直接使用 chat_id 或对话 UUID

5. `tool_trace`
- 若当前对话可取到工具调用记录，按时间序拼接
- 若取不到完整 trace，至少传失败命令与错误摘要

## 最小前端改造点

1. 新增一个会话结束动作按钮
2. 新增一个“经验草稿确认弹窗”
- 可编辑字段：title / problem / root_cause / steps / verification
- 必填：评分（1~5）
- 可选：可见范围（`private` / `group`）
3. 会话启动时增加一次 `/retrieve` 调用，并把结果以 system/tool context 注入 agent

## 接口调用示例

### A. 会话结束先出草稿

```bash
curl -X POST http://127.0.0.1:8080/v1/memory/session/finalize \
  -H 'Content-Type: application/json' \
  -d '{
    "session_context": {
      "tenant_id": "default",
      "user_id": "u1",
      "project_id": "proj-a",
      "session_id": "chat-123",
      "conversation_window": [{"role": "user", "content": "pnpm install EACCES"}],
      "tool_trace": [{"command": "pnpm install", "error": "EACCES", "exit_code": 1}]
    },
    "auto_commit": false
  }'
```

### B. 用户确认后提交

```bash
curl -X POST http://127.0.0.1:8080/v1/memory/commit \
  -H 'Content-Type: application/json' \
  -d '{
    "tenant_id": "default",
    "user_id": "u1",
    "project_id": "proj-a",
    "draft_id": "<draft_id>",
    "user_rating": 4,
    "visibility": "private"
  }'
```

## 回滚策略

1. 任一阶段失败都不阻断聊天主流程
2. `/finalize` 失败时前端仅提示“草稿生成失败，可稍后重试”
3. `/commit` 失败时保留草稿并支持再次提交
