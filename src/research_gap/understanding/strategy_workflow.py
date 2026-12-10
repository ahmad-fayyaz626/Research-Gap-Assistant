"""Execute Engine 2 strategy comparisons from an existing scoped corpus snapshot."""

from dataclasses import dataclass
from time import time

from ..acquisition.contracts import AcquisitionOutcome
from ..acquisition.repository import stable_key
from ..jobs.worker import worker_slot
from ..rag.hybrid import HybridPolicy
from ..rag.store import PassageIndex
from .strategy_contracts import (Strategy, StrategyModel, StrategyProfile, StrategySettings, StrategySupport,
                                 StrategyUsage)
from .strategy_engine import StrategyAnalyst


@dataclass(frozen=True)
class StrategyPaper:
    source: AcquisitionOutcome
    title: str = ""
    abstract: str | None = None


@dataclass(frozen=True)
class StrategyRun:
    strategy: Strategy
    papers: tuple[StrategyProfile, ...]
    usage: StrategyUsage


def run_strategies(index: PassageIndex, papers: tuple[StrategyPaper, ...], corpus: str, *,
                   model: StrategyModel, settings: StrategySettings, support: StrategySupport | None = None,
                   strategies: tuple[Strategy, ...] = ("A", "B", "C")) -> tuple[StrategyRun, ...]:
    """Analyze one committed corpus with identical model and generation settings across arms."""
    if not strategies or len(set(strategies)) != len(strategies) or set(strategies) - {"A", "B", "C"}:
        raise ValueError("supply distinct Engine 2 strategies")
    if len({paper.source.study_id for paper in papers}) != len(papers):
        raise ValueError("compare one version per study")
    if any(index.repository.get(paper.source.study_id) != paper.source for paper in papers):
        raise ValueError("comparison requires committed sources in this job")
    results = []
    with worker_slot(index.repository.jobs.path):
        if "A" in strategies or "C" in strategies:
            for paper in papers:
                index.index(paper.source)
        for strategy in strategies:
            analyst = StrategyAnalyst(index, strategy, model, settings, support, HybridPolicy())
            manifest = [corpus, *[stable_key(paper.source.document.id, paper.source.acquired_version_id,
                                            paper.title, paper.abstract or "") for paper in papers]]
            if analyst.store.plan("@run", "paper_manifest", manifest) != manifest:
                raise ValueError("resume with the original comparison papers and metadata")
            profiles = []
            for paper in papers:
                doc = paper.source.document.id
                analyst.store.plan(doc, "analysis_started", time())
                profile = analyst.analyze(paper.source, corpus, title=paper.title, abstract=paper.abstract)
                analyst.store.plan(doc, "analysis_finished", time())
                profiles.append(profile)
            analyst.store.finish()
            results.append(StrategyRun(strategy, tuple(profiles), analyst.store.usage()))
    return tuple(results)
