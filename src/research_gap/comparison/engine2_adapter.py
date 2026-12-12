"""Decision A: read one corpus snapshot of saved Engine 2 records (final plan §5).

The adapter only issues SELECTs. It never constructs `StrategyStore`, `StrategyAnalyst` or
`PassageIndex`, never calls `AcquisitionRepository.summary()`, and never dispatches work. The
caller holds `worker_slot(repo.jobs.path)` so no writer runs while it reads.
"""

import json
from dataclasses import dataclass, field
from hashlib import sha256

from ..acquisition.contracts import AcquisitionOutcome
from ..acquisition.repository import AcquisitionRepository, stable_key
from ..contracts import Passage
from ..discovery.contracts import Record
from ..rag.contracts import IndexStatus, RetrievedPassage
from ..rag.provenance import resolve_hit
from ..understanding.field_profiles import PaperHandoff, load_paper_handoff
from ..understanding.on_demand import EvidenceResult
from ..understanding.preliminary import (PreliminaryPaper, job_studies, load_preliminary_profiles,
                                         resolve_abstract_span)
from ..understanding.strategy_contracts import StrategyProfile
from ..understanding.strategy_store import StrategyStore
from .claim_gate import gate_on_demand, gate_strategy_claim
from .contracts import (CitedSpan, ClaimRecord, ComparisonInput, ScreeningObservation, StudyInput,
                        VersionInput)

ADAPTER_REVISION = "engine2-adapter-v1"


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def _digest(value) -> str:
    return sha256(canonical_json(value).encode()).hexdigest()


def _hash_text(text: str) -> str:
    return sha256(text.encode()).hexdigest()


def version_kind(record: Record) -> str:
    """The mapping used when Engine 2 acquires a version (`acquisition/service.py:203-204`)."""
    if record.kind in {"preprint", "posted-content"}:
        return "preprint"
    if record.kind in {"published", "journal-article", "proceedings-article"}:
        return "published"
    return "unknown"


@dataclass
class _Document:
    """Everything read for one corpus document. `cited` holds the raw stored records looked up."""

    raw_outcome: str
    outcome: AcquisitionOutcome
    profile_payload: str | None = None
    profile: StrategyProfile | None = None
    profile_ok: bool = False
    index_payload: str | None = None
    index_status: IndexStatus | None = None
    slices: dict[str, tuple[str, Passage]] = field(default_factory=dict)
    passages: dict[str, tuple[str, Passage]] = field(default_factory=dict)
    on_demand: list[tuple[str, EvidenceResult]] = field(default_factory=list)
    cited: set[str] = field(default_factory=set)


class _Reader:
    def __init__(self, db, scope: tuple[str, str], index_config_key: str):
        self.db = db
        self.scope = scope
        self.key = index_config_key
        self.tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}

    def corpus(self, corpus_id: str) -> tuple[str, ...]:
        row = None
        if "corpus_snapshots" in self.tables:
            row = self.db.execute("""SELECT document_ids FROM corpus_snapshots
                                     WHERE session_id=? AND job_id=? AND corpus_id=?""",
                                  (*self.scope, corpus_id)).fetchone()
        if row is None:
            raise ValueError("unknown corpus snapshot for this session and job")
        return tuple(sorted(json.loads(row[0])))

    def corpus_exists(self, corpus_id: str) -> bool:
        return self.db.execute("""SELECT 1 FROM corpus_snapshots WHERE session_id=? AND job_id=?
                                  AND corpus_id=?""", (*self.scope, corpus_id)).fetchone() is not None

    def document(self, document_id: str) -> _Document:
        row = self.db.execute("""SELECT outcome FROM source_documents WHERE session_id=? AND job_id=?
                                 AND document_id=?""", (*self.scope, document_id)).fetchone()
        if row is None:
            raise ValueError("a corpus document has no committed source")
        item = _Document(raw_outcome=row[0], outcome=AcquisitionOutcome.model_validate_json(row[0]))
        if item.outcome.document.id != document_id:
            raise ValueError("a committed source does not match its document identifier")
        scope = (*self.scope, document_id)
        if "engine2_strategy_profiles" in self.tables:
            saved = self.db.execute("""SELECT corpus_id, payload FROM engine2_strategy_profiles WHERE
                session_id=? AND job_id=? AND strategy='C' AND document_id=?""", scope).fetchone()
            if saved:
                item.profile_payload = saved[1]
                item.profile = StrategyStore.decode_profile(saved[1])
                profile = item.profile.profile
                source = item.outcome
                item.profile_ok = ((profile.session_id, profile.job_id, profile.document_id, profile.study_id,
                                    profile.version_id) == (*scope, source.study_id, source.acquired_version_id)
                                   and saved[0] == profile.corpus_id and self.corpus_exists(profile.corpus_id))
        if "engine2_strategy_slices" in self.tables:
            for slice_id, payload in self.db.execute("""SELECT slice_id, payload FROM engine2_strategy_slices
                    WHERE session_id=? AND job_id=? AND strategy='C' AND document_id=?""", scope):
                item.slices[slice_id] = (payload, Passage.model_validate_json(payload))
        if "passages" in self.tables:
            for passage_id, payload in self.db.execute("""SELECT passage_id, payload FROM passages
                    WHERE session_id=? AND job_id=? AND document_id=? AND config_key=?""", (*scope, self.key)):
                item.passages[passage_id] = (payload, Passage.model_validate_json(payload))
        if "document_indexes" in self.tables:
            indexed = self.db.execute("""SELECT payload FROM document_indexes WHERE session_id=? AND job_id=?
                                         AND document_id=? AND config_key=?""", (*scope, self.key)).fetchone()
            if indexed:
                item.index_payload = indexed[0]
                item.index_status = IndexStatus.model_validate_json(indexed[0])
        if "engine2_strategy_plans" in self.tables:
            rows = self.db.execute("""SELECT payload FROM engine2_strategy_plans WHERE session_id=? AND job_id=?
                AND document_id=? AND strategy IN ('on_demand', 'verification_on_demand')
                AND operation LIKE 'evidence-%:result' ORDER BY operation, strategy""", scope)
            item.on_demand = [(payload, EvidenceResult.model_validate(json.loads(payload))) for payload, in rows]
        return item


def _span(passage: Passage, kind: str, version_id: str, resolved: bool) -> CitedSpan:
    return CitedSpan(evidence_id=passage.id, kind=kind, study_id=passage.study_id, version_id=version_id,
                     document_id=passage.document_id, page=passage.page, start=passage.start, end=passage.end,
                     quote=passage.quote, representation_id=passage.representation_id,
                     region_id=passage.region_id, resolved=resolved)


def _resolve(document: _Document, citations: tuple[Passage, ...], *, slices: bool):
    """Resolve each citation against its stored record: slices first (strategy C only), then the
    pinned-key passages. Mirrors `StrategyAnalyst.citation` and `_verified_requests`."""
    source = document.outcome
    spans, codes = [], []
    for passage in citations:
        stored = document.slices.get(passage.id) if slices else None
        kind = "analysis_slice"
        if stored is None:
            stored, kind = document.passages.get(passage.id), "index_passage"
        if stored is None:
            kind = "missing_record"
        if (passage.study_id, passage.document_id) != (source.study_id, source.document.id):
            code = "scope_mismatch"
        elif stored is None:
            code = "citation_missing_record"
        else:
            hit = RetrievedPassage(passage=passage, version_id=source.acquired_version_id, rank=1, score=0)
            code = None if resolve_hit(source, hit, stored[1]) else "citation_unresolved"
        if stored is not None:
            document.cited.add(stored[0])
        spans.append(_span(passage, kind, source.acquired_version_id, code is None))
        codes.append(code)
    return tuple(spans), tuple(codes)


def _claims(document: _Document, index_config_key: str) -> tuple[ClaimRecord, ...]:
    source = document.outcome
    base = dict(study_id=source.study_id, version_id=source.acquired_version_id, document_id=source.document.id)
    claims = []
    if document.profile is not None:
        profile = document.profile.profile
        notes = () if document.profile_ok else (f"engine2_profile_version:{profile.version_id}",)
        for claim in document.profile.claims:
            spans, codes = _resolve(document, claim.citations, slices=True)
            claims.append(gate_strategy_claim(claim, **base, citations=spans, citation_codes=codes,
                                              profile_identity_ok=document.profile_ok,
                                              analysis_corpus_id=profile.corpus_id, notes=notes))
    for _, result in document.on_demand:
        spans, codes = _resolve(document, result.citations, slices=False)
        notes = (() if result.version_id == source.acquired_version_id
                 else (f"engine2_result_version:{result.version_id}",))
        claims.append(gate_on_demand(result, **base, citations=spans, citation_codes=codes,
                                     pinned_key=index_config_key, notes=notes))
    return tuple(sorted(claims, key=lambda item: item.claim_id))


def _observations(repo: AcquisitionRepository, paper: PreliminaryPaper | None,
                  diagnostics: set[str]) -> tuple[ScreeningObservation, ...]:
    """Abstract screening statements whose spans resolve against the discovery abstract. They are
    observations only and never factual. An unresolved span is dropped with a diagnostic."""
    if paper is None:
        return ()
    found = []
    for name, observation in paper.fields.items():
        if observation is None:
            continue
        span = observation.evidence
        if not resolve_abstract_span(repo, paper.study_id, span):
            diagnostics.add(f"abstract_span_unresolved:{paper.study_id}:{name}")
            continue
        evidence_id = stable_key("abstract-span", paper.study_id, span.version_id, span.abstract_sha256,
                                 span.start, span.end)
        found.append(ScreeningObservation(
            study_id=paper.study_id, version_id=span.version_id, field=name, value=observation.value,
            span=CitedSpan(evidence_id=evidence_id, kind="abstract_span", study_id=paper.study_id,
                           version_id=span.version_id, start=span.start, end=span.end, quote=span.quote,
                           resolved=True)))
    return tuple(sorted(found, key=lambda item: item.field))


def _version(version_id: str, roles: tuple[str, ...], *, record: Record | None, document: _Document,
             paper: PreliminaryPaper | None, handoff: PaperHandoff | None,
             not_selected: bool = False) -> VersionInput:
    source = document.outcome
    if record is not None:
        values = dict(kind=version_kind(record), peer_reviewed=record.peer_reviewed, title=record.title)
    elif version_id == source.acquired_version_id:
        values = dict(kind=source.paper_version.kind, peer_reviewed=source.paper_version.peer_reviewed)
    else:
        values = dict(kind="unknown")
    if "acquired" in roles:
        status = document.index_status
        values |= dict(document_id=source.document.id, availability=source.document.availability,
                       parsing=source.document.parsing, source_reason=source.failure_reason,
                       index_status=status.status if status is not None else None)
        if document.profile is not None and document.profile_ok:
            profile = document.profile.profile
            values |= dict(profile_status=profile.status, evidence_source=profile.evidence_source,
                           field_states={name: item.evidence for name, item in profile.fields.items()
                                         if item.evidence is not None},
                           extractions={name: item.extraction for name, item in profile.fields.items()})
    if "scored" in roles:
        if paper is not None:
            values |= dict(screening_status=paper.status, screening_states=dict(paper.field_evidence))
        elif not_selected:
            # Decision-first DF-01: screening ran, but this study was outside the screened subset.
            values["screening_status"] = "not_selected"
        if handoff is not None and handoff.version_id == version_id:
            values["handoff"] = handoff
    return VersionInput(version_id=version_id, roles=tuple(sorted(roles)), **values)


def ambiguous_partners(discovery) -> dict[str, tuple[str, ...]]:
    """Engine 1 records ambiguous matches as pairs of *version* identities (`core:...`,
    `arxiv:...`); older fixtures use study IDs. Map both to shortlisted study IDs. A partner that is
    not on the shortlist, or a pair inside one study, is dropped."""
    owner = {study.id: study.id for study in discovery.selected}
    for study in discovery.selected:
        for record in study.versions:
            owner.setdefault(record.version_id, study.id)
    partners: dict[str, set[str]] = {}
    for left, right in discovery.ambiguous_matches:
        a, b = owner.get(left), owner.get(right)
        if a and b and a != b:
            partners.setdefault(a, set()).add(b)
            partners.setdefault(b, set()).add(a)
    return {study: tuple(sorted(items)) for study, items in partners.items()}


def load_comparison_input(repo: AcquisitionRepository, *, corpus_id: str,
                          index_config_key: str) -> ComparisonInput:
    """Read saved Engine 2 records for one corpus snapshot.
    Never dispatches and never writes rows. The caller holds worker_slot(repo.jobs.path)."""
    job = repo.jobs.view(repo.ids)
    if job is None or job.status != "completed" or job.discovery is None:
        raise ValueError("Engine 3 requires a completed discovery job")
    discovery = job.discovery
    screening = load_preliminary_profiles(repo)
    handoffs = {paper.study_id: paper for paper in load_paper_handoff(repo, index_config_key=index_config_key).papers}
    with repo.jobs.connect() as db:
        db.execute("BEGIN")
        reader = _Reader(db, repo.scope, index_config_key)
        document_ids = reader.corpus(corpus_id)
        documents = {document_id: reader.document(document_id) for document_id in document_ids}
    # EV-L: titles, records and scored versions also come from critic studies (job_studies). The
    # digest's `outside` list and `discovery_sha` stay shortlist-only (F7), so the digest of a corpus
    # without critic documents is unchanged.
    shortlist = {study.id: study for study in discovery.selected}
    selected = {study.id: study for study in job_studies(repo)}
    scored_papers = {(paper.study_id, paper.version_id): paper for paper in screening.papers} if screening else {}
    not_selected = set(screening.unscreened_study_ids) if screening else set()
    partners = ambiguous_partners(discovery)
    diagnostics: set[str] = set()
    studies, parts, corpus_studies = [], [], set()
    for document_id in document_ids:
        document = documents[document_id]
        source = document.outcome
        study_id = source.study_id
        if study_id in corpus_studies:
            raise ValueError("a study has more than one corpus document")
        corpus_studies.add(study_id)
        study = selected.get(study_id)
        if study is None:
            diagnostics.add(f"title_unavailable:{study_id}")
        if document.profile is not None and not document.profile_ok:
            diagnostics.add(f"profile_identity_mismatch:{study_id}")
        status = document.index_status
        if status is not None and (status.session_id, status.job_id, status.document_id, status.study_id,
                                   status.version_id, status.config_key) != (
                *repo.scope, document_id, study_id, source.acquired_version_id, index_config_key):
            diagnostics.add(f"index_status_identity_mismatch:{study_id}")
            document.index_status = None
        scored_id = study.scored_version_id if study else source.scored_version_id
        acquired_id = source.acquired_version_id
        records = {record.version_id: record for record in study.versions} if study else {}
        paper = scored_papers.get((study_id, scored_id))
        handoff = handoffs.get(study_id)
        claims = _claims(document, index_config_key)
        roles = {scored_id: ["scored"]}
        roles.setdefault(acquired_id, []).append("acquired")
        versions = tuple(_version(version_id, tuple(names), record=records.get(version_id), document=document,
                                  paper=paper, handoff=handoff, not_selected=study_id in not_selected)
                         for version_id, names in sorted(roles.items()))
        studies.append(StudyInput(study_id=study_id, versions=versions, ambiguous_with=partners.get(study_id, ()),
                                  claims=claims, observations=_observations(repo, paper, diagnostics)))
        parts.append(_digest([document.raw_outcome, document.profile_payload or "absent",
                              sorted(_hash_text(payload) for payload, _ in document.on_demand),
                              document.index_payload or "absent",
                              sorted(_hash_text(payload) for payload in document.cited)]))
    outside = sorted(set(shortlist) - corpus_studies)
    diagnostics.update(f"shortlisted_outside_corpus:{study_id}" for study_id in outside)
    screening_sha = _digest(sorted((paper.model_dump(mode="json") for key, paper in scored_papers.items()
                                    if key[0] in corpus_studies), key=lambda item: item["study_id"]))
    discovery_sha = _digest({
        "selected": [selected[item].model_dump(mode="json") for item in sorted(corpus_studies & set(selected))],
        "ambiguous": sorted(list(pair) for pair in discovery.ambiguous_matches if corpus_studies & set(pair)),
        "outside": outside})
    handoff_sha = _digest([handoffs[item].model_dump(mode="json") for item in sorted(corpus_studies & set(handoffs))])
    input_digest = stable_key(ADAPTER_REVISION, index_config_key, corpus_id, *document_ids, *parts,
                              screening_sha, discovery_sha, handoff_sha)
    return ComparisonInput(session_id=repo.scope[0], job_id=repo.scope[1], corpus_id=corpus_id,
                           document_ids=document_ids, index_config_key=index_config_key,
                           studies=tuple(sorted(studies, key=lambda item: item.study_id)),
                           input_digest=input_digest, diagnostics=tuple(sorted(diagnostics)))
