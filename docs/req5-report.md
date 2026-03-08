# Req5 Work Log

## Scope

- Fix the admin UI validation path that was reported as non-functional.
- Expand automated coverage across user/admin/group/share/retrieve flows.
- Run small-scale concurrency checks focused on data races instead of throughput.
- Review the code, refactor twice, and rerun the test suite after each meaningful change.

## Decision Log

1. Investigated the admin UI before touching backend code.
   - Reason: the symptom was “click verify does nothing”, which usually means frontend script failure or request dispatch never happens.
2. Parsed `ui/admin.html` script with `node --check`.
   - Reason: this catches silent browser-side syntax failures directly.
3. Kept concurrency mitigation in-process with keyed locks instead of introducing migrations or database-specific locking.
   - Reason: the service is expected to run at low concurrency, and the observed risks were duplicate writes inside the same process.
4. Added isolated SQLite test databases per test.
   - Reason: the original suite reused `memory.db`, which makes race tests and large matrix tests non-deterministic.
5. Refactored MCP database access to use the live session factory from `app.db`.
   - Reason: otherwise MCP tests would bypass the isolated test database and keep writing into the shared default DB.
6. Added a second refactor pass after tests were green.
   - Reason: concurrency fixes had introduced repeated group/member query logic that was worth consolidating.

## Admin UI Bug

### Root Cause

`ui/admin.html` contained incorrectly escaped regular-expression literals in `normalizeBase()`:

- `(/^https?:\\/\\//i)` style escaping made the browser treat the script as invalid JavaScript.
- Because the script failed during parse, `verifyAdmin()` never became executable, so the button click appeared to do nothing.

### Fix

- Replaced the broken literals with valid browser-side regex literals:
  - `/^https?:\/\//i`
  - `/\/+$/`
- Added an automated UI script syntax check in the test suite using `node --check`.

## Test Expansion

### Existing Baseline

- Initial repository baseline: `15 passed`.

### Added Coverage

New automated checks now cover:

- Admin UI script syntax validity.
- Admin UI behavior-level checks for API base normalization, admin header wiring, and verify flow state transition.
- Admin bootstrap, stats, memory list, memory update, and share list flows.
- Bookmark flow for visible group/shared memory.
- User memory list and insights after share accept and bookmark actions.
- Larger multi-user/multi-group/share retrieval matrix.
- Concurrency on group creation.
- Concurrency on group member addition.
- Concurrency on direct share acceptance.

### Small-Scale Concurrency Findings Before Fix

These were reproduced with temporary scripts before the locking change:

- Concurrent `group/create` with the same name created `8` distinct groups.
- Concurrent `group/member/add` for the same user/group created `2` member rows.
- Concurrent `memory/share/accept` on one direct share created `6` cloned private memories.

These are correctness issues rather than performance issues.

## Code Review Findings

1. `ui/admin.html`
   - Severity: high
   - Finding: malformed regex literals caused the whole admin script to fail parse-time, making the verify action inert.
2. `app/services/memory_service.py`
   - Severity: high
   - Finding: `create_group`, `add_group_member`, and direct-share `accept_share` were vulnerable to duplicate writes under concurrent requests.
3. Test infrastructure
   - Severity: medium
   - Finding: tests shared the default SQLite database, which hid isolation issues and made race-oriented verification weaker than intended.
4. `app/mcp_server.py`
   - Severity: medium
   - Finding: importing `SessionLocal` by value prevented test-time database reconfiguration from affecting MCP tool tests.

## Refactor Round 1

### Changes

- Added `app/locks.py` with keyed in-process locking.
- Added database reconfiguration support in `app/db.py`.
- Switched `app/mcp_server.py` to resolve `SessionLocal` from `app.db` dynamically.
- Added per-test isolated SQLite setup in `tests/conftest.py`.
- Added shared test helpers in `tests/helpers.py`.

### Result

- Full test suite after round 1: `21 passed`.

## Refactor Round 2

### Changes

- Extracted `_find_active_group_by_name()` and `_upsert_group_member()` in `MemoryService`.
- Simplified the locked paths in `create_group()` and `add_group_member()` to reduce duplication and make the concurrency fix easier to maintain.

### Result

- Full test suite after round 2: `21 passed`.

## Final Verification

Commands executed during verification:

- `node --check` against the extracted admin UI script.
- `pytest -q tests/test_req5_extended.py`
- `pytest -q`

Final state:

- Full suite status: `23 passed in ~9s`.
- Admin UI script parses successfully.
- Reproduced race conditions are covered by tests and no longer reproduce in the current process model.

## Residual Risk

- The concurrency mitigation is process-local. If the service is later deployed with multiple worker processes, database-level uniqueness or distributed locking would be the next step.
- The test suite currently validates browser-script syntax, not full browser rendering or click automation.
