# Iteration 05 - User/Admin UI and Full UI-Operable Backend Actions

Date: 2026-03-05

## Scope

1. Provide user-side UI for memory operations and insights.
2. Provide admin-side UI for management operations.
3. Ensure backend management operations are available via UI.
4. Add user-facing heat and update-frequency views.

## Delivered

1. New UI pages
- `GET /ui/user`
- `GET /ui/admin`
- Files:
  - `ui/user.html`
  - `ui/admin.html`

2. New API endpoints for UI
- `POST /v1/memory/list/user`
- `POST /v1/memory/insights`
- `POST /v1/admin/memory/list`
- `POST /v1/admin/memory/update`
- `POST /v1/admin/share/list`

3. Metrics logic
- Added derived metrics per memory:
  - `heat_score`
  - `update_frequency_per_30d`
  - `retrieve_hits`
  - `feedback_count`
  - `useful_feedback_count`
- Retrieval now records `retrieve_hit` events for heat computation.

4. UI capabilities
- User UI:
  - session finalize/commit
  - retrieve + feedback
  - list visible memories with heat/update metrics
  - list groups
  - list shares and accept share to private clone
- Admin UI:
  - stats dashboard
  - group creation/member management
  - share creation/listing
  - memory list and manual update/deprecate/visibility switch

## Tests

- Added `tests/test_ui_routes.py`
- Existing API/MCP tests all pass

## Known constraints

1. UI currently uses server API directly, no separate auth session layer.
2. Memory edit form supports core fields but not all advanced metadata in one click.
3. Heat formula is heuristic and can be tuned in future iterations.
