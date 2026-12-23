"""Text embeddings.

The default runs locally through fastembed (ONNX Runtime, no GPU, no API key),
so documents never leave the machine to be embedded.
"""

from __future__ import annotations

import hashlib
import math
import os
import re
import threading
from collections.abc import Sequence
from typing import Protocol

from docintake.models import EMBEDDING_DIM

_TOKEN = re.compile(r"[a-z0-9]+")


class Embedder(Protocol):
    name: str

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]: ...

    def embed_query(self, text: str) -> list[float]: ...


class FastEmbedEmbedder:
    """A local sentence-embedding model, loaded on first use."""

    def __init__(self, model_name: str) -> None:
        self.name = model_name
        self._model = None
        self._lock = threading.Lock()

    def _load(self):
        with self._lock:
            if self._model is None:
                from fastembed import TextEmbedding

                self._model = TextEmbedding(
                    model_name=self.name, cache_dir=os.environ.get("FASTEMBED_CACHE_PATH")
                )
            return self._model

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        if not texts:
            return []
        vectors = [vector.tolist() for vector in self._load().passage_embed(list(texts))]
        _check_width(vectors[0], self.name)
        return vectors

    def embed_query(self, text: str) -> list[float]:
        vector = next(iter(self._load().query_embed(text))).tolist()
        _check_width(vector, self.name)
        return vector


class HashEmbedder:
    """Deterministic bag-of-words vectors, for tests and offline development.

    Texts that share words get similar vectors, which is enough to exercise
    retrieval end to end without downloading a model. Select it with
    EMBEDDING_MODEL=hash.
    """

    name = "hash"

    def embed_documents(self, texts: Sequence[str]) -> list[list[float]]:
        return [self._embed(text) for text in texts]

    def embed_query(self, text: str) -> list[float]:
        return self._embed(text)

    @staticmethod
    def _embed(text: str) -> list[float]:
        vector = [0.0] * EMBEDDING_DIM
        for token in _TOKEN.findall(text.lower()):
            digest = hashlib.md5(token.encode(), usedforsecurity=False).digest()
            index = int.from_bytes(digest[:4], "big") % EMBEDDING_DIM
            vector[index] += 1.0 if digest[4] % 2 else -1.0
        norm = math.sqrt(sum(value * value for value in vector))
        if norm == 0:
            vector[0] = 1.0
            return vector
        return [value / norm for value in vector]


def create_embedder(model_name: str) -> Embedder:
    return HashEmbedder() if model_name == "hash" else FastEmbedEmbedder(model_name)


def mean_vector(vectors: Sequence[Sequence[float]]) -> list[float] | None:
    """The normalised mean of a set of vectors, used as a document-level embedding."""
    if not vectors:
        return None
    width = len(vectors[0])
    mean = [sum(vector[i] for vector in vectors) / len(vectors) for i in range(width)]
    norm = math.sqrt(sum(value * value for value in mean))
    return [value / norm for value in mean] if norm else mean


def _check_width(vector: Sequence[float], model_name: str) -> None:
    if len(vector) != EMBEDDING_DIM:
        raise RuntimeError(
            f"Embedding model {model_name!r} produces {len(vector)}-dimensional vectors, "
            f"but the database schema stores {EMBEDDING_DIM}. Use a {EMBEDDING_DIM}-dimensional "
            "model or migrate the vector columns."
        )
