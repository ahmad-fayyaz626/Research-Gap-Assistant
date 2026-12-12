"""Ingestion of one round's critic studies (EV-T06).

The selected new studies go through the fast path's own steps: sentence-reference screening, admission
with selective full text, local indexing and an Engine 3 rebuild on the advanced corpus. No step is
skipped, so an unscreened or unindexed snippet never becomes evidence. Every step replays: screening
from its stored round result, acquisition from the committed sources, indexing from the stored index
status and Engine 3 from its stored snapshot.
"""

from collections.abc import Callable
from dataclasses import dataclass
from time import monotonic

from pydantic import Field

from ..acquisition.indexing import index_during_acquisition
from ..acquisition.repository import AcquisitionRepository
from ..acquisition.service import AcquisitionService, _pdf_locations
from ..comparison.contracts import ABSTRACT_STATUS, FACTUAL_STATUSES
from ..comparison.engine import ComparisonEngine
from ..comparison.engine2_adapter import load_comparison_input
from ..contracts import Contract, Text
from ..jobs.worker import worker_slot
from ..rag.store import PassageIndex
from ..understanding.preliminary import screen_studies
from ..understanding.strategy_contracts import StrategyModel, StrategySettings
from .contracts import VerificationLimits
from .search import SearchRound, attempted_studies
from .store import VerificationLedger

ANALYSED_STATUSES = FACTUAL_STATUSES | {ABSTRACT_STATUS}


class IngestRound(Contract):
    round_number: int = Field(ge=1, le=2)
    screened: tuple[Text, ...] = ()
    unscreened: dict[str, str] = Field(default_factory=dict)   # study ID -> reason
    admitted: tuple[Text, ...] = ()
    cap_reached: bool = False
    tried: tuple[Text, ...] = ()
    full_text: tuple[Text, ...] = ()
    indexed: tuple[Text, ...] = ()
    attempted_studies: int = Field(ge=0, le=45)
    analysed: tuple[Text, ...] = ()
    corpus_id_before: Text
    corpus_id_after: Text
    snapshot_id: Text
    screen_calls: int = Field(ge=0)
    seconds: float = Field(ge=0)


@dataclass(frozen=True)
class Ingested:
    round: IngestRound
    snapshot: object
    data: object


def readable_full_text(document) -> bool:
    """A full text the on-demand reader can read: the rule of `gaps/decide.py full_text_version`."""
    return document.availability == "full_text" and document.parsing in {"parsed", "partial"}


def full_text_order(search: SearchRound, limit: int) -> tuple[str, ...]:
    """Studies with an open PDF location, counter-query studies first, then in selection order."""
    countered = [study for study in search.selected
                 if any(item.endswith(":counter") for item in search.hits.get(study.id, ()))]
    ordered = [*countered, *(study for study in search.selected if study not in countered)]
    return tuple(study.id for study in ordered
                 if any(_pdf_locations(record) for record in study.versions))[:limit]


def ingest_round(*, repo: AcquisitionRepository, round_number: int, search: SearchRound, model: StrategyModel,
                 settings: StrategySettings, acquisition: AcquisitionService, index: PassageIndex,
                 index_config_key: str, ledger: VerificationLedger, corpus_before: str, snapshot_before,
                 data_before, limits: VerificationLimits = VerificationLimits(),
                 acquisition_seconds: float = 120.0, overlap_index: bool = False,
                 progress: Callable[[str, dict], None] = lambda stage, detail: None) -> Ingested:
    """`progress` receives one line per stage (screen, acquire, index, rebuild), each with its seconds."""
    if search.round_number != round_number:
        raise ValueError("the selection belongs to another round")
    if acquisition.repository.scope != repo.scope or index.repository.scope != repo.scope:
        raise ValueError("acquisition and index must share the job")
    started = monotonic()
    studies = search.selected
    if not studies:
        # Outage or no new hits: no call, no admission, the corpus and snapshot stay as they are.
        result = IngestRound(round_number=round_number, attempted_studies=attempted_studies(repo),
                             corpus_id_before=corpus_before, corpus_id_after=corpus_before,
                             snapshot_id=snapshot_before.snapshot_id, screen_calls=0, seconds=0)
        return Ingested(result, snapshot_before, data_before)

    marks = [monotonic()]

    def lap() -> float:
        marks.append(monotonic())
        return round(marks[-1] - marks[-2], 3)

    screening = screen_studies(repo, model, settings, studies, round_number=round_number,
                               max_calls=limits.max_screen_calls,
                               remaining_calls=limits.max_luna_calls - ledger.calls_used())
    progress("screen", {"studies": len(studies), "calls": screening.usage.calls, "seconds": lap()})
    tries = full_text_order(search, limits.max_full_text_tries_per_round)
    statuses = []
    options = {}
    if overlap_index:
        # Record the acquisition boundary before the ordered worker drains.
        options["consumer"] = index_during_acquisition(index, None, statuses, marks.append)
    batch = acquisition.run_studies(studies, seconds=acquisition_seconds, full_text_studies=tries,
                                    full_text_target=limits.max_full_text_per_round, limit=45, **options)
    if batch.time_limit_reached or batch.corpus is None:
        raise ValueError("acquisition incomplete; resume the same job")
    progress("acquire", {"admitted": len(batch.outcomes), "tried": list(tries), "corpus_id": batch.corpus.id,
                         "seconds": round(marks[-1] - marks[-2], 3) if overlap_index else lap()})
    if not overlap_index:
        with worker_slot(repo.jobs.path):
            statuses = [index.index(outcome) for outcome in batch.outcomes]
    progress("index", {"indexed": sum(item.status == "indexed" for item in statuses), "seconds": lap()})

    corpus_after = batch.corpus.id
    if corpus_after == corpus_before:
        snapshot, data = snapshot_before, data_before
    else:
        snapshot, _ = ComparisonEngine().run(repo, corpus_after, index_config_key)
        with worker_slot(repo.jobs.path):
            data = load_comparison_input(repo, corpus_id=corpus_after, index_config_key=index_config_key)
    progress("rebuild", {"snapshot_id": snapshot.snapshot_id, "rows": len(snapshot.matrix.rows), "seconds": lap()})

    admitted = tuple(outcome.study_id for outcome in batch.outcomes)
    rows = {row.study_id: row for row in snapshot.matrix.rows}
    analysed = tuple(study_id for study_id in admitted if study_id in rows and any(
        cell.status in ANALYSED_STATUSES for cell in rows[study_id].cells.values()))
    result = IngestRound(
        round_number=round_number,
        screened=tuple(paper.study_id for paper in screening.papers if paper.status == "screened"),
        unscreened={paper.study_id: paper.reason or paper.status for paper in screening.papers
                    if paper.status != "screened"},
        admitted=admitted, cap_reached=batch.cap_reached, tried=tries,
        full_text=tuple(outcome.study_id for outcome in batch.outcomes if readable_full_text(outcome.document)),
        indexed=tuple(status.study_id for status in statuses if status.status == "indexed"),
        attempted_studies=batch.attempted_studies, analysed=analysed, corpus_id_before=corpus_before,
        corpus_id_after=corpus_after, snapshot_id=snapshot.snapshot_id, screen_calls=screening.usage.calls,
        seconds=round(monotonic() - started, 3))
    return Ingested(result, snapshot, data)
