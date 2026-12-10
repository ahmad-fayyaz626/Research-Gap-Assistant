"""Retrieve paper evidence, check model proposals, and save verified fields."""

from time import monotonic, time

from ..acquisition.contracts import AcquisitionOutcome
from ..contracts import Extraction, Passage
from ..rag.contracts import PaperScope, PassageRetriever, RetrievalOutcome, RetrievalQuery, RetrievedPassage
from ..rag.hybrid import HybridRetriever
from .contracts import (
    FIELDS,
    AnalysisLimits,
    CheckedField,
    ClaimSupport,
    ExtractionModel,
    ModelReply,
    PaperProfile,
    ResearchField,
    evidence_source,
    checked_evidence_level,
)
from .evidence import resolve_hit, reviewed_all_text
from .repository import AnalysisRepository

FIELD_QUERIES: dict[ResearchField, str] = {
    "problem": "research problem, motivation, and question addressed",
    "methods": "method, intervention, approach, or experimental design",
    "datasets": "dataset, benchmark, population, or data source",
    "metrics": "evaluation metrics and measurement procedures",
    "findings": "results and reported findings",
    "limitations": "limitations, exclusions, and threats to validity",
}


class PaperAnalyst:
    def __init__(
        self,
        repository: AnalysisRepository,
        retriever: PassageRetriever,
        load_passage,
        model: ExtractionModel,
        support: ClaimSupport,
        limits: AnalysisLimits,
        started: float,
        hybrid: HybridRetriever | None = None,
    ):
        self.repository = repository
        self.retriever = retriever
        self.load_passage = load_passage
        self.model = model
        self.support = support
        self.limits = limits
        self.deadline = started + limits.seconds
        self.hybrid = hybrid

    def analyze(self, source: AcquisitionOutcome, corpus_id: str, *, title: str = "",
                abstract: str | None = None) -> PaperProfile:
        if (source.session_id, source.job_id) != self.repository.scope:
            raise ValueError("paper source is outside this job")
        saved = self.repository.profile(source.document.id)
        if saved:
            return saved
        fields = {}
        paper = PaperScope(
            study_id=source.study_id,
            version_id=source.acquired_version_id,
            document_id=source.document.id,
        )
        for field in FIELDS:
            result = self.repository.field(paper.document_id, field)
            if result is None:
                result = self._analyze_field(source, paper, corpus_id, field, title, abstract)
                self.repository.save_field(paper.document_id, result)
            fields[field] = result
        supported = sum(
            item.extraction.status in {"supported", "explicit_negative"}
            for item in fields.values()
        )
        profile = PaperProfile(
            session_id=source.session_id,
            job_id=source.job_id,
            study_id=paper.study_id,
            version_id=paper.version_id,
            document_id=paper.document_id,
            corpus_id=corpus_id,
            model=self.model.identity,
            support_checker=self.support.identity,
            configuration=self.repository.configuration,
            availability=source.document.availability,
            parsing=source.document.parsing,
            evidence_source=evidence_source(source.document),
            evidence_level=checked_evidence_level(evidence_source(source.document), bool(supported)),
            fields=fields,
            status=(
                "complete"
                if supported == len(FIELDS) and source.document.parsing != "partial"
                else "partial" if supported else "unavailable"
            ),
            source_reason=source.failure_reason,
            representation_id=source.document.representation_id,
            unevaluated_pages=(
                tuple(
                    page.number
                    for page in source.representation.pages
                    if page.status in {"partial", "unavailable"}
                )
                if source.representation
                else ()
            ),
        )
        self.repository.save_profile(profile)
        return profile

    def _analyze_field(
        self,
        source: AcquisitionOutcome,
        paper: PaperScope,
        corpus_id: str,
        field: ResearchField,
        title: str,
        abstract: str | None,
    ) -> CheckedField:
        examined: dict[str, Passage] = {}
        diagnostics = []
        expanded = False
        ranked = None
        if evidence_source(source.document) == "none":
            diagnostics.append("no_usable_source_text")
        else:
            for expanded in (False, True):
                if time() >= self.deadline:
                    diagnostics.append("analysis_time_limit")
                    break
                query = RetrievalQuery(
                    session_id=source.session_id,
                    job_id=source.job_id,
                    paper=paper,
                    corpus_id=corpus_id,
                    query=FIELD_QUERIES[field],
                    top_k=(
                        self.limits.expanded_passages
                        if expanded
                        else self.limits.initial_passages
                    ),
                    exclude_passage_ids=tuple(examined),
                )
                if self.hybrid is None:
                    result = self.retriever.retrieve(query)
                else:
                    if ranked is None:
                        ranked, warnings = self._ranked_field(query, source, field, title, abstract)
                        diagnostics.extend(warnings)
                    first = self.limits.initial_passages if expanded else 0
                    hits = []
                    for pid in ranked[first:first + query.top_k]:
                        passage = self.load_passage(paper.document_id, pid)
                        if passage is None:
                            diagnostics.append("committed_passage_missing")
                            continue
                        hits.append(RetrievedPassage(passage=passage, rank=len(hits) + 1,
                                                     version_id=paper.version_id, score=0))
                    result = RetrievalOutcome(status="ok", hits=tuple(hits))
                if result.status != "ok":
                    diagnostics.append(result.reason or result.status)
                    break
                added = {}
                for hit in result.hits[: query.top_k]:
                    passage = hit.passage
                    if resolve_hit(
                        source, hit, self.load_passage(paper.document_id, passage.id)
                    ):
                        if passage.id not in examined:
                            added[passage.id] = passage
                    else:
                        diagnostics.append("citation_scope_or_span_mismatch")
                if not added:
                    if expanded:
                        break
                    continue
                examined.update(added)
                reply, reason = self._propose(
                    paper.document_id, field, expanded, tuple(examined.values())
                )
                if reason:
                    diagnostics.append(reason)
                    if reason in {"analysis_budget_exhausted", "analysis_time_limit"}:
                        break
                    continue
                if reply.claim is None:
                    if reviewed_all_text(source, tuple(examined.values())):
                        break
                    continue
                claim = reply.claim
                if not all(passage_id in examined for passage_id in claim.evidence_ids):
                    diagnostics.append("proposed_citation_not_examined")
                    continue
                evidence = tuple(
                    examined[passage_id] for passage_id in claim.evidence_ids
                )
                try:
                    supported = self.support.supports(field, claim, evidence)
                except Exception:
                    diagnostics.append("support_checker_failed")
                    continue
                if not supported:
                    diagnostics.append("claim_not_supported")
                    continue
                return CheckedField(
                    extraction=Extraction(
                        study_id=source.study_id,
                        field=field,
                        status=claim.status,
                        value=claim.value,
                        evidence_ids=tuple(dict.fromkeys(claim.evidence_ids)),
                        examined_passage_ids=tuple(examined),
                    ),
                    diagnostics=tuple(diagnostics),
                    expanded=expanded,
                )
        if source.document.availability == "full_text" and source.document.parsing in {
            "partial",
            "failed",
        }:
            diagnostics.append("incomplete_pdf_extraction")
        status = (
            "unreported"
            if not diagnostics and reviewed_all_text(source, tuple(examined.values()))
            else "insufficient_evidence"
        )
        if status == "insufficient_evidence" and not diagnostics:
            diagnostics.append(
                "source_not_fully_examined" if examined else "no_retrieved_evidence"
            )
        return CheckedField(
            extraction=Extraction(
                study_id=source.study_id,
                field=field,
                status=status,
                examined_passage_ids=tuple(examined),
            ),
            diagnostics=tuple(dict.fromkeys(diagnostics)),
            expanded=expanded,
        )

    def _ranked_field(self, query: RetrievalQuery, source: AcquisitionOutcome, field: ResearchField,
                      title: str, abstract: str | None):
        paper = query.paper
        saved = self.repository.retrieval(paper.document_id, field)
        if paper.document_id not in self.hybrid.legacy.ready_documents(query):
            return (), ("scope_has_no_ready_document",)
        if saved is not None:
            return saved
        pool = self.hybrid.candidates(
            query, source, field, title=title, abstract=abstract,
            deadline=monotonic() + max(0, self.deadline - time()), section=self.hybrid.policy.section_weight > 0,
        )
        total = self.limits.initial_passages + self.limits.expanded_passages
        result = self.hybrid.result(pool, query.model_copy(update={"top_k": total}))
        ranked = tuple(hit.passage.id for hit in result.hits)
        self.repository.save_retrieval(paper.document_id, field, ranked, pool.diagnostics)
        return ranked, pool.diagnostics

    def _propose(
        self,
        document_id: str,
        field: ResearchField,
        expanded: bool,
        passages: tuple[Passage, ...],
    ):
        saved = self.repository.saved_reply(document_id, field, expanded)
        if saved:
            if saved["reply"]:
                return ModelReply.model_validate_json(saved["reply"]), None
            return None, "invalid_or_unavailable_model_response"
        remaining = self.deadline - time()
        if remaining <= 0:
            return None, "analysis_time_limit"
        attempt = self.repository.reserve(document_id, field, expanded, self.limits)
        if attempt is None:
            return None, "analysis_budget_exhausted"
        started = monotonic()
        try:
            reply = ModelReply.model_validate(
                self.model.propose(
                    field,
                    passages,
                    timeout=remaining,
                    max_tokens=self.limits.tokens_per_call,
                )
            )
            if reply.tokens is not None and reply.tokens > self.limits.tokens_per_call:
                reply = None
        except Exception:
            reply = None
        self.repository.settle(attempt, reply, monotonic() - started)
        return (
            (reply, None)
            if reply is not None
            else (None, "invalid_or_unavailable_model_response")
        )
