# Iteration 04 - Grouping, Visibility Policy, Readonly Share, and Stats

Date: 2026-03-05

## Scope

1. Add user grouping and group-based retrieval filtering.
2. Add service-side visibility policy config.
3. Add readonly share with accept-to-private flow.
4. Add basic backend statistics API.

## Delivered

1. Data model extensions
- `memory_item`: `visibility`, `group_id`, `source_memory_id`
- `memory_group`
- `group_member`
- `memory_share`

2. Service-side visibility policy
- Config: `VISIBILITY_SCOPE_MODE`
- Values:
  - `private`
  - `private+group`
  - `private+group+shared`

3. New HTTP APIs
- `POST /v1/group/create`
- `POST /v1/group/member/add`
- `POST /v1/group/list`
- `POST /v1/memory/share`
- `POST /v1/memory/share/accept`
- `POST /v1/admin/stats`

4. Retrieval upgrades
- Supports `group_ids` filter in `POST /v1/memory/retrieve`
- Honors service visibility policy for private/group/shared scopes

5. Share flow
- Share mode currently `readonly`
- Receiver accept action clones source memory into receiver's private memory

6. MCP upgrades
- Added group/share/stats tools to MCP server

## Tests

- Added `tests/test_group_share_stats.py`
- Extended `tests/test_mcp_server.py` for new MCP tools

## Known constraints

1. Group membership permissions are minimal in this iteration (no admin ACL matrix).
2. Share revocation workflow is not included yet.
3. Stats are basic aggregate counts (no time-series trend).
