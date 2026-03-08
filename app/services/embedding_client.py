import hashlib
import logging
import math
from typing import Any

import httpx

from app.config import Settings


logger = logging.getLogger(__name__)


class EmbeddingClient:
    def __init__(self, settings: Settings):
        self.settings = settings

    def embed(self, text: str) -> list[float]:
        if self.settings.effective_embedding_api_key:
            try:
                return self._remote_embed(text)
            except Exception as exc:  # noqa: BLE001
                logger.warning(
                    "remote_embed_failed fallback=local exc=%s — stored embeddings may be dimension-incompatible",
                    exc,
                )
                return self._local_embed(text)
        return self._local_embed(text)

    def _remote_embed(self, text: str) -> list[float]:
        base = self.settings.effective_embedding_base_url.rstrip("/")
        url = f"{base}/embeddings"
        headers = {
            "Authorization": f"Bearer {self.settings.effective_embedding_api_key}",
            "Content-Type": "application/json",
        }
        payload = {
            "model": self.settings.embedding_model,
            "input": text,
        }
        with httpx.Client(timeout=self.settings.embedding_timeout_seconds) as client:
            resp = client.post(url, headers=headers, json=payload)
            resp.raise_for_status()
            body = resp.json()

        data = body.get("data", [])
        if not data:
            raise ValueError("empty embedding response")
        vector = data[0].get("embedding")
        if not isinstance(vector, list) or not vector:
            raise ValueError("invalid embedding vector")
        return [float(v) for v in vector]

    def _local_embed(self, text: str) -> list[float]:
        dim = self.settings.embedding_dimension
        vec = [0.0] * dim
        if not text:
            return vec
        text_lower = text.lower()
        tokens = text_lower.split()
        # Add character bigrams for fuzzy/partial matching
        for i in range(len(text_lower) - 1):
            tokens.append(text_lower[i : i + 2])
        for token in tokens:
            digest = hashlib.sha256(token.encode("utf-8")).digest()
            idx = int.from_bytes(digest[:4], "big") % dim
            sign = 1.0 if digest[4] % 2 == 0 else -1.0
            vec[idx] += sign

        norm = math.sqrt(sum(v * v for v in vec))
        if norm <= 1e-9:
            return vec
        return [v / norm for v in vec]



def cosine_similarity(a: list[float] | None, b: list[float] | None) -> float:
    if not a or not b:
        return 0.0
    if len(a) != len(b):
        return 0.0
    dot = 0.0
    na = 0.0
    nb = 0.0
    for x, y in zip(a, b):
        dot += x * y
        na += x * x
        nb += y * y
    if na <= 1e-9 or nb <= 1e-9:
        return 0.0
    return dot / math.sqrt(na * nb)
