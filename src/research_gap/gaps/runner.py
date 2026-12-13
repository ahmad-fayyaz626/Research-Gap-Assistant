"""The decision-first fast path (DF-08): one command from a completed discovery job to a decision.

Stages, each replay-safe and reported as it completes:

1. screen   — the top 12 studies by rank, sentence-reference screening, up to 5 calls in flight.
2. acquire  — PDFs tried for the top-ranked screened studies, in rank order, until 3 full texts
              exist (at most 6 tried); every other study is committed from its abstract.
3. index    — local parsing and embedding of the acquired documents (no model calls).
4. compare  — the Engine 3 snapshot, with abstract statements as a labelled tier (no model calls).
5. decide   — one reasoner call, validation, targeted full-text checks (at most 6 calls, never into
              the gap reserve), and a rebuilt snapshot when a check ran.
6. gaps     — literature gaps (GD-01..07): limitation reads of full-text studies, grounded signals,
              one synthesis call and one support check, at most 5 candidates for Engine 5; the calls
              left under the 18-call cap, of which 8 are kept from the checks.
"""

from dataclasses import dataclass
from time import monotonic
from typing import Callable

from ..acquisition.indexing import index_during_acquisition
from ..acquisition.repository import AcquisitionRepository
from ..comparison.engine import ComparisonEngine
from ..comparison.engine2_adapter import load_comparison_input
from ..comparison.repository import ComparisonRepository
from ..understanding.strategy_store import StrategyStore
from ..jobs.worker import worker_slot
from ..understanding.on_demand import EvidenceBudget, EvidenceRequest, investigate_paper
from threading import Thread

from ..acquisition.service import _pdf_locations
from ..understanding.preliminary import dashboard_screen_settings, run_preliminary_profiles
from ..understanding.strategy_contracts import StrategySettings
from .contracts import DecisionResult, StageUsage, VerificationCheck
from .decide import make_decision
from .literature import discover_gaps

SCREENED_STUDIES = 12
FULL_TEXT_TARGET = 3
FULL_TEXT_TRIES = 6
DECISION_OUTPUT_TOKENS = 2500
MAX_LUNA_CALLS = 18
# Kept for literature gaps: synthesis and support (2) plus limitation reads of 2-3 full-text papers (6).
# Live run 9 left the gap stage 2 calls, so no paper was read and no gap survived; run 8 had 8 and
# found 2 supported gaps. Each Luna call averaged 12.5 s in runs 8-9.
GAP_RESERVE = 8
PIN_REVISION = "fast-path-pin-v1"

Progress = Callable[[str, dict], None]


@dataclass
class FastPathConfig:
    screened: int = SCREENED_STUDIES
    full_text_target: int = FULL_TEXT_TARGET
    full_text_tries: int = FULL_TEXT_TRIES
    acquisition_seconds: float = 240
    targeted_checks: bool = False

    def __post_init__(self):
        if not 1 <= self.screened <= 25:
            raise ValueError("screen 1 to 25 studies")
        if not 0 <= self.full_text_target <= self.full_text_tries <= self.screened:
            raise ValueError("the full-text target must not exceed the tries, nor the tries the screened studies")
        if not self.acquisition_seconds > 0:
            raise ValueError("acquisition needs a positive time budget")


def decision_settings(settings: StrategySettings) -> StrategySettings:
    """The reasoner returns up to three candidates in one reply, so it may use a larger output cap."""
    return settings.model_copy(update={"output_tokens": max(settings.output_tokens, DECISION_OUTPUT_TOKENS)})


@dataclass
class Prepared:
    """Stages 1-4: everything up to the Engine 3 snapshot (no decision call)."""
    discovery: object
    screening: object
    screened: tuple[str, ...]
    snapshot: object
    data: object
    timings: list
    rebuild: Callable


def full_text_tries(discovery, screened: tuple[str, ...], limit: int) -> tuple[str, ...]:
    """Screened studies in rank order that have an open PDF location, at most `limit`. A study
    without one would be an instant `no_open_pdf` and only use up a try (live run 2026-12-11)."""
    chosen = set(screened)
    ordered = sorted((study for study in discovery.selected if study.id in chosen),
                     key=lambda study: (study.rank, study.id))
    return tuple(study.id for study in ordered
                 if any(_pdf_locations(record) for record in study.versions))[:limit]


def pin_snapshot(repo: AcquisitionRepository, corpus_id: str, snapshot_id: str, settings: StrategySettings) -> str:
    """Record the fast path's first Engine 3 snapshot of a corpus once and return the recorded one."""
    with worker_slot(repo.jobs.path):
        store = StrategyStore(repo, "fast_path", PIN_REVISION, settings)
        return store.plan("@fast_path", "initial_snapshot:" + corpus_id, {"snapshot_id": snapshot_id})["snapshot_id"]


def stored_snapshot(repo: AcquisitionRepository, snapshot_id: str):
    with worker_slot(repo.jobs.path):
        snapshot = ComparisonRepository(repo).get(snapshot_id)
    if snapshot is None:
        raise ValueError(f"the recorded snapshot is missing: {snapshot_id}")
    return snapshot


def needs_indexing(discovery, repo, index):
    """A partial replay still needs the encoder for missing or failed documents."""
    for study in discovery.selected:
        saved = repo.get(study.id)
        if saved is None:
            return True
        status = index.status(saved.document.id)
        if status is None or status.status == "failed":
            return True
    return False


def prepare(*, repo: AcquisitionRepository, acquisition, index, model, settings: StrategySettings,
            index_config_key: str, config: FastPathConfig = FastPathConfig(),
            progress: Progress = lambda stage, detail: None, warm: Callable[[], None] | None = None,
            overlap_index: bool = False, balance_screening: bool = False) -> Prepared:
    """`warm`, when given, runs in a background thread during screening and acquisition (for example
    loading the local embedding model) and is joined before indexing."""
    job = repo.jobs.view(repo.ids)
    if job is None or job.status != "completed" or job.discovery is None:
        raise ValueError("the fast path requires a completed discovery job")
    discovery = job.discovery
    timings: list[StageUsage] = []
    if warm and not needs_indexing(discovery, repo, index):
        warm = None
    warming = Thread(target=warm, daemon=True) if warm else None
    if warming:
        warming.start()

    started = monotonic()
    options = {"balance": True} if balance_screening else {}
    screen_settings = dashboard_screen_settings(settings) if config.targeted_checks else settings
    screening = run_preliminary_profiles(repo, model, screen_settings, sentence_references=True, limit=config.screened,
                                         **options)
    timings.append(StageUsage(stage="screen", calls=screening.usage.calls, input_tokens=screening.usage.input_tokens,
                              output_tokens=screening.usage.output_tokens, seconds=round(monotonic() - started, 2)))
    screened = tuple(sorted(paper.study_id for paper in screening.papers))
    progress("screen", {"screened": len(screened), "unscreened": len(screening.unscreened_study_ids),
                        "calls": screening.usage.calls, "seconds": timings[-1].seconds})

    started = monotonic()
    tries = full_text_tries(discovery, screened, config.full_text_tries)
    statuses = []
    acquired = None

    def on_drain(timestamp):
        nonlocal acquired
        acquired = timestamp
        progress("index_wait", {"acquisition_seconds": round(timestamp - started, 2)})

    options = {}
    if overlap_index:
        options["consumer"] = index_during_acquisition(index, warming, statuses, on_drain)
    batch = acquisition.run(discovery, seconds=config.acquisition_seconds, full_text_studies=tries,
                            full_text_target=config.full_text_target, **options)
    if batch.time_limit_reached or batch.corpus is None:
        raise ValueError("acquisition incomplete; resume the same job")
    full_text = sorted(item.study_id for item in batch.outcomes if item.document.availability == "full_text")
    if acquired is None:
        acquired = monotonic()
    timings.append(StageUsage(stage="acquire", seconds=round(acquired - started, 2)))
    progress("acquire", {"full_text": full_text, "tried": list(tries), "corpus_id": batch.corpus.id,
                         "seconds": timings[-1].seconds})

    if not overlap_index:
        if warming:
            warming.join()
        with worker_slot(repo.jobs.path):
            statuses = [index.index(outcome) for outcome in batch.outcomes]
    timings.append(StageUsage(stage="index", seconds=round(monotonic() - acquired, 2)))
    progress("index", {"indexed": sum(item.status == "indexed" for item in statuses),
                       "overlap": overlap_index,
                       "seconds": timings[-1].seconds})

    engine = ComparisonEngine()

    def rebuild():
        snapshot, _ = engine.run(repo, batch.corpus.id, index_config_key)
        with worker_slot(repo.jobs.path):
            data = load_comparison_input(repo, corpus_id=batch.corpus.id, index_config_key=index_config_key)
        return snapshot, data

    started = monotonic()
    snapshot, data = rebuild()
    pinned = pin_snapshot(repo, batch.corpus.id, snapshot.snapshot_id, settings)
    if pinned != snapshot.snapshot_id:
        # Replay: verified on-demand answers from the first run have since joined the Engine 3 input, so
        # a fresh build differs. The decision is keyed by the first snapshot; use that stored snapshot.
        snapshot = stored_snapshot(repo, pinned)
    timings.append(StageUsage(stage="compare", seconds=round(monotonic() - started, 2)))
    progress("compare", {"snapshot_id": snapshot.snapshot_id, "rows": len(snapshot.matrix.rows),
                         "seconds": timings[-1].seconds})
    return Prepared(discovery, screening, screened, snapshot, data, timings, rebuild)


def run_fast_path(*, repo: AcquisitionRepository, acquisition, index, model, settings: StrategySettings,
                  index_config_key: str, config: FastPathConfig = FastPathConfig(),
                  progress: Progress = lambda stage, detail: None,
                  warm: Callable[[], None] | None = None, overlap_index: bool = False,
                  balance_screening: bool = False) -> DecisionResult:
    ready = prepare(repo=repo, acquisition=acquisition, index=index, model=model, settings=settings,
                    index_config_key=index_config_key, config=config, progress=progress, warm=warm,
                    overlap_index=overlap_index, balance_screening=balance_screening)

    def investigate(check: VerificationCheck, calls: int):
        request = EvidenceRequest(study_id=check.study_id, version_id=check.version_id, question=check.question,
                                  field=check.field, budget=EvidenceBudget(max_calls=calls, max_iterations=1))
        return investigate_paper(index, request, model, settings)

    result = make_decision(repo=repo, idea=ready.discovery.idea, snapshot=ready.snapshot, data=ready.data,
                           model=model, settings=decision_settings(settings), investigate=investigate,
                           rebuild=ready.rebuild, screened=ready.screened,
                           unscreened=ready.screening.unscreened_study_ids,
                           targeted_checks=config.targeted_checks,
                           call_budget=MAX_LUNA_CALLS - GAP_RESERVE - ready.screening.usage.calls)
    progress("decide", {"verdict": result.verdict, "tier": result.evidence_tier,
                        "calls": sum(item.calls for item in result.stages)})

    # GD-01..07: literature gaps on the final snapshot, with what is left of the 18-call cap. The checks
    # stop short of the reserve, so this is at least GAP_RESERVE unless screening and the decision
    # alone used more than MAX_LUNA_CALLS - GAP_RESERVE calls.
    snapshot, data = ready.snapshot, ready.data
    if result.final_snapshot_id != snapshot.snapshot_id:
        # The decision's recorded final snapshot, not a fresh build (which may include later answers).
        _, data = ready.rebuild()
        snapshot = stored_snapshot(repo, result.final_snapshot_id)
    used = sum(item.calls for item in (*ready.timings, *result.stages))
    # Limitation reading order: the closest existing study first, then the screened studies by rank.
    ranked = [study.id for study in sorted(ready.discovery.selected, key=lambda study: (study.rank, study.id))
              if study.id in set(ready.screened)]
    first = [result.counterexample.study_id] if result.counterexample else []
    available = max(0, MAX_LUNA_CALLS - used)
    if config.targeted_checks:
        # Spend the reserved reads on relevant papers first. Unused check calls need
        # not turn into serial limitation reads on unrelated papers.
        first.extend(ref.study_id for candidate in result.candidates for ref in candidate.evidence)
        available = min(available, GAP_RESERVE)
    order = tuple(dict.fromkeys([*first, *ranked]))
    gaps = discover_gaps(repo=repo, idea=ready.discovery.idea, snapshot=snapshot, data=data, model=model,
                         settings=decision_settings(settings), verdict=result,
                         max_calls=available, investigate=investigate,
                         rebuild=ready.rebuild, studies=order, targeted_checks=config.targeted_checks)
    progress("gaps", {"status": gaps.status, "signals": len(gaps.signals), "candidates": len(gaps.candidates),
                      "fallback": gaps.fallback_used, "calls": gaps.model_calls, "seconds": gaps.elapsed_seconds})
    stage = StageUsage(stage="gaps", calls=gaps.model_calls, input_tokens=gaps.input_tokens,
                       output_tokens=gaps.output_tokens, seconds=gaps.elapsed_seconds)
    return result.model_copy(update={"stages": (*ready.timings, *result.stages, stage), "gaps": gaps})
