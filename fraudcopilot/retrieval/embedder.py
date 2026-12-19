"""Local sentence-transformers embedder (no API key needed; deterministic)."""
from __future__ import annotations

import logging

DEFAULT_MODEL = "sentence-transformers/all-MiniLM-L6-v2"      # chosen by scripts/compare_embeddings.py (see docs/hyperparameters.md)
log = logging.getLogger(__name__)


class Embedder:
    def __init__(self, model_name: str = DEFAULT_MODEL):
        self.model_name = model_name
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import SentenceTransformer
            try:
                self._model = SentenceTransformer(self.model_name, local_files_only=True)
            except Exception:  # noqa: BLE001 - not cached yet: allow a one-time download
                log.info("embedding model %s not cached; downloading once", self.model_name)
                self._model = SentenceTransformer(self.model_name)
        return self._model

    def encode(self, texts: list[str]) -> list[list[float]]:
        vecs = self._load().encode(texts, normalize_embeddings=True, show_progress_bar=False)
        return [v.tolist() for v in vecs]
