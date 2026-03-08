# ProExp Refactor Plan

## Goals

- Separate product surfaces, orchestration, and infrastructure concerns.
- Make each component replaceable with narrow contracts.
- Introduce a retrieval middleware seam for FAISS and future ANN backends.
- Keep behavior stable while iteratively extracting modules.

## Target module boundaries

### 1. Entry surfaces
- `app/main.py` for HTTP only.
- `app/mcp_server.py` for MCP only.
- Future CLI or worker entrypoints should remain independent.

### 2. Application services
- Keep orchestration in thin service classes.
- Push database querying, retrieval, and model-client concerns into dedicated modules.

### 3. Domain contracts
- Define small protocols for extraction, embedding, retrieval middleware, and candidate repositories.
- Allow constructor injection for easy replacement in tests and deployments.

### 4. Retrieval stack
- `CandidateRepository`: visible-memory loading.
- `RetrievalMiddlewareChain`: bridge layer for FAISS / pgvector hybrid search / reranking.
- `WeightedRetrievalScorer`: deterministic fallback scorer.
- `RetrievalService`: orchestrates the retrieval pipeline.

### 5. Infrastructure adapters
- SQLAlchemy adapters for storage.
- HTTP adapters for LLM/embedding vendors.
- Future FAISS adapter plugged in as middleware or repository.

## Immediate refactor executed in this repo

- Added replaceable extractor and embedding contracts.
- Extracted retrieval repository, middleware chain, scorer, and retrieval service.
- Kept the default middleware as passthrough to preserve current behavior.
- Left a clean insertion point for FAISS-style candidate pruning or hybrid recall.

## Next recommended steps

1. Extract project/share/admin operations from `MemoryService` into dedicated service modules.
2. Add a retrieval middleware registry driven by config import paths.
3. Introduce offline index build / refresh commands for FAISS or other ANN stores.
4. Split UI assets from backend package if the repo will be publicly maintained.
5. Add benchmark fixtures for retrieval latency and recall before switching accelerators.
