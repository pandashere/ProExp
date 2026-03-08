# ProExp Limitations

## Recommended scope

ProExp is currently best suited for small internal teams working inside a trusted intranet or controlled engineering environment.

## Current limitations

- Retrieval is still single-node and database-first; the new middleware seam is ready for FAISS or other ANN backends, but no production accelerator ships by default.
- The default storage and deployment path targets lightweight setups, not large-scale multi-region traffic.
- UI flows are optimized for operational usefulness, not polished product-grade multi-tenant UX.
- Authentication is intentionally simple and should be hardened before any internet-facing deployment.
- Access control is designed for team/project sharing, not enterprise-grade RBAC or compliance regimes.
- Ranking quality depends on embeddings and input wording; English commands and original error text still work best.
- There is no built-in background indexing pipeline, async task queue, or distributed cache layer yet.

## Practical recommendation

Use ProExp for private engineering knowledge capture, recall, and lightweight sharing in a small team. For larger deployments, add a dedicated retrieval backend, stronger auth, and more explicit service boundaries first.
