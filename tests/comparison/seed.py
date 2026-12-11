"""Seed Engine 2-shaped SQLite fixtures from the frozen Engine 3 scenarios.

Every row is written through Engine 2's own write paths, so a change to Engine 2's tables or
payloads breaks these fixtures immediately (final plan §13):

- discovery: `JobRepository.submit`/`claim` and the discovery `Journal.publish`;
- sources and corpus snapshots: `AcquisitionRepository.admit`/`commit`;
- index rows: `PassageIndex.index`, with the chunker replaced so it returns the scenario's exact
  passages (the embedder and vector collection are inert stand-ins);
- strategy C profiles and slices, on-demand results and screening: `StrategyStore`.

Two mechanical mappings make the frozen records storable without changing them:

- Engine 2 derives a version ID as `<source>:<work_id>` (`discovery/contracts.py`), so a dataset
  version `v` is stored as the discovery record `openalex:v`. Use `engine2_version` to map
  expected outputs the same way.
- An index configuration key is a hash of a `ChunkConfig`, so a dataset label such as
  `pinned-key` is stored under `index_key(label)`.

Every quoted passage is checked against its document text before anything is written.
"""

import json
from dataclasses import dataclass
from hashlib import sha256
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from research_gap.acquisition.contracts import AcquisitionOutcome
from research_gap.acquisition.repository import AcquisitionRepository, stable_key
from research_gap.contracts import Extraction, Passage, PaperVersion, ProviderReference, SourceDocument
from research_gap.discovery.contracts import DiscoveryRequest, DiscoveryResult, RankedStudy, Record
from research_gap.discovery.repository import Journal
from research_gap.jobs.contracts import JobIds, SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.rag.contracts import ChunkConfig
from research_gap.rag.store import PassageIndex
from research_gap.understanding.claim_support import ClauseSpan, ClauseSupport
from research_gap.understanding.contracts import (FIELDS, CheckedField, FieldEvidence, PaperProfile,
                                                  checked_evidence_level)
from research_gap.understanding.on_demand import EvidenceResult
from research_gap.understanding.preliminary import (AbstractSpan, PreliminaryObservation, PreliminaryPaper,
                                                    PreliminaryRun)
from research_gap.understanding.strategy_contracts import (CheckedClaim, ProposedClaim, Qualifier,
                                                           StrategyProfile, StrategySettings, StrategyUsage)
from research_gap.understanding.strategy_store import StrategyStore

DATASETS = Path(__file__).resolve().parents[2] / "evaluation" / "datasets"
PINNED = "pinned-key"
SEED_CONFIGURATION = "engine3-seed-v1"
DEFAULT_FIELD = {"extraction": "insufficient_evidence", "field_state": "source_limited",
                 "evidence_level": "none", "reason": "outside_scenario_scope"}


def load_dataset(name: str) -> dict:
    return json.loads((DATASETS / f"{name}.json").read_text(encoding="utf-8"))


def scenario(scenario_id: str) -> dict:
    return next(item for item in load_dataset("engine3-scenarios-v1")["scenarios"] if item["id"] == scenario_id)


def engine2_version(version_id: str) -> str:
    return f"openalex:{version_id}"


def chunk_config(label: str) -> ChunkConfig:
    return ChunkConfig(embedding_identity=f"engine3-seed:{label}")


def index_key(label: str = PINNED) -> str:
    return chunk_config(label).key


@dataclass(frozen=True)
class SeededJob:
    database: Path
    jobs: JobRepository
    ids: JobIds
    corpus_id: str
    index_config_key: str

    def repository(self) -> AcquisitionRepository:
        return AcquisitionRepository(self.jobs, self.ids)


class _Embedder:
    def __init__(self, identity: str):
        self.identity = identity

    def encode_passages(self, texts, *, max_content_tokens=None):
        return [[1.0, 0.0] for _ in texts]


class _Collection:
    def upsert(self, **_):
        return None


def _study_shape(study: dict) -> dict:
    """Bring both scenario study shapes to one: an optional single acquired version and its profile."""
    records = [{key: item.get(key) for key in ("version_id", "kind", "peer_reviewed", "abstract")}
               for item in study["versions"]]
    acquired = study.get("acquired")
    documents = [item for item in study["versions"] if "acquired" in item.get("roles", ())]
    if documents:
        if acquired is not None or len(documents) > 1:
            raise ValueError("Engine 2 stores one source per study; use the direct loader")
        acquired = {"version_id": documents[0]["version_id"], **documents[0]["document"]}
    profile = study.get("profile")
    profiles = study.get("profiles") or []
    if profiles:
        if profile is not None or acquired is None or any(
                item["version_id"] != acquired["version_id"] for item in profiles) or len(profiles) > 1:
            raise ValueError("Engine 2 stores one strategy C profile, for the acquired version")
        profile = profiles[0]
    if acquired is None and (profile or study.get("claims") or study.get("on_demand")):
        raise ValueError("records without an acquired source cannot be stored")
    return {**study, "records": records, "acquired": acquired, "profile": profile}


def _source_text(acquired: dict, page: int | None) -> str:
    if page is None:
        return acquired.get("abstract") or ""
    pages = acquired.get("pages") or []
    return pages[page - 1] if 1 <= page <= len(pages) else ""


def _passage(study: dict, item: dict, *, check: bool = True) -> Passage:
    quote = item["quote"]
    passage = Passage(id=item["id"], study_id=study["study_id"], document_id=item["document_id"],
                      page=item["page"], start=item["start"], end=item["start"] + len(quote), quote=quote)
    if check and _source_text(study["acquired"], passage.page)[passage.start:passage.end] != quote:
        raise ValueError(f"passage {passage.id} does not match its document text")
    return passage


def _citations(study: dict, claim_id: str, ids: list[str]) -> tuple[Passage, ...]:
    stored = {item["id"]: item for item in study.get("passages", [])}
    unstored = {item["id"]: item for item in study.get("unstored_citations", [])}
    tampered = {(item["claim_id"], item["stored_id"]): item["as_cited"] for item in study.get("tampered_citations", [])}
    found = []
    for identifier in ids:
        if (claim_id, identifier) in tampered:
            original = stored[identifier]
            changed = {**original, **tampered[(claim_id, identifier)]}
            passage = _passage(study, changed, check=False)
            if passage == _passage(study, original):
                raise ValueError("a tampered citation must differ from its stored record")
        elif identifier in stored:
            passage = _passage(study, stored[identifier])
        else:
            passage = _passage(study, unstored[identifier])
        found.append(passage)
    return tuple(found)


def _clauses(raw: list | None) -> tuple[ClauseSupport, ...]:
    return tuple(ClauseSupport(claim=clause, spans=tuple(
        ClauseSpan(passage_id=passage_id, quote=quote, qualifier=qualifier) for passage_id, quote, qualifier in spans))
        for clause, spans in raw or ())


def _checked_claim(study: dict, claim: dict) -> CheckedClaim:
    citations = _citations(study, claim["claim_id"], claim["citations"])
    assertion = ProposedClaim(subject=claim["subject"], attribute=claim["attribute"], value=claim["value"],
                              qualifiers=tuple(Qualifier(name=name, value=value) for name, value in claim["qualifiers"]),
                              polarity=claim["polarity"], evidence_ids=tuple(claim["citations"]))
    return CheckedClaim(id=claim["claim_id"], field=claim["field"], assertion=assertion, verdict=claim["verdict"],
                        citations=citations, origins=("engine3_seed",), observations=(),
                        possible_conflicts=tuple(claim["possible_conflicts"]),
                        clause_support=_clauses(claim.get("clause_support")))


def _profile(ids: JobIds, study: dict, outcome: AcquisitionOutcome, corpus_id: str,
             claims: dict[str, dict]) -> PaperProfile:
    spec = study["profile"]
    fields = {}
    for name in FIELDS:
        item = spec["fields"].get(name, DEFAULT_FIELD)
        status = item["extraction"]
        if status in {"supported", "explicit_negative"}:
            # Engine 2 matches a profile field to its verified claim on (field, value).
            claim = claims[item["claim_id"]]
            if claim["field"] != name:
                raise ValueError("a profile field names a claim from another field")
            extraction = Extraction(study_id=study["study_id"], field=name, status=status, value=claim["value"],
                                    evidence_ids=tuple(claim["citations"]),
                                    examined_passage_ids=tuple(claim["citations"]))
        else:
            extraction = Extraction(study_id=study["study_id"], field=name, status=status,
                                    examined_passage_ids=tuple(item.get("examined", ())))
        evidence = FieldEvidence(status=item["field_state"], evidence_level=item["evidence_level"],
                                 reason=item.get("reason"), support_verdict=item.get("support_verdict"))
        fields[name] = CheckedField(extraction=extraction, evidence=evidence)
    document = outcome.document
    verified = any(item.evidence.evidence_level == "verified" for item in fields.values())
    return PaperProfile(
        session_id=ids.session_id, job_id=ids.job_id, study_id=study["study_id"],
        version_id=engine2_version(spec["version_id"]), document_id=document.id, corpus_id=corpus_id,
        model=SEED_CONFIGURATION, support_checker=SEED_CONFIGURATION, configuration=SEED_CONFIGURATION,
        availability=document.availability, parsing=document.parsing, evidence_source=spec["evidence_source"],
        evidence_level=checked_evidence_level(spec["evidence_source"], verified), status=spec["status"],
        fields=fields, unevaluated_pages=tuple(spec.get("unevaluated_pages", ())))


def _record(study: dict, item: dict) -> Record:
    kind = item.get("kind")
    return Record(source="openalex", work_id=item["version_id"], title=study.get("title"),
                  abstract=item.get("abstract"), kind=None if kind in {None, "unknown"} else kind,
                  peer_reviewed=item.get("peer_reviewed"))


def _outcome(ids: JobIds, study: dict) -> AcquisitionOutcome:
    acquired = study["acquired"]
    if acquired["parsing"] == "partial":
        raise ValueError("partial parsing needs a coverage representation; use the direct loader")
    record = next(item for item in study["records"] if item["version_id"] == acquired["version_id"])
    version = engine2_version(acquired["version_id"])
    kind = record.get("kind") or "unknown"
    return AcquisitionOutcome(
        session_id=ids.session_id, job_id=ids.job_id, study_id=study["study_id"],
        scored_version_id=engine2_version(study["scored_version_id"]), acquired_version_id=version,
        failure_reason=acquired.get("source_reason"),
        paper_version=PaperVersion(id=version, study_id=study["study_id"], kind=kind,
                                   peer_reviewed=record.get("peer_reviewed"),
                                   providers=(ProviderReference(provider="openalex", work_id=acquired["version_id"]),)),
        document=SourceDocument(id=acquired["document_id"], session_id=ids.session_id, version_id=version,
                                availability=acquired["availability"], parsing=acquired["parsing"],
                                pages=tuple(acquired.get("pages") or ()), abstract=acquired.get("abstract")))


def _screening(ids: JobIds, studies: list[dict]) -> PreliminaryRun | None:
    papers = []
    for study in studies:
        spec = study.get("screening")
        if not spec:
            continue
        record = next(item for item in study["records"] if item["version_id"] == spec["version_id"])
        abstract = record.get("abstract") or ""
        fields, evidence, reason = dict.fromkeys(FIELDS), {}, None
        for name in FIELDS:
            item = spec["fields"][name]
            if item["status"] == "stated":
                span = item["span"]
                end = span["start"] + len(span["quote"])
                if abstract[span["start"]:end] != span["quote"]:
                    raise ValueError("a screening span does not match the scored abstract")
                fields[name] = PreliminaryObservation(value=item["value"], evidence=AbstractSpan(
                    version_id=engine2_version(spec["version_id"]),
                    abstract_sha256=sha256(abstract.encode()).hexdigest(),
                    start=span["start"], end=end, quote=span["quote"]))
                evidence[name] = FieldEvidence(status="stated", evidence_level="abstract")
            elif item["status"] == "not_stated_in_abstract":
                evidence[name] = FieldEvidence(status="not_stated_in_abstract", evidence_level="abstract",
                                               reason="no_observation_in_examined_abstract")
            else:
                reason = item["reason"]
                evidence[name] = FieldEvidence(status=item["status"], evidence_level="none", reason=reason)
        screened = spec["status"] == "screened"
        papers.append(PreliminaryPaper(study_id=study["study_id"], version_id=engine2_version(spec["version_id"]),
                                       title=study.get("title"), evidence_level="abstract" if screened else "none",
                                       status=spec["status"], reason=reason, fields=fields, field_evidence=evidence))
    if not papers:
        return None
    usage = StrategyUsage(calls=0, input_tokens=0, output_tokens=0, cached_input_tokens=0, reasoning_tokens=0,
                          charged_tokens=0, charged_input_tokens=0, charged_output_tokens=0, unresolved_calls=0,
                          inference_seconds=0, elapsed_seconds=0)
    return PreliminaryRun(session_id=ids.session_id, job_id=ids.job_id, model=SEED_CONFIGURATION, papers=tuple(papers),
                          usage=usage, evidence_level="abstract" if any(p.status == "screened" for p in papers) else "none")


def _index(repo: AcquisitionRepository, study: dict, outcome: AcquisitionOutcome) -> None:
    index = study.get("index") or {}
    labels = {item["config_key"] for item in study.get("passages", []) if item["kind"] == "index_passage"}
    labels |= {index["config_key"]} if index else set()
    for label in sorted(labels):
        passages = tuple(_passage(study, item) for item in study.get("passages", [])
                         if item["kind"] == "index_passage" and item["config_key"] == label)
        state = index["status"] if index and index["config_key"] == label else "indexed"
        if (state == "indexed") != bool(passages):
            raise ValueError("an indexed document needs passages, and only an indexed document has them")

        def chunk(*_, state=state, passages=passages):
            if state == "failed":
                raise RuntimeError("seeded index failure")
            return passages

        config = chunk_config(label)
        with patch("research_gap.rag.store.chunk_document", chunk):
            status = PassageIndex(repo, config, _Embedder(config.embedding_identity), _Collection()).index(outcome)
        if status.status != state:
            raise ValueError("the seeded index status differs from the scenario")


def _save_on_demand(store: StrategyStore, study: dict, document_id: str, item: dict) -> None:
    result = EvidenceResult(
        study_id=study["study_id"], version_id=engine2_version(item["version_id"]),
        request_id=item["request_id"], status=item["status"], claim=item.get("claim"),
        citations=_citations(study, item["request_id"], item.get("citations", [])),
        reason=item.get("reason"), verdict=item.get("verdict"),
        uncovered_parts=tuple(item.get("uncovered_parts", ())), field=item["field"],
        index_config_key=index_key(item["index_config_key"]),
        clause_support=_clauses(item.get("clause_support")))
    store.plan(document_id, f"evidence-{item['request_id']}:result", result.model_dump(mode="json"))


def add_on_demand_result(job: SeededJob, study: dict, item: dict) -> None:
    """Save one more on-demand result into an existing seeded job, as a later Engine 2 `evidence`
    run would. `study` is the scenario's study record; `item` has the scenario's on-demand shape."""
    study = _study_shape(study)
    outcome = _outcome(job.ids, study)
    store = StrategyStore(job.repository(), "on_demand", SEED_CONFIGURATION, StrategySettings())
    _save_on_demand(store, study, outcome.document.id, item)


def seed_scenario(database: Path, spec: dict, *, idea: str = "engine3 seeded scenario") -> SeededJob:
    """Write one scenario's studies into a fresh Engine 2 database and return the corpus to compare."""
    if "engine2_seed" not in spec["loaders"]:
        raise ValueError("this scenario is not Engine 2-shaped")
    studies = [_study_shape(item) for item in spec["studies"]]
    jobs = JobRepository(database)
    jobs.initialize()
    ids = jobs.submit(SubmitResearch(idea=idea))
    jobs.claim()
    journal = Journal(jobs, ids, DiscoveryRequest(session=jobs.session(ids), job_id=ids.job_id))
    pairs = sorted({tuple(sorted((item["study_id"], other))) for item in studies
                    for other in item.get("ambiguous_with", ())})
    selected = tuple(RankedStudy(id=item["study_id"], versions=tuple(_record(item, record) for record in item["records"]),
                                 scored_version_id=engine2_version(item["scored_version_id"]), rank=rank, score=1.0,
                                 fields=("title",))
                     for rank, item in enumerate(studies, 1))
    journal.publish(DiscoveryResult(**ids.model_dump(), idea=idea, coverage={}, status="complete",
                                    selected=selected, ambiguous_matches=tuple(pairs), shortfall=0,
                                    stop_reason="engine3_seed", ranker=SEED_CONFIGURATION, model=SEED_CONFIGURATION,
                                    provider_calls=0, model_calls=0, model_tokens=0, unresolved_calls=0,
                                    elapsed_seconds=0))
    repo = AcquisitionRepository(jobs, ids)
    outcomes = {}
    for study in studies:
        if study["acquired"] is None:
            continue
        repo.admit(study["study_id"], SEED_CONFIGURATION, 45)
        outcomes[study["study_id"]] = _outcome(ids, study)
        repo.commit(outcomes[study["study_id"]])
    if not outcomes:
        raise ValueError("a seeded scenario needs at least one source document")
    corpus_id = stable_key(*repo.scope, *sorted(item.document.id for item in outcomes.values()))
    settings = StrategySettings()
    strategy = StrategyStore(repo, "C", SEED_CONFIGURATION, settings)
    on_demand = StrategyStore(repo, "on_demand", SEED_CONFIGURATION, settings)
    for study in studies:
        outcome = outcomes.get(study["study_id"])
        if outcome is None:
            continue
        _index(repo, study, outcome)
        slices = tuple(_passage(study, item) for item in study.get("passages", []) if item["kind"] == "analysis_slice")
        for document_id in sorted({item.document_id for item in slices}):
            strategy.save_slices(document_id, tuple(item for item in slices if item.document_id == document_id))
        claims = {item["claim_id"]: item for item in study.get("claims", [])}
        if any(item["source"] != "strategy_C" or item["version_id"] != study["acquired"]["version_id"]
               for item in claims.values()):
            raise ValueError("Engine 2 stores strategy C claims only in the acquired version's profile")
        if study["profile"] is not None:
            profile = _profile(ids, study, outcome, corpus_id, claims)
            strategy.save_profile(StrategyProfile(
                strategy="C", profile=profile, claims=tuple(_checked_claim(study, item) for item in claims.values()),
                planned_source_slices=tuple(item.id for item in slices),
                examined_source_slices=tuple(item.id for item in slices), unexamined_source_slices=(),
                diagnostics=()))
        elif claims:
            raise ValueError("strategy C claims need their profile")
        for item in study.get("on_demand", []):
            _save_on_demand(on_demand, study, outcome.document.id, item)
    run = _screening(ids, studies)
    if run is not None:
        screening = StrategyStore(repo, "screening_v2", SEED_CONFIGURATION, settings)
        screening.plan("@screening", "result", run.model_dump(mode="json"))
    return SeededJob(database=database, jobs=jobs, ids=ids, corpus_id=corpus_id, index_config_key=index_key())


_SEEDED: dict | None = None
_SEEDED_DIRECTORY: TemporaryDirectory | None = None


def seeded_inputs() -> dict:
    """Every Engine 2-shaped scenario, seeded once per test process and read back by the real
    adapter: `{scenario_id: (spec, ComparisonInput)}`. The loaded inputs are immutable."""
    global _SEEDED, _SEEDED_DIRECTORY
    if _SEEDED is None:
        from research_gap.comparison.engine2_adapter import load_comparison_input

        _SEEDED_DIRECTORY = TemporaryDirectory(ignore_cleanup_errors=True)
        seeded = {}
        for spec in load_dataset("engine3-scenarios-v1")["scenarios"]:
            if "engine2_seed" in spec["loaders"]:
                job = seed_scenario(Path(_SEEDED_DIRECTORY.name) / f"{spec['id']}.sqlite", spec)
                seeded[spec["id"]] = (spec, load_comparison_input(
                    job.repository(), corpus_id=job.corpus_id, index_config_key=job.index_config_key))
        _SEEDED = seeded
    return _SEEDED


def direct_strategy_claims(spec: dict):
    """Gate a scenario's strategy C claims without Engine 2 storage, for scenarios Engine 2 cannot
    hold. Only plain citations are supported: each must be a stored passage whose quote matches
    its version's document text. Tampered or unstored citations, and on-demand results, belong
    to the RC-T07 direct loader, so they raise here instead of being approximated."""
    from research_gap.comparison.claim_gate import gate_strategy_claim
    from research_gap.comparison.contracts import CitedSpan

    claims = {}
    for study in spec["studies"]:
        if study.get("tampered_citations") or study.get("unstored_citations") or study.get("on_demand"):
            raise NotImplementedError("needs the RC-T07 direct loader")
        documents = {item["document"]["document_id"]: (item["version_id"], item["document"])
                     for item in study["versions"] if "document" in item}
        if study.get("acquired"):
            acquired = study["acquired"]
            documents[acquired["document_id"]] = (acquired["version_id"], acquired)
        passages = {item["id"]: item for item in study.get("passages", [])}
        for claim in study.get("claims", []):
            if claim["source"] != "strategy_C":
                raise NotImplementedError("needs the RC-T07 direct loader")
            spans = []
            for identifier in claim["citations"]:
                item = passages[identifier]
                version_id, document = documents[item["document_id"]]
                if version_id != claim["version_id"]:
                    raise ValueError(f"{identifier} belongs to another version")
                passage = _passage({**study, "acquired": document}, item)
                spans.append(CitedSpan(evidence_id=passage.id, kind=item["kind"], study_id=study["study_id"],
                                       version_id=version_id, document_id=passage.document_id, page=passage.page,
                                       start=passage.start, end=passage.end, quote=passage.quote, resolved=True))
            document_id = passages[claim["citations"][0]]["document_id"] if claim["citations"] else None
            claims[claim["claim_id"]] = gate_strategy_claim(
                _checked_claim({**study, "acquired": documents[document_id][1]} if document_id else study, claim),
                study_id=study["study_id"], version_id=claim["version_id"], document_id=document_id or "none",
                citations=tuple(spans), citation_codes=(None,) * len(spans), profile_identity_ok=True,
                analysis_corpus_id="direct")
    return claims
