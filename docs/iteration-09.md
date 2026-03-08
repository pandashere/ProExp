# Iteration 09 - req2 UX and Memory Merge Fix

Date: 2026-03-06

## Goals

1. Upgrade user UI style and reduce manual API-parameter feel.
2. Add practical filtering controls:
- include group memories via checkbox
- stale memories not used for 30 days
3. Fix repeated merge issue where new memories kept accumulating into one generic memory.
4. Clarify admin key creation/default test key.

## Delivered

### 1) User UI redesign (`ui/user.html`)

- Added glassmorphism card style with blur and translucent layers.
- Added light/dark theme switch (dark palette aligned with One Dark style direction).
- Kept entry verification flow first, then module-based main page.
- Added dashboard visualizations:
  - donut chart (visibility distribution)
  - bar chart (top heat memories)
- Reduced jargon and simplified operation copy.

### 2) User filters and scope controls

- Search page now supports:
  - `include_group_memories` checkbox (default off)
  - `include_shared_memories` checkbox
- My-memories page now supports:
  - group scope checkbox
  - stale filter checkbox: only show memories unused for >= 30 days

### 3) Backend scope parameters

Updated schemas with new optional flags:
- `RetrieveMemoryRequest`
- `UserMemoryListRequest`
- `UserInsightsRequest`

Added fields:
- `include_group_memories: bool = True`
- `include_shared_memories: bool = True`

Service now respects these flags in candidate selection.

### 4) Merge/title quality fix

In preprocessor fallback path:
- `scenario_key` now includes more fingerprints (question/command/error), reducing over-merge.
- Heuristic title now derives from user question content instead of always generic `Unknown issue troubleshooting`.

### 5) Metrics extension

- Added `last_retrieve_at` to `MemoryMetricItem`.
- Derived from `retrieve_hit` events to support stale-memory filtering.

### 6) Admin key clarity

- Added explicit local `.env` admin settings:
  - `ADMIN_AUTH_ENABLED=true`
  - `ADMIN_API_KEYS=admin-change-me`
- README now includes key creation method and default local test key.

## Tests

- Added preprocessor tests (`tests/test_preprocessor.py`) for:
  - scenario_key separation
  - heuristic title quality
- Added group-scope toggle regression in `tests/test_group_share_stats.py`.
- Full suite result: `13 passed`.
