"""Bounded candidate generation and progressive evidence access for one paper."""

from collections import defaultdict
from dataclasses import dataclass, field
from sqlite3 import OperationalError
from time import monotonic
from typing import Literal

from pydantic import Field

from ..acquisition.contracts import AcquisitionOutcome
from ..contracts import Contract, Passage
from .contracts import IndexStatus, RetrievalOutcome, RetrievalQuery, RetrievedPassage
from .field_queries import FieldName, field_queries
from .lexical import PaperLexicalIndex
from .provenance import resolve_hit
from .retrieval import LocalRetriever
from .sections import FIELD_SECTIONS, citation_dense_chunk, section_cues

POLICY_REVISION = "hybrid-fields-v3"


class HybridPolicy(Contract):
    depth: int = Field(default=100, ge=1, le=100)
    seconds: float = Field(default=4, gt=0, le=20)
    instructed: bool = True
    dense_weight: float = Field(default=1, ge=0, le=4)
    lexical_weight: float = Field(default=1, ge=0, le=4)
    section_weight: float = Field(default=0, ge=0, le=4)
    exclude_bibliography: bool = True
    ranking: Literal["lexical_first", "fusion", "field_fusion"] = "field_fusion"


@dataclass
class CandidatePool:
    passages: dict[str, Passage] = field(default_factory=dict)
    dense: tuple[tuple[str, ...], ...] = ()
    lexical: tuple[tuple[str, ...], ...] = ()
    section: tuple[str, ...] = ()
    diagnostics: tuple[str, ...] = ()

    @property
    def ids(self) -> set[str]:
        return {pid for branch in (*self.dense, *self.lexical, self.section) for pid in branch}


def _branch_scores(rankings: tuple[tuple[str, ...], ...]) -> dict[str, float]:
    scores: dict[str, float] = {}
    for ranking in rankings:
        for rank, pid in enumerate(ranking, 1):
            # Correlated rephrasings count once per channel.
            scores[pid] = max(scores.get(pid, 0), 1 / (60 + rank))
    return scores


def _similar_span(left: Passage, right: Passage) -> bool:
    if (left.page, left.region_id, left.representation_id) != (right.page, right.region_id, right.representation_id):
        return False
    overlap = min(left.end, right.end) - max(left.start, right.start)
    return 2 * overlap >= min(left.end - left.start, right.end - right.start)


def rank_pool(pool: CandidatePool, policy: HybridPolicy, limit: int,
              examined: tuple[str, ...] = ()) -> tuple[tuple[str, float], ...]:
    scores: dict[str, float] = defaultdict(float)
    for weight, rankings in ((policy.dense_weight, pool.dense), (policy.lexical_weight, pool.lexical),
                             (policy.section_weight, (pool.section,))):
        if weight:
            best = _branch_scores(rankings)
            if policy.ranking == "field_fusion" and rankings:
                # Favor agreement on the actual requested field/query over title expansions.
                focused = _branch_scores(rankings[:1])
                for pid, score in focused.items():
                    best[pid] += 0.15 * score
            for pid, score in best.items():
                scores[pid] += weight * score
    result = []
    accepted = [pool.passages[pid] for pid in examined if pid in pool.passages]
    lexical_scores = _branch_scores(pool.lexical) if policy.ranking in {"lexical_first", "field_fusion"} and policy.lexical_weight else {}
    # Keep lexical ordering when it has a match. Dense candidates fill a shallow result.
    for pid in sorted(scores, key=lambda pid: (0, -lexical_scores[pid], pid) if pid in lexical_scores
                      else (1, -scores[pid], pid)):
        passage = pool.passages[pid]
        if any(_similar_span(passage, earlier) for earlier in accepted):
            continue
        result.append((pid, scores[pid]))
        accepted.append(passage)
        if len(result) == limit:
            break
    if policy.ranking == "field_fusion":
        # Rerank bounded bands of results after overlap removal so a matching candidate
        # stays within the original result window.
        result = [hit for start in range(0, len(result), 5)
                  for hit in sorted(result[start:start + 5], key=lambda pair: -pair[1])]
    return tuple(result)


@dataclass
class PaperTextWindow:
    passages: tuple[Passage, ...]
    has_more: bool
    source_incomplete: bool
    reason: str | None = None


class HybridRetriever:
    def __init__(self, legacy: LocalRetriever, policy: HybridPolicy):
        self.legacy = legacy
        self.index = legacy.index
        self.policy = policy
        self.lexical = PaperLexicalIndex(self.index)
        self._cached_document = None
        self._cached_source = None
        self._cached_passages: dict[str, Passage] = {}
        self._cached_cues = section_cues(None)

    def _open(self, scope: RetrievalQuery, source: AcquisitionOutcome) -> IndexStatus | None:
        if scope.paper is None or (source.session_id, source.job_id) != (scope.session_id, scope.job_id):
            return None
        status = self.legacy.ready_documents(scope).get(source.document.id)
        if status is None or (source.study_id, source.acquired_version_id) != (status.study_id, status.version_id):
            return None
        if self._cached_document != status or self._cached_source != source:
            if self.index.repository.get(source.study_id) != source:
                return None
            self._cached_passages = {
                passage.id: passage for passage in self.index.passages(status.document_id)
                if resolve_hit(source, RetrievedPassage(passage=passage, version_id=status.version_id,
                                                         score=0, rank=1), passage)
            }
            self._cached_cues = section_cues(source.representation)
            self._cached_document = status
            self._cached_source = source
        return status if len(self._cached_passages) == status.passage_count else None

    def bibliography_ids(self) -> frozenset[str]:
        source = self._cached_source
        pages = len(source.representation.pages) if source and source.representation else 0
        return frozenset(p.id for p in self._cached_passages.values()
                         if (p.page, p.region_id) in self._cached_cues.bibliography
                         or (pages and p.page and p.page > pages / 2 and citation_dense_chunk(p.quote)))

    def _dense(self, queries: tuple[str, ...], status: IndexStatus, excluded: tuple[str, ...],
               limit: int, deadline: float) -> tuple[tuple[str, ...], ...]:
        embedder = self.index.embedder
        encode_queries = getattr(embedder, "encode_queries", None)
        vectors = (encode_queries(list(queries), instructed=self.policy.instructed)
                   if encode_queries else embedder.encode_passages(list(queries)))
        if monotonic() >= deadline:
            return ()
        required = {"session_id": status.session_id, "job_id": status.job_id, "version_id": status.version_id,
                    "study_id": status.study_id, "document_id": status.document_id}
        filters = [{key: value} for key, value in required.items()]
        if excluded:
            filters.append({"passage_id": {"$nin": list(excluded)}})
        result = self.index.collection.query(query_embeddings=vectors, where={"$and": filters},
                                             n_results=limit, include=["metadatas", "distances"])
        excluded_ids = set(excluded)
        rankings = []
        for metadata, distances in zip(result["metadatas"], result["distances"], strict=True):
            entries = []
            for item, distance in zip(metadata, distances, strict=True):
                pid = item["passage_id"]
                if (any(item.get(key) != value for key, value in required.items())
                        or pid not in self._cached_passages or pid in excluded_ids):
                    raise ValueError("dense candidate scope mismatch")
                entries.append((distance, pid))
            rankings.append(tuple(pid for _, pid in sorted(entries)))
        return tuple(rankings)

    def candidates(self, scope: RetrievalQuery, source: AcquisitionOutcome, research_field: FieldName,
                   *, title: str = "", abstract: str | None = None, deadline: float | None = None,
                   section: bool = False, focus_query: str | None = None) -> CandidatePool:
        end = monotonic() + self.policy.seconds
        deadline = end if deadline is None else min(end, deadline)
        status = self._open(scope, source)
        if status is None:
            return CandidatePool(diagnostics=("scope_has_no_ready_document",))
        query_inputs = field_queries(source, research_field, title, abstract)
        if self.policy.ranking == "field_fusion" and focus_query and focus_query.strip():
            focus = " ".join(focus_query.split())[:240]
            query_inputs = tuple(dict.fromkeys((focus, *query_inputs)))
        blocked = set(scope.exclude_passage_ids)
        if self.policy.exclude_bibliography:
            blocked.update(self.bibliography_ids())
        excluded = tuple(sorted(blocked))
        pool = CandidatePool(passages=self._cached_passages)
        limit = min(self.policy.depth, len(pool.passages) - len(blocked.intersection(pool.passages)))
        if not limit:
            return pool
        diagnostics = []
        if monotonic() < deadline:
            try:
                if self.lexical.prepare(status, deadline):
                    pool.lexical = tuple(self.lexical.rank(status, query, limit, excluded, deadline)
                                         for query in query_inputs if monotonic() < deadline)
                    if any(pid not in pool.passages or pid in blocked for arm in pool.lexical for pid in arm):
                        pool.lexical = ()
                        diagnostics.append("lexical_scope_mismatch")
                else:
                    diagnostics.append("lexical_index_unavailable")
            except OperationalError:
                diagnostics.append("lexical_query_unavailable")
        if monotonic() < deadline:
            try:
                pool.dense = self._dense(query_inputs, status, excluded, limit, deadline)
            except Exception:
                diagnostics.append("dense_query_unavailable")
        if section and monotonic() < deadline:
            preferred = FIELD_SECTIONS[research_field]
            pool.section = tuple(p.id for p in pool.passages.values() if p.id not in blocked
                                 and self._cached_cues.labels.get((p.page, p.region_id)) in preferred)[:limit]
        if monotonic() >= deadline:
            diagnostics.append("retrieval_time_limit")
        pool.diagnostics = tuple(diagnostics)
        return pool

    def result(self, pool: CandidatePool, scope: RetrievalQuery) -> RetrievalOutcome:
        if pool.diagnostics == ("scope_has_no_ready_document",):
            return RetrievalOutcome(status="no_index", reason=pool.diagnostics[0])
        hits = rank_pool(pool, self.policy, scope.top_k, scope.exclude_passage_ids)
        return RetrievalOutcome(status="ok", reason=pool.diagnostics[0] if pool.diagnostics else None,
                                hits=tuple(RetrievedPassage(passage=pool.passages[pid], score=score,
                                                            rank=rank, version_id=scope.paper.version_id)
                                           for rank, (pid, score) in enumerate(hits, 1)))

    def review(self, scope: RetrievalQuery, source: AcquisitionOutcome, *, after: str | None = None,
               max_tokens: int = 1200, max_passages: int = 5, deadline: float) -> PaperTextWindow:
        """Provide the next exact source spans on explicit request from a later reviewer."""
        incomplete = source.document.parsing in {"partial", "failed"}
        if not 1 <= max_tokens <= 4000 or not 1 <= max_passages <= 10:
            raise ValueError("invalid review budget")
        if monotonic() >= deadline or self._open(scope, source) is None:
            return PaperTextWindow((), False, incomplete, "scope_or_time_limit")
        ids = list(self._cached_passages)
        if after is not None and after not in self._cached_passages:
            return PaperTextWindow((), False, incomplete, "invalid_review_cursor")
        start = ids.index(after) + 1 if after is not None else 0
        remaining = max_tokens
        selected = []
        for index in range(start, len(ids)):
            passage = self._cached_passages[ids[index]]
            if monotonic() >= deadline or len(selected) >= max_passages:
                return PaperTextWindow(tuple(selected), True, incomplete, "review_budget_limit")
            size = len(self.index.embedder.token_offsets(passage.quote))
            if monotonic() >= deadline:
                return PaperTextWindow(tuple(selected), True, incomplete, "review_time_limit")
            if size > remaining:
                return PaperTextWindow(tuple(selected), True, incomplete, "review_token_limit")
            selected.append(passage)
            remaining -= size
        return PaperTextWindow(tuple(selected), False, incomplete)
