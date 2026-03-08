# ProExp Technical Report

Version: `v0.4.0`

## 1. Overview

ProExp is a lightweight engineering-memory platform that supports:
- HTTP APIs
- user and admin web interfaces
- MCP integration
- memory upload, retrieval, update, and sharing
- embedding-based retrieval with multi-space management

## 2. Runtime surfaces

### 2.1 Entry points
- `app/main.py`: FastAPI HTTP service
- `app/mcp_server.py`: MCP service
- `ui/user.html`: user UI
- `ui/admin.html`: admin UI

### 2.2 Core services
- `app/services/memory_service.py`: main memory lifecycle orchestration
- `app/retrieval/`: candidate loading, middleware, scorer, and retrieval coordination
- `app/services/embedding_client.py`: embedding generation
- `app/services/llm_client.py`: draft extraction

## 3. MCP facade design

The current MCP surface exposes only:
- `help`
- `call`

Goals:
- reduce public surface area
- use progressive disclosure to lower discovery cost for agents
- keep external agents away from a large flat toolset

### 3.1 Progressive disclosure

- `help(topic="overview")`: short catalog only
- `help(action="...")`: expand one action only
- `call(action="...", arguments={...})`: execute the action

## 4. Retrieval and embedding design

### 4.1 Retrieval flow

Current retrieval flow:
1. load visible candidates
2. generate query embedding
3. prefer `memory_embedding` in the active embedding space
4. fallback to legacy `memory_item.embedding` when needed
5. rank by similarity, confidence, and recency

### 4.2 Embedding space

Space ID rule:
- `{normalized_model}__{embedding_dimension}__card_v1`

### 4.3 Default embedding configuration

Default values:
- `EMBEDDING_MODEL=text-embedding-v4`
- `EMBEDDING_DIMENSION=1024`

Validated model alternatives:
- `text-embedding-v3`
- `text-embedding-v2`

### 4.4 Rebuild strategy

The system supports:
- preview
- rebuild
- force rebuild
- skipping `same_hash_active_exists`
- mixed sets where existing embeddings are skipped and missing embeddings are created

## 5. Conflict handling

### 5.1 User-side principle

Conflicts are not treated as silent overwrite opportunities.

### 5.2 MCP behavior

- title conflict:
  - only abandon or update are allowed
- high similarity conflict:
  - abandon, update, or force create are allowed

### 5.3 Safe update flow

Recommended sequence:
1. `get`
2. read the current memory
3. reorganize into a final version
4. `update`

## 6. User token model

### 6.1 Web UI

- successful login stores the current session token locally
- the UI displays a shortened token in the top bar and sidebar
- users can copy the token directly from the interface

### 6.2 MCP

User-side actions support:
- explicit `session_token`
- environment-based fallback:
  - `PROEXP_MCP_SESSION_TOKEN`
  - `MCP_SESSION_TOKEN`

## 7. Test coverage summary

Current validation includes:
- API mainline flows
- MCP facade and progressive disclosure
- conflict confirmation and update flows
- embedding space switch / rebuild / fallback
- user/admin UI route availability
- real DashScope embedding compatibility checks
- real Codex-agent behavior using `help/call`

## 8. Current limitations

- best suited for intranet, small-team, single-node deployments
- embedding space management is still an admin/internal concern
- users should not be expected to understand embedding internals
- there is no full asynchronous job system for very large rebuild batches yet
