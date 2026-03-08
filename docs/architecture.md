# ProExp Architecture

## Runtime surfaces

- `app/main.py`: FastAPI surface for UI and HTTP APIs.
- `app/mcp_server.py`: MCP surface for agent-side integration.
- `app/services/memory_service.py`: orchestration layer for memory lifecycle APIs.
- `app/retrieval/`: pluggable retrieval pipeline with repository, middleware, scorer, and service.
- `ui/`: lightweight admin and user pages.
- `tests/`: API, MCP, UI-route, and regression coverage.

## Replaceable components

- Extraction: swap `LLMExtractor` with any `MemoryCardExtractor` implementation.
- Embedding: swap `EmbeddingClient` with any `EmbeddingProvider` implementation.
- Candidate loading: replace `SqlAlchemyCandidateRepository` for another storage/index source.
- Retrieval middleware: insert FAISS or ANN bridge logic without rewriting `MemoryService`.
- Scoring: replace `WeightedRetrievalScorer` independently from storage and middleware.

## Retrieval flow

1. API/MCP calls `MemoryService.retrieve()`.
2. `RetrievalService` loads visible candidates through a repository.
3. Middleware chain can shrink, rerank, or bridge to external indexes.
4. Scorer computes final weighted ranking.
5. `MemoryService` records retrieve-hit events and returns schema models.
