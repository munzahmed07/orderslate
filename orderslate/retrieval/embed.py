"""Embedders for catalogue search.

* ``HashingEmbedder`` (default, offline, free): character 3-gram feature hashing into a
  fixed-size, L2-normalised vector. It is robust to typos ("harpik", "colget") but has
  no semantic knowledge ("makhan" vs "butter" only matches through aliases).
* ``GeminiEmbedder``: a real multilingual embedding model (needs GEMINI_API_KEY). The
  catalogue is ~250 short strings, so indexing costs a fraction of a cent.

Both return numpy arrays, so the index code doesn't care which one is used.
"""

from __future__ import annotations

import hashlib
import os
import re

import numpy as np


class HashingEmbedder:
    name = "hashing-char3-512"

    def __init__(self, dim: int = 512) -> None:
        self.dim = dim

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(self.dim, dtype=np.float32)
        t = f" {re.sub(r'[^a-z0-9 ]', ' ', text.lower())} "
        t = re.sub(r"\s+", " ", t)
        grams = [t[i:i + 3] for i in range(len(t) - 2)]
        for g in grams:
            h = int.from_bytes(hashlib.blake2b(g.encode(), digest_size=8).digest(), "little")
            v[h % self.dim] += 1.0 if (h >> 32) & 1 else -1.0
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed(self, texts: list[str]) -> np.ndarray:
        return np.stack([self._vec(t) for t in texts])


class GeminiEmbedder:
    def __init__(self, model: str = "gemini-embedding-2", dim: int = 768) -> None:
        from google import genai

        key = os.getenv("GEMINI_API_KEY")
        if not key:
            raise RuntimeError("GEMINI_API_KEY is not set")
        self._client, self.model, self.dim = genai.Client(api_key=key), model, dim
        self.name = f"{model}-{dim}"

    def embed(self, texts: list[str]) -> np.ndarray:
        from google.genai import types

        out = []
        for i in range(0, len(texts), 100):
            r = self._client.models.embed_content(
                model=self.model, contents=texts[i:i + 100],
                config=types.EmbedContentConfig(output_dimensionality=self.dim, task_type="SEMANTIC_SIMILARITY"),
            )
            out += [e.values for e in r.embeddings]
        arr = np.asarray(out, dtype=np.float32)
        return arr / np.linalg.norm(arr, axis=1, keepdims=True)


def get_embedder(kind: str | None = None):
    kind = kind or os.getenv("OS_EMBEDDER", "hashing")
    return GeminiEmbedder() if kind == "gemini" else HashingEmbedder()
