# Iteration 01 - MVP Build Log

Date: 2026-03-05

## Goal

Deliver minimum usable backend loop for:
- draft extraction
- commit with quality gate
- retrieval for next conversation
- feedback-driven confidence adjustment

## Why this approach

- Existing Open WebUI and code agent already cover UI + conversation runtime.
- Fastest usable path is a standalone memory orchestrator service with simple HTTP API.
- To avoid blocking on infrastructure, local SQLite is used first; schema aligns with future Postgres migration.

## Key decisions

1. Local-first fallback
- Remote LLM/embedding failures must not break the flow.
- Implemented heuristic extraction + local hashed embeddings fallback.

2. Strict commit gate
- `user_rating <= 2` does not enter active memory to reduce pollution.

3. Update over append
- On commit, search similar memory within same scenario and update version when above threshold.

4. Structured context package
- API accepts `conversation_window`, `tool_trace`, `artifact_diff`, `user_feedback`.
- Preprocessor derives scenario and clues before model extraction.

## Implemented files

- `app/main.py`
- `app/config.py`
- `app/db.py`
- `app/models.py`
- `app/schemas.py`
- `app/services/preprocessor.py`
- `app/services/llm_client.py`
- `app/services/embedding_client.py`
- `app/services/memory_service.py`
- `.env.example`
- `README.md`

## Known limits in this iteration

- Uses SQLite JSON fields; no pgvector index yet.
- No share API in first cut.
- No auth layer yet (assumes trusted internal network).
- No background job queue; all actions are synchronous.

## Next iteration candidates

1. Migrate storage to Postgres + pgvector with migration scripts.
2. Add auth and tenant-level access control.
3. Add `/v1/memory/share` and shared-memory retrieval scope.
4. Add offline re-evaluation flow for low-confidence cards.
