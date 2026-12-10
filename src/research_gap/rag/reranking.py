"""Optional local reranking of the locked retriever's existing candidate order."""

from dataclasses import dataclass
from math import isfinite
from time import monotonic

from pydantic import Field

from ..acquisition.contracts import AcquisitionOutcome
from ..contracts import Contract
from .contracts import RetrievalOutcome, RetrievalQuery, RetrievedPassage
from .field_queries import FieldName, field_queries
from .hybrid import CandidatePool, HybridRetriever, rank_pool

MINILM_MODEL = "cross-encoder/ms-marco-MiniLM-L6-v2"
MINILM_REVISION = "233902d25c440f23af6f7d6e94d2946bac0bee0a"
RERANKING_REVISION = "cross-encoder-prefix-v1"


class RerankingConfig(Contract):
    model: str = MINILM_MODEL
    revision: str = Field(default=MINILM_REVISION, pattern=r"^[0-9a-f]{40}$")
    pool_size: int = Field(default=20, ge=10, le=100)
    batch_size: int = Field(default=8, ge=1, le=32)
    seconds: float = Field(default=1, gt=0, le=20)


@dataclass(frozen=True)
class BatchScores:
    values: tuple[float, ...] = ()
    token_lengths: tuple[int, ...] = ()
    reason: str | None = None


class LocalCrossEncoder:
    def __init__(self, config: RerankingConfig):
        self.config = config
        self._model = None

    def _load(self):
        if self._model is None:
            from sentence_transformers import CrossEncoder

            self._model = CrossEncoder(self.config.model, revision=self.config.revision, device="cpu",
                                       local_files_only=True, trust_remote_code=False,
                                       model_kwargs={"use_safetensors": True})
        return self._model

    def score_batch(self, query: str, passages: tuple[str, ...], deadline: float) -> BatchScores:
        if monotonic() >= deadline:
            return BatchScores(reason="rerank_time_limit")
        try:
            model = self._load()
            if monotonic() >= deadline:
                return BatchScores(reason="rerank_time_limit")
            pairs = [(query, passage) for passage in passages]
            encoded = model.tokenizer([query] * len(passages), list(passages), add_special_tokens=True,
                                      truncation=False, verbose=False)
            lengths = tuple(map(len, encoded["input_ids"]))
            if any(size > model.max_seq_length for size in lengths):
                return BatchScores(token_lengths=lengths, reason="rerank_pair_token_limit")
            if monotonic() >= deadline:
                return BatchScores(token_lengths=lengths, reason="rerank_time_limit")
            values = tuple(map(float, model.predict(pairs, prompt="", batch_size=len(pairs), show_progress_bar=False,
                                                   processing_kwargs={"text": {"truncation": False}})))
            if monotonic() >= deadline:
                return BatchScores(token_lengths=lengths, reason="rerank_time_limit")
            if len(values) != len(pairs) or not all(map(isfinite, values)):
                return BatchScores(token_lengths=lengths, reason="rerank_invalid_scores")
            return BatchScores(values, lengths)
        except Exception:
            return BatchScores(reason="rerank_model_unavailable")


def rerank_prefix(ordered_ids: tuple[str, ...], scores: tuple[float, ...]) -> tuple[str, ...]:
    """Retain the complete candidate order, including the untouched tail."""
    positions = sorted(range(len(scores)), key=lambda position: (-scores[position], position))
    return tuple(ordered_ids[position] for position in positions) + ordered_ids[len(scores):]


@dataclass
class _Request:
    scope: RetrievalQuery
    source: AcquisitionOutcome
    pool: CandidatePool
    query: str
    deadline: float | None


class RerankingRetriever(HybridRetriever):
    """Use the baseline candidates and publish a reranking only on full success."""

    def __init__(self, baseline: HybridRetriever, config: RerankingConfig, scorer: LocalCrossEncoder | None = None):
        super().__init__(baseline.legacy, baseline.policy)
        self.config = config
        self.scorer = scorer if scorer is not None else LocalCrossEncoder(config)
        self._request: _Request | None = None

    def candidates(self, scope: RetrievalQuery, source: AcquisitionOutcome, research_field: FieldName,
                   *, title: str = "", abstract: str | None = None, deadline: float | None = None,
                   section: bool = False) -> CandidatePool:
        pool = super().candidates(scope, source, research_field, title=title, abstract=abstract,
                                  deadline=deadline, section=section)
        query = reranking_query(source, research_field, title, abstract)
        self._request = _Request(scope, source, pool, query, deadline)
        return pool

    def result(self, pool: CandidatePool, scope: RetrievalQuery) -> RetrievalOutcome:
        request = self._request
        if (request is None or request.pool is not pool
                or request.scope.model_copy(update={"top_k": scope.top_k}) != scope
                or self._open(scope, request.source) is None):
            pool.diagnostics = (*pool.diagnostics, "rerank_scope_mismatch")
            return RetrievalOutcome(status="no_index", reason="rerank_scope_mismatch")
        ranked = rank_pool(pool, self.policy, self.config.pool_size, scope.exclude_passage_ids)
        ids = tuple(pid for pid, _ in ranked)
        if any(pool.passages[pid] != self._cached_passages.get(pid) for pid in ids):
            pool.diagnostics = (*pool.diagnostics, "rerank_scope_mismatch")
            return RetrievalOutcome(status="error", reason="rerank_scope_mismatch")
        baseline = super().result(pool, scope)
        if not ids:
            return baseline
        deadline = monotonic() + self.config.seconds
        if request.deadline is not None:
            deadline = min(deadline, request.deadline)
        values = []
        for offset in range(0, len(ids), self.config.batch_size):
            batch = ids[offset:offset + self.config.batch_size]
            scores = self.scorer.score_batch(request.query, tuple(pool.passages[pid].quote for pid in batch), deadline)
            if scores.reason or len(scores.values) != len(batch):
                reason = scores.reason or "rerank_invalid_scores"
                # The analyst checkpoints the original passage IDs and the reason together.
                pool.diagnostics = (*pool.diagnostics, reason)
                return baseline.model_copy(update={"reason": reason})
            values.extend(scores.values)
        order = rerank_prefix(ids, tuple(values))
        by_id = dict(zip(ids, values, strict=True))
        return RetrievalOutcome(status="ok", reason=baseline.reason, hits=tuple(
            RetrievedPassage(passage=pool.passages[pid], rank=rank, version_id=scope.paper.version_id,
                             score=by_id[pid])
            for rank, pid in enumerate(order[:scope.top_k], 1)
        ))


def reranking_query(source: AcquisitionOutcome, research_field: FieldName, title: str = "",
                    abstract: str | None = None) -> str:
    queries = field_queries(source, research_field, title, abstract)
    return queries[1] if title.strip() else queries[0]
