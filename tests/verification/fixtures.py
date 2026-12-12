"""Load `engine5-critic-v1` into a real job database (EV-T02).

The starting studies are written through the same write paths as `tests/comparison/seed.py`
(discovery `Journal.publish`, `AcquisitionRepository.admit`/`commit`, `StrategyStore` profiles and
screening), but with full discovery records (authors, DOI, arXiv ID, date, language) so that study
identity (EV-K) can be tested. The Engine 3 snapshot of the starting corpus is built by the real
engine, and the five candidate gaps cite evidence IDs resolved from that snapshot, so they are valid
Engine 4 output for Engine 5. The fast-path `DecisionResult` and `GapDiscoveryResult` are stored where
the fast path stores them.
"""

import json
from dataclasses import dataclass
from datetime import date
from functools import lru_cache
from pathlib import Path

from research_gap.acquisition.repository import AcquisitionRepository, stable_key
from research_gap.comparison.engine import ComparisonEngine
from research_gap.comparison.engine2_adapter import load_comparison_input
from research_gap.contracts import CandidateRevision
from research_gap.discovery.contracts import DiscoveryRequest, DiscoveryResult, RankedStudy, Record
from research_gap.discovery.repository import Journal
from research_gap.gaps.brief import build_brief
from research_gap.gaps.contracts import CandidateGapBundle, DecisionResult, GapDiscoveryResult, GapMetadata, GapSignal
from research_gap.jobs.contracts import JobIds, SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.jobs.worker import worker_slot
from research_gap.understanding.strategy_contracts import StrategyProfile, StrategySettings
from research_gap.understanding.strategy_store import StrategyStore

from comparison.seed import (SEED_CONFIGURATION, _checked_claim, _index, _outcome, _passage, _profile, _screening,
                             _study_shape, engine2_version, index_key)

DATASET = Path(__file__).resolve().parents[2] / "evaluation" / "datasets" / "engine5-critic-v1.json"
FIXTURE_MODEL = "engine5-fixture"
FIXTURE_CONFIGURATION = "engine5-fixture-v1"


@lru_cache(maxsize=1)
def _raw() -> str:
    return DATASET.read_text(encoding="utf-8")


def load() -> dict:
    return json.loads(_raw())


def scenario(name: str) -> dict:
    return next(item for item in load()["scenarios"] if item["id"] == name)


def script(name: str) -> dict:
    """A scenario's critic script; a scenario may name another scenario's script."""
    item = scenario(name)["script"]
    return scenario(item)["script"] if isinstance(item, str) else item


# --- records -------------------------------------------------------------------------------------------

def starting_record(study: dict) -> Record:
    version = study["versions"][0]
    return Record(source="openalex", work_id=version["version_id"], title=study["title"],
                  abstract=version.get("abstract"), authors=tuple(version.get("authors", ())),
                  doi=version.get("doi"), arxiv_id=version.get("arxiv_id"), published=version.get("published"),
                  language=version.get("language"), kind=version.get("kind"),
                  peer_reviewed=version.get("peer_reviewed"))


def pool_record(label: str) -> Record:
    item = next(entry for entry in load()["pool"]["studies"] if entry["label"] == label)
    return Record.model_validate(item["record"])


def copy_record(name: str) -> Record:
    return Record.model_validate(load()["pool"]["copies"][name]["record"])


def bulk_records() -> tuple[Record, ...]:
    spec = load()["pool"]["bulk"]
    records = []
    for number in range(1, spec["count"] + 1):
        records.append(Record(
            source=spec["source"], work_id=spec["work_id"].format(n=number), title=spec["title"].format(n=number),
            abstract=spec["abstract"].format(n=number), authors=tuple(a.format(n=number) for a in spec["authors"]),
            doi=spec["doi"].format(n=number), published=spec["published"], language=spec["language"],
            kind="journal-article"))
    return tuple(records)


def records_for(label: str) -> tuple[Record, ...]:
    if label == "BULK":
        return bulk_records()
    if label in load()["pool"]["copies"]:
        return (copy_record(label),)
    return (pool_record(label),)


def pool_pages(scenario_name: str) -> dict[str, dict[str, tuple[Record, ...]]]:
    """Query terms -> source -> records, with the scenario's overlay applied."""
    data = load()
    pages = {terms: dict(by_source) for terms, by_source in data["pool"]["pages"].items()}
    for terms, by_source in scenario(scenario_name).get("pool_overlay", {}).items():
        merged = pages.setdefault(terms, {})
        for source, labels in by_source.items():
            merged[source] = [*merged.get(source, []), *labels]
    return {terms: {source: tuple(record for label in labels for record in records_for(label))
                    for source, labels in by_source.items()}
            for terms, by_source in pages.items()}


# --- the seeded job ----------------------------------------------------------------------------------

@dataclass
class E5Job:
    database: Path
    jobs: JobRepository
    ids: JobIds
    repo: AcquisitionRepository
    idea: str
    corpus_id: str
    index_config_key: str
    snapshot: object
    data: object
    decision: DecisionResult
    gaps: GapDiscoveryResult
    labels: dict[str, str]        # study label -> study ID
    revisions: dict[str, CandidateRevision]   # gap label -> first revision


def resolve_ref(brief, labels: dict[str, str], ref: dict):
    """The brief entry a scripted evidence reference names (study, field, quote, optional tier)."""
    matches = [item for item in brief.evidence
               if item.study_id == labels[ref["study"]] and item.field == ref["field"]
               and any(ref["quote_contains"] in quote for quote in item.quotes)
               and ("tier" not in ref or item.tier == ref["tier"])]
    if len(matches) != 1:
        raise LookupError(f"evidence reference matches {len(matches)} entries: {ref}")
    return matches[0]


def seed_job(directory: Path, *, padding: int | None = None, scenario_name: str | None = None) -> E5Job:
    data = load()
    if padding is None:
        padding = scenario(scenario_name).get("padding_attempts", 0) if scenario_name else 0
    session = data["session"]
    jobs = JobRepository(directory / "jobs.sqlite3")
    jobs.initialize()
    ids = jobs.submit(SubmitResearch(idea=session["idea"], date_from=date.fromisoformat(session["date_from"]),
                                     language=session["language"]))
    jobs.claim()
    journal = Journal(jobs, ids, DiscoveryRequest(session=jobs.session(ids), job_id=ids.job_id))
    raw = data["starting"]["studies"]
    studies = [_study_shape({key: value for key, value in item.items() if key != "label"}) for item in raw]
    selected = tuple(RankedStudy(id=item["study_id"], versions=(starting_record(item),),
                                 scored_version_id=engine2_version(item["scored_version_id"]), rank=rank,
                                 score=1.0 - rank / 100, fields=("title", "abstract"))
                     for rank, item in enumerate(raw, 1))
    journal.publish(DiscoveryResult(**ids.model_dump(), idea=session["idea"], date_from=session["date_from"],
                                    language=session["language"], coverage={}, status="complete", selected=selected,
                                    shortfall=0, stop_reason="engine5_seed", ranker=FIXTURE_MODEL,
                                    model=FIXTURE_MODEL, provider_calls=0, model_calls=0, model_tokens=0,
                                    unresolved_calls=0, elapsed_seconds=0))
    repo = AcquisitionRepository(jobs, ids)
    outcomes = {}
    for study in studies:
        repo.admit(study["study_id"], SEED_CONFIGURATION, 45)
        outcomes[study["study_id"]] = _outcome(ids, study)
        repo.commit(outcomes[study["study_id"]])
    for number in range(padding):   # studies attempted by the fast path whose acquisition failed
        repo.admit(f"e5-padding-{number:02d}", SEED_CONFIGURATION, 45)
    corpus_id = stable_key(*repo.scope, *sorted(item.document.id for item in outcomes.values()))
    settings = StrategySettings()
    strategy = StrategyStore(repo, "C", SEED_CONFIGURATION, settings)
    for study in studies:
        outcome = outcomes[study["study_id"]]
        _index(repo, study, outcome)
        slices = tuple(_passage(study, item) for item in study.get("passages", []) if item["kind"] == "analysis_slice")
        for document_id in sorted({item.document_id for item in slices}):
            strategy.save_slices(document_id, tuple(item for item in slices if item.document_id == document_id))
        claims = {item["claim_id"]: item for item in study.get("claims", [])}
        if study["profile"] is not None:
            profile = _profile(ids, study, outcome, corpus_id, claims)
            strategy.save_profile(StrategyProfile(
                strategy="C", profile=profile, claims=tuple(_checked_claim(study, item) for item in claims.values()),
                planned_source_slices=tuple(item.id for item in slices),
                examined_source_slices=tuple(item.id for item in slices), unexamined_source_slices=(),
                diagnostics=()))
    run = _screening(ids, studies)
    StrategyStore(repo, "screening_v3", SEED_CONFIGURATION, settings).plan("@screening", "result",
                                                                          run.model_dump(mode="json"))
    key = index_key()
    snapshot, _ = ComparisonEngine().run(repo, corpus_id, key)
    with worker_slot(jobs.path):
        comparison = load_comparison_input(repo, corpus_id=corpus_id, index_config_key=key)
    labels = {item["label"]: item["study_id"] for item in raw}
    gaps = build_gaps(snapshot, comparison, labels, session["idea"])
    decision = DecisionResult(session_id=ids.session_id, job_id=ids.job_id, idea=session["idea"],
                              verdict=data["fast_path"]["verdict"], initial_snapshot_id=snapshot.snapshot_id,
                              final_snapshot_id=snapshot.snapshot_id, corpus_id=corpus_id, model=FIXTURE_MODEL)
    store_fast_path(repo, session["idea"], decision, gaps)
    revisions = {item["gap"]: bundle.revision for item, bundle in zip(data["candidates"], gaps.candidates)}
    return E5Job(database=jobs.path, jobs=jobs, ids=ids, repo=repo, idea=session["idea"], corpus_id=corpus_id,
                 index_config_key=key, snapshot=snapshot, data=comparison, decision=decision, gaps=gaps,
                 labels=labels, revisions=revisions)


def build_gaps(snapshot, comparison, labels: dict[str, str], idea: str) -> GapDiscoveryResult:
    brief = build_brief(snapshot, comparison, idea)
    signals, bundles = [], []
    for number, item in enumerate(load()["candidates"], 1):
        refs = [resolve_ref(brief, labels, ref) for ref in item["evidence"]]
        basis = (labels[item["basis"]],)
        context = tuple(labels[label] for label in item.get("context", ()))
        evidence = tuple(dict.fromkeys(e for ref in refs for e in ref.evidence_ids))
        tier = "verified" if all(ref.tier == "verified" for ref in refs) else "abstract"
        signal = GapSignal(signal_id=f"S{number}", kind="author_reported_limitation", attribution="author_reported",
                           summary=refs[0].value, field=item["field"], basis_study_ids=basis,
                           context_study_ids=context, evidence_ids=evidence,
                           quotes=tuple(quote for ref in refs for quote in ref.quotes), tier=tier,
                           key=stable_key("engine5-fixture-signal", item["gap"]))
        signals.append(signal)
        gap_id = f"gap-{item['gap']}"
        revision = CandidateRevision(id=f"rev-{item['gap']}", gap_id=gap_id, corpus_id=snapshot.corpus_id,
                                     claim=item["claim"], rationale=item["rationale"], question=item["question"],
                                     evidence_ids=evidence)
        metadata = GapMetadata(revision_id=revision.id, gap_id=gap_id, basis_kind=(signal.kind,),
                               attribution="author_reported",
                               qualitative_strength="moderate" if context else "tentative", evidence_tier=tier,
                               scope_notes=("Scoped to the examined studies of this job.",),
                               examined_study_ids=tuple(sorted({*basis, *context})), signal_ids=(signal.signal_id,),
                               support="fixture", model_identity=FIXTURE_MODEL)
        bundles.append(CandidateGapBundle(revision=revision, metadata=metadata))
    return GapDiscoveryResult(session_id=snapshot.session_id, job_id=snapshot.job_id, corpus_id=snapshot.corpus_id,
                              snapshot_id=snapshot.snapshot_id, candidates=tuple(bundles), signals=tuple(signals),
                              status="complete", model=FIXTURE_MODEL)


def store_fast_path(repo: AcquisitionRepository, idea: str, decision: DecisionResult,
                    gaps: GapDiscoveryResult) -> None:
    """Store the two results where `gaps/decide.py` and `gaps/literature.py` store them."""
    settings = StrategySettings()
    key = stable_key(idea, decision.final_snapshot_id)
    with worker_slot(repo.jobs.path):
        StrategyStore(repo, "decision", FIXTURE_CONFIGURATION, settings).plan(
            "@decision", "result-v2:" + key, decision.model_dump(mode="json"))
        StrategyStore(repo, "gap_discovery", FIXTURE_CONFIGURATION, settings).plan(
            "@gaps", "result:" + stable_key(idea, gaps.snapshot_id), gaps.model_dump(mode="json"))
