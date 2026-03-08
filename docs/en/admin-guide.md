# ProExp Admin Guide

Version: `v0.4.0`

## 1. Admin entry

Default admin entry:
- `http://127.0.0.1:8080/ui/admin`

Admin capabilities:
- inspect statistics
- inspect project and user overviews
- manage shares
- manage memory content and status
- inspect embedding status
- preview and execute embedding rebuilds

## 2. Admin configuration

Admin endpoints require a configured admin key by default.

Important environment variables:
- `ADMIN_AUTH_ENABLED=true`
- `ADMIN_API_KEYS=admin-change-me`

Replace the default key in any real deployment.

## 3. Memory management

Inside the admin memory view, admins can:
- filter by user, project, status, and visibility
- edit title, solutions, and troubleshooting notes
- change status and visibility
- deprecate or restore memories

## 4. Embedding status and rebuild

### 4.1 Why admins should care

Embeddings are not a normal user concern, but admins need them for:
- switching default embedding models
- migrating into a new embedding space
- detecting missing vectors for the active space
- detecting content changes that invalidate current embeddings

### 4.2 Current admin UI support

The memory management page shows:
- embedding status
- whether the current target space already has an active embedding
- whether the current content hash still matches the stored embedding

The bulk bar supports:
- selecting the target embedding space
- enabling force rebuild
- previewing rebuilds first
- executing rebuilds afterwards

The single-memory editor supports:
- seeing the current embedding status
- rebuilding the selected memory immediately

### 4.3 Why preview matters

`preview` tells the admin:
- which memories will be rebuilt
- which memories will be skipped
- why they are skipped

Common skip reason:
- `same_hash_active_exists`

Common rebuild reasons:
- `embedding_missing_for_space`
- `content_changed_since_last_embedding`

### 4.4 Force rebuild

If `force=true` is enabled:
- existing active embeddings in the target space are rebuilt anyway

Use force only when you really need:
- a model refresh
- a space-wide regeneration
- an explicit full rebuild operation

## 5. Embedding space management principles

Embedding space is an internal system concern, not a user concept.

Current naming rule:
- `{model}__{dimension}__card_v1`

Examples:
- `text-embedding-v4__1024__card_v1`
- `text-embedding-v3__1024__card_v1`
- `text-embedding-v2__1536__card_v1`

## 6. Model switching recommendations

When switching embedding models:
1. create or activate the new target space
2. run preview first
3. rebuild in batches
4. validate retrieval quality
5. switch the default query space only after validation

## 7. Recommended operational actions

### 7.1 Starting services

API service:
- `./scripts/restart_service.sh`

HTTP MCP service:
- `MCP_TRANSPORT=streamable-http MCP_PORT=8001 python -m app.mcp_server`

### 7.2 Health checks

- API: `GET /health`
- MCP: verify through a client `initialize` and `list_tools`

### 7.3 Post-change validation

Run regression checks after changing:
- embedding model
- large embedding rebuild batches
- conflict handling logic
- MCP facade behavior

## 8. Risk notes

- Do not let normal users operate embedding space concepts directly
- Do not perform large force rebuilds without a preview step
- Do not mix admin keys with user tokens
- Do not keep the default `admin-change-me` key in production
