"""Bounded, process-local reuse for one live job. Keep the pinned encoder unchanged."""

from collections import OrderedDict
from hashlib import sha256

from ..embeddings import LocalSentenceEncoder


class JobEncoder(LocalSentenceEncoder):
    """Single writer per job. Query embeddings always follow the original encoder path."""

    capacity = 2048

    def __init__(self, model, revision):
        super().__init__(model, revision)
        self._vectors = OrderedDict()
        self.reused = 0

    def encode_passages(self, texts, *, max_content_tokens=None):
        if max_content_tokens is None or not texts:
            return super().encode_passages(texts, max_content_tokens=max_content_tokens)
        import numpy as np

        keys = [(max_content_tokens, sha256(text.encode()).digest()) for text in texts]
        vectors = {}
        missing = {}
        for key, text in zip(keys, texts):
            if key in self._vectors:
                self._vectors.move_to_end(key)
                vectors[key] = self._vectors[key]
            else:
                missing[key] = text
        if missing:
            encoded = super().encode_passages(list(missing.values()), max_content_tokens=max_content_tokens)
            for key, vector in zip(missing, encoded, strict=True):
                vectors[key] = self._vectors[key] = vector.copy()
                if len(self._vectors) > self.capacity:
                    self._vectors.popitem(last=False)
        self.reused += len(keys) - len(missing)
        return np.stack([vectors[key] for key in keys])
