"""Embedding and reranking seam: real open-source models (fastembed, ONNX on CPU) or a
deterministic hashing embedder for tests (no download, no network)."""

from __future__ import annotations

import hashlib
import math
import re
from typing import Protocol

_WORD = re.compile(r"[a-z0-9]+")


class Embedder(Protocol):
    name: str

    def embed(self, texts: list[str]) -> list[list[float]]: ...
    def embed_query(self, text: str) -> list[float]: ...


class HashEmbedder:
    """Bag of hashed words, L2-normalised. Lexical only, but stable and free."""

    def __init__(self, dim: int = 256):
        self.dim = dim
        self.name = f"hash-{dim}"

    def _one(self, text: str) -> list[float]:
        vec = [0.0] * self.dim
        for word in _WORD.findall(text.lower()):
            vec[int(hashlib.md5(word.encode()).hexdigest()[:8], 16) % self.dim] += 1.0
        norm = math.sqrt(sum(v * v for v in vec)) or 1.0
        return [v / norm for v in vec]

    def embed(self, texts):
        return [self._one(t) for t in texts]

    def embed_query(self, text):
        return self._one(text)


class FastEmbedder:
    def __init__(self, model: str):
        self.name = model
        self._model = None

    def _load(self):
        if self._model is None:
            from fastembed import TextEmbedding

            self._model = TextEmbedding(self.name)
        return self._model

    def embed(self, texts):
        return [v.tolist() for v in self._load().embed(texts, batch_size=256)]

    def embed_query(self, text):
        return next(iter(self._load().query_embed([text]))).tolist()


class FastReranker:
    """Cross-encoder: reads query and passage together, so it ranks better than vectors
    alone, but costs more; used only on the top candidates."""

    def __init__(self, model: str):
        self.name = model
        self._model = None

    def score(self, query: str, texts: list[str]) -> list[float]:
        if self._model is None:
            from fastembed.rerank.cross_encoder import TextCrossEncoder

            self._model = TextCrossEncoder(self.name)
        return [float(s) for s in self._model.rerank(query, texts)]
