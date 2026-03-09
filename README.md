# ProExp

ProExp is a lightweight engineering experience orchestration service for capturing, retrieving, and sharing practical troubleshooting knowledge from coding conversations.

## Positioning

ProExp is currently designed for small internal teams, especially intranet or trusted engineering environments where fast setup matters more than heavy platform engineering.

For current limitations, see `docs/limitations.md`.

## What the repository includes

- FastAPI backend for memory draft / commit / retrieve / feedback flows.
- MCP server for agent-side zero-code integration.
- Lightweight user/admin UI pages.
- Share, project, and user session flows.
- User draft mailbox support for viewing and deleting drafts.
- Inline confidence / heat editing in the user and admin memory lists.
- A pluggable retrieval pipeline with middleware support.

## Repository layout

- `app/`: backend application code.
- `app/retrieval/`: replaceable retrieval repository, middleware, scorer, and service.
- `ui/`: static UI pages.
- `scripts/`: local utility scripts.
- `tests/`: regression and API coverage.
- `docs/`: integration, architecture, limitations, and refactor planning docs.

## Documentation

- Index: `docs/index.md`

Chinese:
- User guide: `docs/user-guide.md`
- Admin guide: `docs/admin-guide.md`
- Technical report: `docs/technical-report.md`
- Release notes: `docs/releases/v0.5.0.md`

English:
- User guide: `docs/en/user-guide.md`
- Admin guide: `docs/en/admin-guide.md`
- Technical report: `docs/en/technical-report.md`
- Release notes: `docs/en/releases/v0.5.0.md`

Shared:
- Changelog: `CHANGELOG.md`

Current documented release: `v0.5.0`.

## Quick start

```bash
python -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
cp .env.example .env
uvicorn app.main:app --reload --port 8080
```

Or use:

```bash
./scripts/restart_service.sh
```

## Core APIs

- `POST /v1/memory/draft`
- `POST /v1/memory/draft/list`
- `POST /v1/memory/draft/delete`
- `POST /v1/memory/commit`
- `POST /v1/memory/retrieve`
- `POST /v1/memory/feedback`
- `POST /v1/memory/session/finalize`
- `POST /v1/memory/user/create`
- `POST /v1/memory/user/update`
- `POST /v1/memory/share`
- `POST /v1/memory/share/accept`

## Recent workflow updates

- Direct upload no longer requires an explicit 1–5 star rating; the service now defaults to internal rating `4` when no rating is supplied.
- The default confidence for newly created memories and drafts is now `60%`.
- User and admin memory lists now show color-coded confidence and allow click-to-edit updates for both confidence and heat.
- Title conflicts no longer overwrite silently; the system now returns a confirmation flow.
- Similar-memory conflicts now return explicit titles and memory IDs and strongly recommend reading the existing memory before deciding.
- Drafts now have a lightweight mailbox page in the user UI so users can inspect and delete them.

## MCP

Run the MCP server with:

```bash
python -m app.mcp_server
```

See `docs/mcp-integration.md` and `docs/code-agent-integration.md`.

## Retrieval refactor

The retrieval layer is no longer hardwired directly inside `MemoryService`.

It now uses:
- candidate repository
- middleware chain
- scorer
- retrieval service

This keeps the default behavior intact while creating a clean seam for FAISS or other ANN accelerators.

See `docs/architecture.md` and `docs/refactor-plan.md`.

## Validation

```bash
pytest -q
```
