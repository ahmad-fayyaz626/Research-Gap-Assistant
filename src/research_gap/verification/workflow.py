"""The Engine 5 controller (EV-T09): at most 2 rounds of plan, search, ingest, checks and reassessment.

Every stage replays from the ledger, so a finished job replays with zero calls and a resumed job
continues where it stopped. Each run is pinned to one versioned rule set (EV-T13, `@verification` /
`rules`), so a run recorded under earlier rules resumes under them and never mixes two. Budgets are enforced here before each stage: at most 8 Luna calls per
round and 16 in all (pending and unresolved calls count), one call always kept back for the round's
reassessment, at most `max_seconds` of persisted time, and no dispatch after a quota or payment stop.
"""

import sqlite3
from collections.abc import Callable, Sequence
from contextlib import closing, contextmanager
from pathlib import Path
from time import monotonic, sleep, time

from ..acquisition.repository import AcquisitionRepository
from ..comparison.engine import ComparisonEngine
from ..comparison.engine2_adapter import load_comparison_input
from ..comparison.repository import ComparisonRepository
from ..gaps.contracts import VerificationCheck
from ..gaps.decide import full_text_version, run_checks
from ..jobs.worker import WorkerBusy, worker_slot
from ..understanding.on_demand import EvidenceBudget, EvidenceRequest, investigate_paper
from ..understanding.preliminary import critic_studies, dashboard_screen_settings
from ..understanding.strategy_contracts import StrategyModel, StrategySettings
from .contracts import MAX_ROUNDS, MAX_TOTAL_STUDIES, RoundOutcome, VerificationLimits, VerificationResult
from . import adjudicator
from .critic import corpus_documents, run_critic, scoped_brief
from .ingest import ANALYSED_STATUSES, ingest_round
from .reconciler import Reconciler, keyword_query, starting
from .search import CriticSearch, SearchRound, attempted_studies
from .store import DOCUMENT, ELAPSED, ON_DEMAND_STRATEGY, VerificationLedger, load_fast_path

Progress = Callable[[str, dict], None]
HALTING_ERRORS = ("served_model_mismatch", "usage_unavailable", "usage_limit_exceeded", "route_not_qualified",
                  "provider_quota_or_rate_limit")
RULES_KEY = "rules"


def pin_rules(ledger: VerificationLedger, requested: str | None = None) -> str:
    """EV-T13: the rule set of this run, stored once (first write wins). A fresh run takes `requested` or the
    current rules. A run that already has round entries but no stored rule set was recorded before EV-T13,
    so it keeps the EV-T12 rules. A request that differs from the stored rules is refused."""
    stored = ledger.get(DOCUMENT, RULES_KEY)
    if stored is None:
        recorded = bool(ledger.entries(DOCUMENT, "round:"))
        version = adjudicator.LEGACY_RULES if recorded else (requested or adjudicator.CURRENT_RULES)
        if requested is not None and requested != version:
            raise ValueError(f"this run was recorded under rules {version}; it cannot continue under {requested}")
        stored = ledger.put(DOCUMENT, RULES_KEY, {"version": version})
    version = stored["version"]
    if version not in adjudicator.RULE_SETS:
        raise ValueError(f"unknown rule set {version!r}")
    if requested is not None and requested != version:
        raise ValueError(f"this run was recorded under rules {version}; it cannot continue under {requested}")
    return version


class Stop(Exception):
    """A budget, time or quota stop before a dispatching stage. The run finalizes."""

    def __init__(self, reason: str):
        super().__init__(reason)
        self.reason = reason


@contextmanager
def run_slot(database: Path):
    """One Engine 5 run per job database. Stage writes still take the short `worker_slot`, which is not
    re-entrant, so the whole run holds this separate lock instead."""
    lock_path = database.with_name(f"{database.name}.verification-lock")
    with closing(sqlite3.connect(lock_path, timeout=0, isolation_level=None)) as lock:
        try:
            lock.execute("BEGIN IMMEDIATE")
        except sqlite3.OperationalError as error:
            if error.sqlite_errorcode == sqlite3.SQLITE_BUSY:
                raise WorkerBusy("An evidence verification run is already active for this database.") from error
            raise
        try:
            yield
        finally:
            lock.rollback()


def halted(repo: AcquisitionRepository) -> bool:
    """The job-wide quota or payment stop of `StrategyStore`: no further dispatch."""
    marks = ",".join("?" * len(HALTING_ERRORS))
    with repo.jobs.connect() as db:
        return db.execute(f"""SELECT 1 FROM engine2_strategy_calls WHERE session_id=? AND job_id=?
            AND json_extract(reply, '$.error') IN ({marks}) LIMIT 1""",
                          (*repo.scope, *HALTING_ERRORS)).fetchone() is not None


def analysed_count(snapshot) -> int:
    return sum(any(cell.status in ANALYSED_STATUSES for cell in row.cells.values()) for row in snapshot.matrix.rows)


def _snapshot(repo, snapshot_id: str):
    with worker_slot(repo.jobs.path):
        snapshot = ComparisonRepository(repo).get(snapshot_id)
    if snapshot is None:
        raise ValueError(f"the recorded snapshot is missing: {snapshot_id}")
    return snapshot


def _data(repo, corpus_id: str, index_config_key: str):
    with worker_slot(repo.jobs.path):
        return load_comparison_input(repo, corpus_id=corpus_id, index_config_key=index_config_key)


def critic_priority(repo, round_number: int, examined) -> tuple[str, ...]:
    """Keep-first study order for a critic call in `round_number` (T09-19): the newest round's critic
    studies by rank (in the reassessment, the ones not yet judged), then the gaps' examined studies, then
    earlier rounds' critic studies, newest round first. `run_critic` puts cited studies before all."""
    groups = []
    for number in range(round_number, 0, -1):
        earlier = {study.id for study in critic_studies(repo, before=number)}
        group = [study.id for study in critic_studies(repo, before=number + 1) if study.id not in earlier]
        if group:
            groups.append(group)
    newest, older = (groups[0], groups[1:]) if groups else ([], [])
    return tuple(dict.fromkeys([*newest, *sorted(examined), *(study for group in older for study in group)]))


def check_list(search: SearchRound, data, revisions: dict, limit: int) -> list[VerificationCheck]:
    """New studies of the round with indexed full text: counter-query studies first, then the selection
    order. The question is that of the revision whose query found the study; the field is `findings` for
    a counter-query study and `limitations` for a supporting-query study."""
    selected = [study.id for study in search.selected]
    countered = [study for study in selected if any(hit.endswith(":counter") for hit in search.hits.get(study, ()))]
    ordered = [*countered, *(study for study in selected if study not in countered)]
    checks = []
    for study in ordered:
        version = full_text_version(data, study)
        if version is None:
            continue
        hits = search.hits.get(study, ())
        hit = next((item for item in hits if item.endswith(":counter")), hits[0] if hits else None)
        if hit is None:
            continue
        revision_id, _, side = hit.rpartition(":")
        counter = side == "counter"
        checks.append(VerificationCheck(study_id=study, version_id=version,
                                        field="findings" if counter else "limitations",
                                        question=revisions[revision_id].question,
                                        purpose="counterexample" if counter else "candidate"))
        if len(checks) == limit:
            break
    return checks


def run_verification(*, repo: AcquisitionRepository, model: StrategyModel, settings: StrategySettings,
                     acquisition, index, index_config_key: str, providers: Sequence, ranker,
                     limits: VerificationLimits = VerificationLimits(), progress: Progress = lambda stage, detail: None,
                     clock: Callable[[], float] = time, wait: Callable[[float], None] = sleep,
                     acquisition_seconds: float = 120.0, overlap_index: bool = False, adjudicate: bool = True,
                     close_refinements: bool = False, rules: str | None = None,
                     targeted_checks: bool = False) -> VerificationResult:
    """`adjudicate` (EV-O, EV-T12): every reject and retain goes to the evidence adjudicator and fails
    closed to `uncertain` unless upheld. The CLI always adjudicates; `False` keeps the critic layer alone
    (as tested by EV-T09/T10). `rules` (EV-T13; Python only, the CLI has none): the rule set of a fresh
    run; a stored run always keeps the rule set it was pinned to (`pin_rules`)."""
    fast = load_fast_path(repo)                                          # "run the fast path first"
    ledger = VerificationLedger(repo, model.identity, settings, clock=clock)
    key = "result:" + fast.gaps_key
    stored = ledger.get(DOCUMENT, key)
    if stored is not None:                                               # EV-N: replay, zero calls
        result = VerificationResult.model_validate(stored)
        progress("finish", {"status": result.status, "replayed": True, "calls": 0})
        return result
    gaps = fast.gaps
    snapshot = _snapshot(repo, gaps.snapshot_id)
    data = _data(repo, gaps.corpus_id, index_config_key)
    base = dict(session_id=repo.scope[0], job_id=repo.scope[1], gaps_key=fast.gaps_key,
                starting_corpus_id=gaps.corpus_id, starting_snapshot_id=gaps.snapshot_id, model=model.identity)
    if gaps.status in {"empty", "failed"} or not gaps.candidates:
        attempted = attempted_studies(repo)
        result = VerificationResult(**base, final_corpus_id=gaps.corpus_id, final_snapshot_id=gaps.snapshot_id,
                                    status="empty", stop_reason="no_candidates", attempted_studies=attempted,
                                    analyzed_studies=min(attempted, analysed_count(snapshot)),
                                    remaining_study_slots=MAX_TOTAL_STUDIES - attempted)
        result = VerificationResult.model_validate(ledger.put(DOCUMENT, key, result.model_dump(mode="json")))
        progress("finish", {"status": result.status, "calls": 0})
        return result
    if fast.request is None:
        raise ValueError("the discovery request of this job is missing")

    rule_set = adjudicator.RULE_SETS[pin_rules(ledger, rules)]
    reconciler = Reconciler(ledger, starting(gaps))
    examined = {bundle.revision.gap_id: bundle.metadata.examined_study_ids for bundle in gaps.candidates}
    search_engine = CriticSearch(repo, ledger, fast.request, providers, ranker, limits, clock=clock, wait=wait)
    documents = corpus_documents(repo)
    rounds: list[RoundOutcome] = []
    stop_reason = None
    last_round = 0
    critic_failed = False

    fallback_topic = None
    if targeted_checks:
        discovery = repo.jobs.view(repo.ids).discovery
        fallback_topic = next((concept for plan in discovery.plans for concept in plan.concepts), "") if discovery else ""

    def remaining() -> int:
        return max(0, limits.max_luna_calls - ledger.calls_used())

    def gate() -> None:
        """Before a dispatching stage: the quota stop and the time cap."""
        if halted(repo):
            raise Stop("provider_quota")
        if ledger.elapsed() >= limits.max_seconds:
            raise Stop("time_limit")

    def report(stage: str, round_number: int, seconds: float, **detail) -> None:
        ledger.record_stage(stage, round_number, seconds)
        progress(stage, {"round": round_number, **detail, "seconds": round(seconds, 3)})

    def brief_for(revisions, round_number):
        studies = {study for revision in revisions for study in examined.get(revision.gap_id, ())}
        brief = scoped_brief(snapshot, data, fast.idea, revisions, examined=studies,
                             critic_ids=[study.id for study in critic_studies(repo)])
        return dict(brief=brief, priority=critic_priority(repo, round_number, studies))

    # Calls kept back for the reassessment and, with adjudication, for its adjudication.
    keep = 2 if adjudicate else 1

    def chains() -> dict[str, tuple[str, ...]]:
        """Revision ID -> the evidence IDs of its gap's whole revision chain (its source studies)."""
        by_gap = {}
        for revision in reconciler.state.revisions:
            by_gap.setdefault(revision.gap_id, []).extend(revision.evidence_ids)
        return {revision.id: tuple(by_gap[revision.gap_id]) for revision in reconciler.state.revisions}

    def adjudicated(critic, max_calls: int, round_number: int):
        """EV-O: adjudicate the critic call's reject and retain decisions (fail closed). A stage whose round
        entry is already stored is never adjudicated again (EV-T13): the reconciler applies the stored
        decisions, so a resumed run makes no adjudication call for it, whatever the current prompt."""
        nonlocal critic_failed
        if not adjudicate or not any(item.decision.decision.outcome in adjudicator.ADJUDICATED
                                     for item in critic.judgements):
            return critic
        if ledger.get(DOCUMENT, f"round:{round_number}:{critic.stage}") is not None:
            return critic
        started = monotonic()
        critic = adjudicator.adjudicate(repo, model, settings, critic, data=data, chains=chains(),
                                        max_calls=max_calls, counter_query=keyword_query,
                                        snapshot_id=snapshot.snapshot_id, rules=rule_set.name,
                                        history=reconciler.state.all_adjudications())
        critic_failed |= critic.adjudication_error is not None
        report("adjudicate", round_number, monotonic() - started, of=critic.stage,
               calls=critic.adjudication_calls, upheld=sum(item.upheld for item in critic.adjudications),
               failed=sum(not item.upheld for item in critic.adjudications), error=critic.adjudication_error)
        return critic

    def searched() -> set[str]:
        return {revision for revision, value in reconciler.state.searched.items() if value}

    def judged(stage: str, round_number: int):
        """The revisions a critic call of this stage judges. Once the stage's entry is stored (a resumed
        round), these are the revisions the entry recorded, so the rebuilt call is the recorded one and
        replays with zero calls (EV-T13, D-T13-1); the reconciler applies the stored entry anyway."""
        stored = ledger.get(DOCUMENT, f"round:{round_number}:{stage}")
        if stored is None:
            return reconciler.state.active_revisions()
        return [reconciler.state.revision(raw["decision"]["revision_id"]) for raw in stored["decisions"]]

    for round_number in range(1, limits.max_rounds + 1):
        opened = ledger.get(DOCUMENT, f"round:{round_number}:opened")
        if opened is None:
            if round_number > 1:
                if not reconciler.state.active:
                    break
                if not reconciler.next_round(round_number - 1, max_rounds=limits.max_rounds,
                                             slots=MAX_TOTAL_STUDIES - attempted_studies(repo),
                                             remaining_calls=remaining()):
                    break
            if not reconciler.state.active:
                break
            try:
                gate()
            except Stop as stop:
                stop_reason = stop.reason
                break
            opened = ledger.put(DOCUMENT, f"round:{round_number}:opened", {
                "calls_before": ledger.calls_used(),
                "final_review": close_refinements and round_number == limits.max_rounds,
            })
        last_round = round_number
        outcome = ledger.get(DOCUMENT, f"round:{round_number}:outcome")
        if outcome is not None:                                          # a committed round replays
            rounds.append(RoundOutcome.model_validate(outcome))
            pinned = ledger.get(DOCUMENT, f"round:{round_number}:snapshot")
            snapshot = _snapshot(repo, pinned["snapshot_id"])
            data = _data(repo, pinned["corpus_id"], index_config_key)
            continue
        calls_before = opened["calls_before"]

        def round_left() -> int:
            return max(0, min(limits.max_calls_per_round - (ledger.calls_used() - calls_before), remaining()))

        corpus_before = data.corpus_id
        try:
            # 1. plan (1 call; one call stays back for the reassessment)
            gate()
            started = monotonic()
            active = judged("plan", round_number)
            plan = run_critic(repo, model, settings, stage="plan", round_number=round_number, revisions=active,
                              snapshot=snapshot, data=data, **brief_for(active, round_number),
                              max_calls=min(1 if targeted_checks else limits.max_calls_per_round,
                                            max(0, round_left() - 1)),
                              counter_searched=searched(), documents=documents,
                              labels=rule_set.labels, targeted_checks=targeted_checks)
            critic_failed |= plan.error is not None
            plan = adjudicated(plan, max(0, round_left() - keep), round_number)
            queries = reconciler.apply_plan(round_number, plan, query_limit=limits.max_queries_per_round,
                                            fallback_topic=fallback_topic)
            report("plan", round_number, monotonic() - started, calls=plan.calls, queries=len(queries),
                   error=plan.error, omitted=len(plan.omitted))

            # 2. search (provider calls only)
            gate()
            started = monotonic()
            revisions = {revision.id: revision for revision in reconciler.state.active_revisions()}
            search = search_engine.run(round_number, queries, revisions,
                                       seconds=max(1.0, limits.max_seconds - ledger.elapsed()))
            reconciler.mark_searched(round_number, search.counter_searched)
            report("search", round_number, monotonic() - started, provider_calls=search.provider_calls,
                   selected=len(search.selected), coverage=search.coverage)

            # 3. screen, acquire, index, rebuild (screening <= 2 calls)
            gate()
            reserve = limits.model_copy(update={"max_luna_calls": max(0, limits.max_luna_calls - keep)})
            screen_settings = dashboard_screen_settings(settings) if targeted_checks else settings
            ingested = ingest_round(repo=repo, round_number=round_number, search=search, model=model,
                                    settings=screen_settings, acquisition=acquisition, index=index,
                                    index_config_key=index_config_key, ledger=ledger, corpus_before=corpus_before,
                                    snapshot_before=snapshot, data_before=data, limits=reserve,
                                    acquisition_seconds=acquisition_seconds, overlap_index=overlap_index,
                                    progress=lambda stage, detail: report(stage, round_number,
                                                                          detail.pop("seconds"), **detail))
            snapshot, data = ingested.snapshot, ingested.data

            # 4. checks (<= 2, 2 calls each; written ahead of the first dispatch)
            gate()
            started = monotonic()
            planned = ledger.get(DOCUMENT, f"round:{round_number}:checks")
            if planned is None:
                listed = check_list(search, data, {item.id: item for item in reconciler.state.revisions},
                                    limits.max_checks_per_round)
                planned = ledger.put(DOCUMENT, f"round:{round_number}:checks",
                                     [item.model_dump(mode="json") for item in listed])
            checks = [VerificationCheck.model_validate(item) for item in planned]

            def investigate(check: VerificationCheck, calls: int):
                request = EvidenceRequest(study_id=check.study_id, version_id=check.version_id,
                                          question=check.question, field=check.field,
                                          budget=EvidenceBudget(max_calls=min(calls, 2), max_iterations=1))
                return investigate_paper(index, request, model, settings, strategy=ON_DEMAND_STRATEGY)
            budget = max(0, min(2 * limits.max_checks_per_round, round_left() - keep))
            checks = run_checks(checks, data, investigate, budget) if checks else []
            if any(item.calls or item.status == "verified" for item in checks):
                snapshot, _ = ComparisonEngine().run(repo, data.corpus_id, index_config_key)
                data = _data(repo, data.corpus_id, index_config_key)
            pinned = ledger.put(DOCUMENT, f"round:{round_number}:snapshot",
                                {"corpus_id": data.corpus_id, "snapshot_id": snapshot.snapshot_id})
            if pinned["snapshot_id"] != snapshot.snapshot_id:
                snapshot = _snapshot(repo, pinned["snapshot_id"])
            report("check", round_number, monotonic() - started, checks=len(checks),
                   calls=sum(item.calls for item in checks),
                   verified=sum(item.status == "verified" for item in checks))

            # 5. reassess every active revision on the round's final corpus (1 call)
            if halted(repo):
                raise Stop("provider_quota")
            started = monotonic()
            active = judged("reassess", round_number)
            reassess = run_critic(repo, model, settings, stage="reassess", round_number=round_number,
                                  revisions=active, snapshot=snapshot, data=data, **brief_for(active, round_number),
                                  max_calls=round_left() - (1 if adjudicate and round_left() >= 2 else 0),
                                  final_review=opened.get("final_review", False),
                                  counter_searched=searched(), documents=documents, labels=rule_set.labels,
                                  targeted_checks=targeted_checks)
            critic_failed |= reassess.error is not None
            reassess = adjudicated(reassess, round_left(), round_number)
            reconciler.apply_reassess(round_number, reassess)
            report("reassess", round_number, monotonic() - started, calls=reassess.calls, error=reassess.error,
                   omitted=len(reassess.omitted))
        except Stop as stop:
            stop_reason = stop.reason
            break

        result_round = RoundOutcome(
            round_number=round_number, queries=queries, coverage=search.coverage,
            provider_calls=search.provider_calls, hits=len(search.hits), existing_hits=len(search.existing),
            ambiguous_hits=len(search.ambiguous), new_studies_attempted=len(ingested.round.admitted),
            new_studies_analyzed=len(ingested.round.analysed), full_text_studies=ingested.round.full_text,
            corpus_id_before=corpus_before, corpus_id_after=data.corpus_id, snapshot_id_after=snapshot.snapshot_id,
            checks=tuple(checks), early_stopped_gap_ids=reconciler.state.stopped_in(round_number),
            critic_omitted={call.stage: call.omitted for call in (plan, reassess) if call.omitted},
            adjudications=tuple(reconciler.state.adjudications.get(round_number, ())),
            labels=tuple(reconciler.state.labels.get(round_number, ())),
            calls=ledger.calls_used() - calls_before,
            seconds=round(sum(item["seconds"] for item in ledger.entries(
                DOCUMENT, f"{ELAPSED}{round_number}:").values()), 3))
        rounds.append(RoundOutcome.model_validate(ledger.put(DOCUMENT, f"round:{round_number}:outcome",
                                                             result_round.model_dump(mode="json"))))

    if stop_reason is None:
        if not reconciler.state.active:
            stop_reason = "all_resolved"
        elif last_round >= limits.max_rounds:
            stop_reason = "max_rounds" if limits.max_rounds == MAX_ROUNDS else "rounds_limit"
        elif remaining() < 2:
            stop_reason = "call_cap"
        elif ledger.elapsed() >= limits.max_seconds:
            stop_reason = "time_limit"
        else:
            stop_reason = "study_cap"
    final = reconciler.finalize(data, last_round=max(last_round, 0), stop_reason=stop_reason)
    state = reconciler.state
    usage = ledger.usage()
    attempted = attempted_studies(repo)
    # Partial: stopped by time or quota, a critic call gave no usable reply, or a provider search failed
    # (EV-08: an outage is reported, never hidden behind "complete").
    searched_badly = any(value.status in {"failed", "partial"} for item in rounds for value in item.coverage.values())
    status = ("partial" if stop_reason in {"time_limit", "provider_quota"} or critic_failed or searched_badly
              else "complete")
    result = VerificationResult(
        **base, final_corpus_id=data.corpus_id, final_snapshot_id=snapshot.snapshot_id,
        revisions=tuple(state.revisions), decisions=tuple(state.decisions), final=final, rounds=tuple(rounds),
        status=status, stop_reason=stop_reason, attempted_studies=attempted,
        analyzed_studies=min(attempted, analysed_count(snapshot)), remaining_study_slots=MAX_TOTAL_STUDIES - attempted,
        model_calls=usage.calls, input_tokens=usage.input_tokens, output_tokens=usage.output_tokens,
        unresolved_calls=usage.unresolved_calls, provider_calls=sum(item.provider_calls for item in rounds),
        elapsed_seconds=round(ledger.elapsed(), 3), estimated_cost=usage.estimated_cost, rules=rule_set.name)
    result = VerificationResult.model_validate(ledger.put(DOCUMENT, key, result.model_dump(mode="json")))
    progress("finish", {"status": result.status, "stop_reason": result.stop_reason, "calls": result.model_calls,
                        "rounds": len(result.rounds)})
    return result
