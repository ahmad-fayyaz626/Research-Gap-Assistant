"""Produce six-field profiles from the completed Engine 1 job in the acquisition scope."""

import json
from pathlib import Path

from pydantic import Field
from typing import Literal

from ..acquisition.contracts import AcquisitionOutcome
from ..acquisition.repository import AcquisitionRepository
from ..acquisition.service import AcquisitionService, _pdf_locations
from ..contracts import Contract, Passage
from ..rag.contracts import ChunkConfig, Embedder, IndexStatus, RetrievedPassage
from ..rag.provenance import resolve_hit
from ..rag.store import PassageIndex
from .contracts import (FIELDS, CheckedField, EvidenceLevel, FieldEvidence, GapClaimKind,
                        GapEvidenceStrength, ResearchField, validate_gap_evidence)
from .preliminary import _shortlist, load_preliminary_profiles
from .on_demand import EvidenceResult
from .strategy_contracts import StrategySettings
from .strategy_store import StrategyStore
from .strategy_model import OmniRouteExtraction
from .strategy_workflow import StrategyPaper, StrategyRun, run_strategies


def field_settings(**overrides) -> StrategySettings:
    """Bound one 25-study job, including failed and interrupted requests."""
    values = dict(verification_mode="field_individual", billing_mode="included_plan",
                  requests_per_minute=6, followups=1, verification_calls=8, paper_calls=38,
                  context_tokens=32768, source_tokens=24000,
                  paper_input_tokens=90000, paper_output_tokens=45000, paper_tokens=135000,
                  job_calls=950, job_input_tokens=2250000, job_output_tokens=1125000,
                  job_tokens=3375000, seconds=22500, timeout=35)
    return StrategySettings(**(values | overrides))


def run_field_profiles(acquisition: AcquisitionService, *, acquisition_seconds: float,
                       vector_path: Path, embedder: Embedder, chunks: ChunkConfig,
                       model: OmniRouteExtraction) -> StrategyRun:
    """Use a qualified included-plan adapter and the existing session-scoped shortlist."""
    repo = acquisition.repository
    job = repo.jobs.view(repo.ids)
    if job is None or job.status != "completed" or job.discovery is None:
        raise ValueError("Engine 2 requires a completed discovery job")
    if (not model.qualified or model.route != "chatgpt/gpt-6-luna"
            or model.settings.billing_mode != "included_plan"
            or model.settings.verification_mode != "field_individual"):
        raise ValueError("a qualified included-plan Luna individual verifier is required")
    batch = acquisition.run(job.discovery, seconds=acquisition_seconds)
    if batch.time_limit_reached or batch.corpus is None:
        raise ValueError("acquisition incomplete; resume the same job")
    missing = {study.id for study in job.discovery.selected} - {source.study_id for source in batch.outcomes}
    if missing:
        raise ValueError("acquisition did not account for selected studies: " + ", ".join(sorted(missing)))
    records = {(study.id, r.version_id): r for study in job.discovery.selected for r in study.versions}
    papers = []
    for source in batch.outcomes:
        record = records.get((source.study_id, source.acquired_version_id))
        papers.append(StrategyPaper(source, (record.title or "") if record else "", record.abstract if record else None))
    index = PassageIndex.persistent(repo, chunks, embedder, vector_path)
    result, = run_strategies(index, tuple(papers), batch.corpus.id, model=model,
                             settings=model.settings, strategies=("C",))
    return result

class PaperHandoff(Contract):
    study_id: str
    version_id: str
    acquired_version_id: str | None
    version_mismatch: bool
    next_stage: Literal["full_text", "none"]
    screening_status: Literal["screened", "no_abstract", "unresolved", "not_run"]
    full_text_availability: Literal["available", "unavailable", "not_checked", "different_version"]
    index_status: Literal["indexed", "failed", "skipped_no_text", "not_run"]
    verified_claim_count: int
    evidence_level: EvidenceLevel
    fields: dict[ResearchField, FieldEvidence]
    explicit_negatives: dict[ResearchField, CheckedField] = Field(default_factory=dict)


    def validate_gap(self, fields: tuple[ResearchField, ...], *, kind: GapClaimKind) -> GapEvidenceStrength:
        negative = next((self.explicit_negatives[field] for field in fields
                         if field in self.explicit_negatives), None)
        return validate_gap_evidence(tuple(self.fields[field] for field in fields), kind=kind,
                                     explicit_negative=negative)


class UnderstandingHandoff(Contract):
    session_id: str
    job_id: str
    index_config_key: str
    papers: tuple[PaperHandoff, ...]


def load_paper_handoff(repo: AcquisitionRepository, *, index_config_key: str) -> UnderstandingHandoff:
    """Derive the comparison input from saved results without dispatching work."""
    discovery = _shortlist(repo)
    screening = load_preliminary_profiles(repo)
    preliminary = {(p.study_id, p.version_id): p for p in screening.papers} if screening else {}
    papers = []
    with repo.jobs.connect() as db:
        db.execute("BEGIN")
        tables = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        for study in discovery.selected:
            key = study.id, study.scored_version_id
            screened = preliminary.get(key)
            raw = db.execute("""SELECT outcome FROM source_documents
                                WHERE session_id=? AND job_id=? AND study_id=?""",
                             (*repo.scope, study.id)).fetchone() if "source_documents" in tables else None
            source = AcquisitionOutcome.model_validate_json(raw[0]) if raw else None
            version = source.acquired_version_id if source else None
            index_status = "not_run"
            verified = set()
            negatives = {}
            unscreened = bool(screening and study.id in screening.unscreened_study_ids)
            fields = screened.field_evidence if screened else dict.fromkeys(
                FIELDS, FieldEvidence(status="source_limited", evidence_level="none",
                                      reason="not_selected_for_screening" if unscreened else "screening_not_run"))
            level = screened.evidence_level if screened else "none"
            availability = "not_checked" if source is None else "different_version"
            if source and version == key[1] and source.document.version_id == version:
                availability = "available" if source.document.availability == "full_text" else "unavailable"
                scope = (*repo.scope, source.document.id)
                if "document_indexes" in tables:
                    indexed = db.execute("""SELECT payload FROM document_indexes WHERE session_id=? AND job_id=?
                                            AND document_id=? AND config_key=?""",
                                         (*scope, index_config_key)).fetchone()
                    if indexed:
                        status = IndexStatus.model_validate_json(indexed[0])
                        if (status.session_id, status.job_id, status.document_id,
                            status.study_id, status.version_id, status.config_key) == (*scope, *key, index_config_key):
                            index_status = status.status
                if "engine2_strategy_profiles" in tables:
                    saved = db.execute("""SELECT payload FROM engine2_strategy_profiles WHERE session_id=? AND job_id=?
                                          AND document_id=? AND strategy='C'""", scope).fetchone()
                    if saved:
                        checked = StrategyStore.decode_profile(saved[0])
                        profile = checked.profile
                        if (profile.session_id, profile.job_id, profile.document_id,
                            profile.study_id, profile.version_id) == (*scope, *key):
                            verified.update((c.field, c.assertion.value) for c in checked.claims
                                            if c.verdict == "fully_supported" and c.clause_support and not c.possible_conflicts
                                            and c.citations and all((p.study_id, p.document_id) == (
                                                study.id, profile.document_id) for p in c.citations))
                            # Older saved verdicts cannot promote a field to verified.
                            fields = dict(fields)
                            for name, f in profile.fields.items():
                                if (f.evidence.evidence_level != "verified"
                                        or (name, f.extraction.value) in verified
                                        and f.evidence.support_verdict == "fully_supported"):
                                    fields[name] = f.evidence
                            negatives = {name: f for name, f in profile.fields.items()
                                         if f.extraction.status == "explicit_negative"
                                         and f.extraction.study_id == study.id
                                         and (name, f.extraction.value) in verified
                                         and f.evidence.support_verdict == "fully_supported"}
                if "engine2_strategy_plans" in tables and "passages" in tables and index_status == "indexed":
                    fields = dict(fields)
                    for result in _verified_requests(db, scope, source, index_config_key):
                        verified.add((result.field, result.claim))
                        fields[result.field] = FieldEvidence(status="stated", evidence_level="verified",
                                                             support_verdict="fully_supported")
                        if (result.field in negatives
                                and negatives[result.field].extraction.value != result.claim):
                            negatives.pop(result.field)
                if verified:
                    level = "verified"
            pdf_available = availability == "available" or (
                source is None and any(_pdf_locations(record) for record in study.versions
                                       if record.version_id == key[1]))
            needs_full_text = screened is not None and screened.status == "no_abstract" and pdf_available and not verified
            papers.append(PaperHandoff(
                study_id=key[0], version_id=key[1], acquired_version_id=version,
                version_mismatch=version is not None and version != key[1],
                next_stage="full_text" if needs_full_text else "none",
                screening_status=screened.status if screened else "not_run",
                full_text_availability=availability, index_status=index_status,
                verified_claim_count=len(verified), evidence_level=level, fields=fields, explicit_negatives=negatives))
    return UnderstandingHandoff(session_id=repo.scope[0], job_id=repo.scope[1],
                                index_config_key=index_config_key, papers=tuple(papers))


def _verified_requests(db, scope, source, index_config_key):
    rows = db.execute("""SELECT payload FROM engine2_strategy_plans WHERE
                          session_id=? AND job_id=? AND document_id=? AND strategy='on_demand'
                          AND operation LIKE 'evidence-%:result'""", scope)
    for row in rows:
        raw = json.loads(row[0])
        if (raw.get("status"), raw.get("verdict"), raw.get("index_config_key"), raw.get("study_id"),
                raw.get("version_id")) != ("verified", "fully_supported", index_config_key,
                                          source.study_id, source.acquired_version_id):
            continue
        result = EvidenceResult.model_validate(raw)
        if not result.clause_support:
            continue
        for p in result.citations:
            stored = db.execute("""SELECT payload FROM passages WHERE session_id=? AND job_id=?
                                    AND document_id=? AND config_key=? AND passage_id=?""",
                                (*scope, index_config_key, p.id)).fetchone()
            if not stored or not resolve_hit(source,
                    RetrievedPassage(passage=p, version_id=result.version_id, rank=1, score=0),
                    Passage.model_validate_json(stored[0])):
                break
        else:
            yield result


class WireSizeBound:
    """Conservative request accounting when the hosted tokenizer is unavailable."""
    identity = "utf8-wire-bytes-plus-1024-v1"

    def source_size(self, text):
        return len(text.encode("utf-8"))

    def input_size(self, payload):
        import json
        return self.source_size(json.dumps(payload, ensure_ascii=False)) + 1024


def main():
    """Run the included Luna route on an existing completed discovery job."""
    import argparse
    import json
    import os

    import httpx

    from ..acquisition.contracts import AcquisitionConfig
    from ..acquisition.fetcher import PdfFetcher, core_download_key
    from ..acquisition.repository import AcquisitionRepository
    from ..embeddings import LocalSentenceEncoder
    from ..jobs.contracts import JobIds
    from ..jobs.repository import JobRepository
    from ..llm_config import load_model_environment
    from ..reranking_evaluation import _verify_lock

    from .preliminary import load_preliminary_profiles, prepare_full_text, run_preliminary_profiles

    parser = argparse.ArgumentParser(description=main.__doc__)
    parser.add_argument("--stage", choices=("screen", "read-screening", "index", "verify", "handoff", "evidence"), default="verify")
    for name in ("database", "storage", "vector-path"):
        parser.add_argument("--" + name, type=Path, required=name == "database")
    for name in ("session-id", "job-id"):
        parser.add_argument("--" + name, required=True)
    parser.add_argument("--acquisition-seconds", type=float, default=900)
    parser.add_argument("--study-id")
    parser.add_argument("--version-id")
    parser.add_argument("--question")
    parser.add_argument("--field", choices=FIELDS, default="findings")
    parser.add_argument("--evidence-calls", type=int, default=3)
    parser.add_argument("--evidence-iterations", type=int, default=2)
    args = parser.parse_args()
    repo = AcquisitionRepository(JobRepository(args.database), JobIds(session_id=args.session_id, job_id=args.job_id))
    if args.stage == "read-screening":
        run = load_preliminary_profiles(repo)
        print(json.dumps(run.model_dump(mode="json") if run else None, ensure_ascii=True))
        return

    if args.stage == "screen":
        load_model_environment()
        settings = field_settings(**json.loads(os.environ.get("RG_ENGINE2_SETTINGS") or "{}"))
        with httpx.Client(trust_env=False) as client:
            model = OmniRouteExtraction.configured(client, settings, WireSizeBound(), qualified=True)
            if settings.billing_mode != "included_plan":
                parser.error("screening requires the included Luna route")
            run = run_preliminary_profiles(repo, model, settings)
            print(json.dumps(run.model_dump(mode="json"), ensure_ascii=True))
        return

    if args.stage == "handoff":
        lock = _verify_lock(Path("evaluation/datasets/hybrid-retrieval-policy-v3-profile-lock.json"))
        chunks = ChunkConfig.model_validate(lock["chunk_config"])
        handoff = load_paper_handoff(repo, index_config_key=chunks.key)
        print(json.dumps(handoff.model_dump(mode="json"), ensure_ascii=True))
        return

    if args.stage == "evidence":
        from .on_demand import EvidenceBudget, EvidenceRequest, investigate_paper

        if args.study_id is None or args.question is None or args.vector_path is None:
            parser.error("evidence requires --study-id, --question and --vector-path")
        lock = _verify_lock(Path("evaluation/datasets/hybrid-retrieval-policy-v3-profile-lock.json"))
        chunks = ChunkConfig.model_validate(lock["chunk_config"])
        embedder = LocalSentenceEncoder(*chunks.embedding_identity.split("@"))
        index = PassageIndex.persistent(repo, chunks, embedder, args.vector_path)
        load_model_environment()
        settings = field_settings(**json.loads(os.environ.get("RG_ENGINE2_SETTINGS") or "{}"))
        if settings.billing_mode != "included_plan":
            parser.error("evidence requires the included Luna route")
        request = EvidenceRequest(study_id=args.study_id, version_id=args.version_id, question=args.question,
                                  field=args.field, budget=EvidenceBudget(max_calls=args.evidence_calls,
                                                                         max_iterations=args.evidence_iterations))
        with httpx.Client(trust_env=False) as client:
            model = OmniRouteExtraction.configured(client, settings, WireSizeBound(), qualified=True)
            result = investigate_paper(index, request, model, settings)
        print(json.dumps(result.model_dump(mode="json"), ensure_ascii=True))
        return

    if args.storage is None or args.vector_path is None:
        parser.error("index and verify require --storage and --vector-path")
    lock = _verify_lock(Path("evaluation/datasets/hybrid-retrieval-policy-v3-profile-lock.json"))
    chunks = ChunkConfig.model_validate(lock["chunk_config"])
    embedder = LocalSentenceEncoder(*chunks.embedding_identity.split("@"))
    config = AcquisitionConfig(storage_root=args.storage)
    load_model_environment()
    acquisition = AcquisitionService(repo, config, PdfFetcher(config, core_key=core_download_key()))
    if args.stage == "index":
        index = PassageIndex.persistent(repo, chunks, embedder, args.vector_path)
        batch, statuses = prepare_full_text(acquisition, index, seconds=args.acquisition_seconds)
        print(json.dumps({"acquisition_pending": batch.time_limit_reached,
                          "corpus_id": batch.corpus.id if batch.corpus else None,
                          "indexes": [status.model_dump(mode="json") for status in statuses]}))
        return

    load_model_environment()
    settings = field_settings(**json.loads(os.environ.get("RG_ENGINE2_SETTINGS") or "{}"))
    with httpx.Client(trust_env=False) as client:
        model = OmniRouteExtraction.configured(client, settings, WireSizeBound(), qualified=True)
        result = run_field_profiles(acquisition, acquisition_seconds=args.acquisition_seconds,
                                    vector_path=args.vector_path, embedder=embedder, chunks=chunks, model=model)
    # Keep internal candidates in SQLite. Standard output exposes only verified claims.
    print(json.dumps({"usage": result.usage.model_dump(mode="json"), "papers": [
        {**paper.model_dump(mode="json", exclude={"claims"}),
         "claims": [c.model_dump(mode="json") for c in paper.claims
                    if c.verdict == "fully_supported" and c.clause_support and c.citations and not c.possible_conflicts]}
        for paper in result.papers]}, ensure_ascii=True))


if __name__ == "__main__":
    main()
