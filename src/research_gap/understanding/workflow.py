"""The Engine 2 worker path from a saved shortlist to stored profiles."""

from pathlib import Path
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from ..acquisition.contracts import AcquisitionBatchResult
from ..acquisition.repository import stable_key
from ..acquisition.service import AcquisitionService
from ..contracts import Contract
from ..discovery.contracts import DiscoveryResult
from ..jobs.worker import worker_slot
from ..rag.contracts import ChunkConfig, Embedder
from ..rag.hybrid import POLICY_REVISION, HybridPolicy, HybridRetriever
from ..rag.retrieval import LocalRetriever
from ..rag.store import PassageIndex
from .contracts import AnalysisLimits, AnalysisUsage, ClaimSupport, ExtractionModel, PaperProfile
from .engine import PaperAnalyst
from .repository import AnalysisRepository


class UnderstandingResult(Contract):
    session_id: str
    job_id: str
    status: Literal["complete", "partial", "unavailable", "acquisition_pending"]
    attempted_studies: int
    analyzed_studies: int
    abstract_analyses: int
    unavailable_studies: int
    metadata_only: int
    profiles: tuple[PaperProfile, ...] = ()
    usage: AnalysisUsage | None = None


class WorkflowState(TypedDict, total=False):
    acquisition: AcquisitionBatchResult
    understanding: UnderstandingResult


def run_understanding(discovery: DiscoveryResult, acquisition: AcquisitionService, *, acquisition_seconds: float,
                      vector_path: Path, embedder: Embedder, model: ExtractionModel, support: ClaimSupport,
                      limits: AnalysisLimits, chunk_config: ChunkConfig | None = None,
                      retrieval_policy: HybridPolicy | None = None) -> UnderstandingResult:
    """Run with offline or local adapters supplied by the caller."""
    config = chunk_config or ChunkConfig(embedding_identity=embedder.identity)
    policy = retrieval_policy or HybridPolicy()
    def acquire(_state: WorkflowState) -> WorkflowState:
        return {"acquisition": acquisition.run(discovery, seconds=acquisition_seconds)}

    def index_and_analyze(state: WorkflowState) -> WorkflowState:
        batch = state["acquisition"]
        counts = {"session_id": batch.session_id, "job_id": batch.job_id, "attempted_studies": batch.attempted_studies,
                  "metadata_only": batch.metadata_only}
        if batch.time_limit_reached or not batch.corpus:
            return {"understanding": UnderstandingResult(
                **counts, status="acquisition_pending" if batch.time_limit_reached else "unavailable",
                analyzed_studies=0, abstract_analyses=0, unavailable_studies=0,
            )}
        repo = acquisition.repository
        with worker_slot(repo.jobs.path):
            index = PassageIndex.persistent(repo, config, embedder, vector_path)
            for outcome in batch.outcomes:
                index.index(outcome)
            key = stable_key(POLICY_REVISION, config.key, policy.model_dump_json(), model.identity,
                             support.identity, limits.model_dump_json())
            analysis = AnalysisRepository(repo, key)
            legacy_key = stable_key("paper-analysis-v1", config.key, model.identity, support.identity,
                                    limits.model_dump_json())
            resume_legacy = analysis.saved_configuration() == legacy_key
            if resume_legacy:
                analysis = AnalysisRepository(repo, legacy_key)
            started = analysis.start()
            legacy = LocalRetriever(index)
            analyst = PaperAnalyst(analysis, legacy, index.passage, model, support, limits, started,
                                   None if resume_legacy else HybridRetriever(legacy, policy))
            records = {(study.id, record.version_id): record for study in discovery.selected for record in study.versions}
            profiles = []
            for outcome in batch.outcomes:
                record = records.get((outcome.study_id, outcome.acquired_version_id))
                profiles.append(analyst.analyze(outcome, batch.corpus.id, title=(record.title or "") if record else "",
                                                abstract=record.abstract if record else None))
        analyzed = {profile.study_id for profile in profiles if profile.status != "unavailable"}
        abstracts = {profile.study_id for profile in profiles if profile.study_id in analyzed
                     and profile.evidence_source == "abstract"}
        unavailable = {profile.study_id for profile in profiles if profile.status == "unavailable"} - analyzed
        status = "unavailable" if not analyzed else "partial"
        if (analyzed and discovery.status == "complete" and not batch.cap_reached
                and all(profile.status == "complete" and profile.evidence_source == "full_text" for profile in profiles)):
            status = "complete"
        return {"understanding": UnderstandingResult(
            **counts, status=status, analyzed_studies=len(analyzed), abstract_analyses=len(abstracts),
            unavailable_studies=len(unavailable), profiles=profiles, usage=analysis.usage(),
        )}

    graph = StateGraph(WorkflowState)
    graph.add_node("acquire", acquire)
    graph.add_node("index_and_analyze", index_and_analyze)
    graph.add_edge(START, "acquire")
    graph.add_edge("acquire", "index_and_analyze")
    graph.add_edge("index_and_analyze", END)
    return graph.compile().invoke({})["understanding"]
