"""Explicit opt-in construction for an offline reranking analysis job."""

from ..acquisition.repository import stable_key
from ..rag.hybrid import POLICY_REVISION, HybridPolicy, HybridRetriever
from ..rag.reranking import RERANKING_REVISION, RerankingConfig, RerankingRetriever
from ..rag.retrieval import LocalRetriever
from ..rag.store import PassageIndex
from .contracts import AnalysisLimits, ClaimSupport, ExtractionModel
from .engine import PaperAnalyst
from .repository import AnalysisRepository


def start_reranking_analyst(index: PassageIndex, model: ExtractionModel, support: ClaimSupport,
                           limits: AnalysisLimits, reranking: RerankingConfig,
                           candidate_policy: HybridPolicy | None = None) -> PaperAnalyst:
    """Use inside the worker slot on a new experiment job or its exact replay."""
    policy = candidate_policy if candidate_policy is not None else HybridPolicy()
    key = stable_key(POLICY_REVISION, RERANKING_REVISION, index.config.key, policy.model_dump_json(),
                     reranking.model_dump_json(), model.identity, support.identity, limits.model_dump_json())
    repository = AnalysisRepository(index.repository, key)
    started = repository.start()
    legacy = LocalRetriever(index)
    retriever = RerankingRetriever(HybridRetriever(legacy, policy), reranking)
    return PaperAnalyst(repository, legacy, index.passage, model, support, limits, started, retriever)
