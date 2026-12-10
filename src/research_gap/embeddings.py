"""Load one pinned Sentence Transformers model from local files only."""


class EmbeddingTokenLimitError(ValueError):
    """The configured token window or input cannot fit the encoder."""


class LocalSentenceEncoder:
    def __init__(self, model: str, revision: str):
        self.model = model
        self.revision = revision
        self.identity = f"{model}@{revision}"
        self._encoder = None

    def _load(self):
        if self._encoder is None:
            from sentence_transformers import SentenceTransformer

            self._encoder = SentenceTransformer(
                self.model, revision=self.revision, local_files_only=True, device="cpu",
                trust_remote_code=False,
            )
        return self._encoder

    @property
    def max_input_tokens(self) -> int:
        return self._load().max_seq_length

    @property
    def special_tokens(self) -> int:
        return self._load().tokenizer.num_special_tokens_to_add(pair=False)

    def token_offsets(self, text: str) -> list[tuple[int, int]]:
        encoded = self._load().tokenizer(
            text, add_special_tokens=False, truncation=False, return_offsets_mapping=True, verbose=False,
        )
        return encoded["offset_mapping"]

    def encode(self, texts: list[str]):
        return self._load().encode(texts, normalize_embeddings=True)

    def encode_passages(self, texts: list[str], *, max_content_tokens: int | None = None):
        encoder = self._load()
        limit = self.max_input_tokens
        if max_content_tokens is not None:
            limit = min(limit, max_content_tokens + self.special_tokens)
        encoded = encoder.tokenizer(texts, add_special_tokens=True, truncation=False, verbose=False)
        if any(len(ids) > limit for ids in encoded["input_ids"]):
            raise EmbeddingTokenLimitError("input exceeds the embedding token limit")
        # An explicit empty prompt keeps the model input identical to the text we checked.
        return encoder.encode(texts, normalize_embeddings=True, prompt="")

    def encode_queries(self, texts: list[str], *, instructed: bool = False):
        prefix = "Represent this sentence for searching relevant passages: " if instructed else ""
        return self.encode_passages([prefix + text for text in texts])
