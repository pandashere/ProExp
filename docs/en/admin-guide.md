# ProExp Admin Guide

Version: `v0.5.0`

## 1. Admin entry

Default admin entry:
- `http://127.0.0.1:8080/ui/admin`

Current admin capabilities:
- inspect overall statistics
- inspect user, project, share, and memory overviews
- delete users, reset user passwords, and delete projects
- manage shares
- manage memory content, status, visibility, confidence, and heat-related fields
- inspect embedding spaces and embedding status
- preview and execute embedding rebuilds

## 2. Admin auth and configuration

The current code handles admin auth like this:
- when `ADMIN_AUTH_ENABLED=true`, admin auth is attempted
- if `ADMIN_API_KEYS` is configured, admin routes require a valid `X-Admin-Key`
- if `ADMIN_API_KEYS` is missing but `AUTH_API_KEYS` exists, admin auth falls back to the user API key set
- if neither is configured, the current implementation logs a warning and allows admin requests

This means:
- there is no built-in runtime default `admin-change-me` key in the actual code path
- `admin-change-me` appears in tests and example scenarios, not as a guaranteed deployment default
- real deployments should always configure `ADMIN_API_KEYS`

Recommended environment variables:
- `ADMIN_AUTH_ENABLED=true`
- `ADMIN_API_KEYS=<strong-random-key>[,<another-key>]`

If you also want regular API key auth for user-facing HTTP routes, add:
- `AUTH_ENABLED=true`
- `AUTH_API_KEYS=<user-api-key>[,<another-key>]`

## 3. What the admin UI supports

### 3.1 Overview

The overview page exposes:
- total / active / deprecated memory counts
- private / project / shared memory distribution
- draft count, project count, member count, share count, accepted share count
- average rating and average confidence

### 3.2 User management

The user management page supports:
- inspecting memory counts, share in/out counts, and recent activity
- viewing one user's memories
- deleting a user account and its login sessions
- resetting a user's password

Related routes:
- `/v1/admin/user/delete`
- `/v1/admin/user/change-password`

### 3.3 Project overview

The project overview page supports:
- listing current project IDs
- deleting project configuration and memberships

Current delete behavior:
- project configuration and memberships are removed
- memories that used `group` visibility in that project fall back to `private`

Related routes:
- `/v1/admin/project/delete`

### 3.4 Share management

The share management page supports:
- listing share records
- filtering by share status
- creating readonly shares
- revoking shares

Supported targets:
- `to_user_id`
- `to_project_id`

Related routes:
- `/v1/admin/share/list`
- `/v1/admin/share/revoke`
- `/v1/memory/share`

### 3.5 Memory management

The memory management page supports:
- filtering by user, project, status, and visibility
- editing title, solutions, and troubleshooting fields
- changing `status` and `visibility`
- deprecating and restoring memories
- inspecting embedding state, version, heat, and update frequency
- clicking confidence and heat values directly to edit them

Starting with `v0.5.0`:
- confidence is color-coded in memory lists
- heat can be manually overridden directly from the list
- both changes are persisted through `/v1/admin/memory/update`

Related routes:
- `/v1/admin/memory/list`
- `/v1/admin/memory/update`
- `/v1/admin/embedding/spaces/list`
- `/v1/admin/embedding/rebuild/preview`
- `/v1/admin/embedding/rebuild`

## 4. Drafts and conflict flows from the admin perspective

### 4.1 Draft flow

The draft flow remains in place:
- `/v1/memory/draft` creates drafts
- `/v1/memory/commit` commits drafts

The current product choice is:
- end users manage their own drafts from the user-side draft mailbox
- admins mainly observe draft volume through the overview page instead of a heavy draft management console

### 4.2 Exact-title and similar-memory conflicts

Starting with `v0.5.0`, the backend conflict policy is:
- exact-title conflicts no longer overwrite silently
- similar-memory conflicts must return existing titles and `memory_id`s explicitly
- the system strongly recommends retrieving and reading the existing memory before deciding whether to update it or still create a new one

When troubleshooting user reports, admins should verify:
- whether the user saw the confirmation guidance
- whether the existing memory was inspected first
- whether any agent attempted to overwrite or force-create without explicit user confirmation

## 5. Embedding status and rebuild

### 5.1 Why admins should care

Embeddings are mostly invisible to end users, but admins need them for:
- switching embedding models
- migrating to a new embedding space
- detecting memories missing vectors in the active space
- detecting content changes that invalidate current embeddings

### 5.2 Current admin UI support

The memory management page shows:
- the current embedding status
- whether the target space already has an active embedding
- whether the stored content hash still matches the current memory
- whether the memory still relies only on the legacy embedding field

The bulk toolbar supports:
- selecting the target embedding space
- enabling force rebuild
- previewing rebuilds first
- executing rebuilds afterwards

The single-memory editor supports:
- seeing the current embedding status
- rebuilding the selected memory immediately

### 5.3 Why preview matters

`preview` tells the admin:
- which memories will be rebuilt
- which memories will be skipped
- why they are skipped

Common skip reason:
- `same_hash_active_exists`

Common rebuild reasons:
- `embedding_missing_for_space`
- `content_changed_since_last_embedding`

### 5.4 Force rebuild

If `force=true` is enabled:
- existing active embeddings in the target space are rebuilt anyway

Use force only when needed for:
- model refreshes
- space-wide regeneration
- explicit full rebuild operations

## 6. Embedding space management principles

Embedding space is an internal system concern, not a user-facing concept.

Current naming rule:
- `{model}__{dimension}__card_v1`

Examples:
- `text-embedding-v4__1024__card_v1`
- `text-embedding-v3__1024__card_v1`
- `text-embedding-v2__1536__card_v1`

## 7. Recommended operational actions

### 7.1 Starting services

API service:
- `./scripts/restart_service.sh`

MCP service:
- `python -m app.mcp_server`

HTTP MCP example:
- `MCP_TRANSPORT=streamable-http MCP_PORT=8001 python -m app.mcp_server`

### 7.2 Health checks

- API: `GET /health`
- UI config: `GET /v1/ui-config`
- MCP: verify via client `initialize` and `list_tools`

### 7.3 Post-change validation

Run regression checks after changing:
- embedding models
- large embedding rebuild batches
- conflict handling logic
- draft lifecycle logic
- click-to-edit confidence / heat logic
- project join / share / delete-restore flows

## 8. Risk notes

- Do not rely on the current “allow if no admin keys are configured” fallback in production
- Do not mix admin keys with user `session token`s
- Do not run large force rebuilds without previewing first
- Do not expose embedding-space operations to normal users
- User and project deletion are destructive operations and should be double-confirmed
- Even when similar-memory conflicts allow continuing with a new create, do not bypass user confirmation
