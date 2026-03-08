from __future__ import annotations

from dataclasses import dataclass, field
from typing import Protocol

from app.retrieval.models import CandidateKey, CandidateMemory, RetrievalExecutionContext


CandidateMap = dict[CandidateKey, CandidateMemory]


@dataclass
class RetrievalMiddlewareState:
    candidates: CandidateMap
    metadata: dict[str, object] = field(default_factory=dict)


class RetrievalMiddleware(Protocol):
    name: str

    def apply(self, context: RetrievalExecutionContext, state: RetrievalMiddlewareState) -> RetrievalMiddlewareState:
        ...


class PassthroughRetrievalMiddleware:
    name = "passthrough"

    def apply(self, context: RetrievalExecutionContext, state: RetrievalMiddlewareState) -> RetrievalMiddlewareState:
        state.metadata.setdefault("middleware", []).append(self.name)
        return state


class RetrievalMiddlewareChain:
    def __init__(self, middlewares: list[RetrievalMiddleware] | None = None):
        self.middlewares = middlewares or [PassthroughRetrievalMiddleware()]

    def apply(self, context: RetrievalExecutionContext, candidates: CandidateMap) -> RetrievalMiddlewareState:
        state = RetrievalMiddlewareState(candidates=dict(candidates))
        for middleware in self.middlewares:
            state = middleware.apply(context, state)
        return state
