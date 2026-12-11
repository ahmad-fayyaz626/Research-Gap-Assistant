"""Decision-first Engine 4: brief → reasoner → validation → targeted verification → final tiers.

The final verdict is computed here, deterministically, from the validated reply, the verification
results and the rebuilt Engine 3 snapshot:

* *not novel* needs a valid counterexample. Its tier is `verified` when every cited record is a
  verified claim or its on-demand check verifies it; otherwise `abstract`.
* each gap candidate is aggregated from Engine 3's gap checks on its cited (study, version, field)
  contributors. A contributor reaches `verified_basis` only through evidence of this candidate: a
  cited verified claim or a verified check asked for this candidate. Two distinct studies with
  `verified_basis` give `established` (architecture rule); otherwise the candidate is tentative.
"""

from time import monotonic
from typing import Callable

from ..acquisition.repository import AcquisitionRepository, stable_key
from ..comparison.contracts import ComparisonInput, ComparisonSnapshot, GapCheck
from ..comparison.gaps import aggregate_gap_support, gap_check
from ..jobs.worker import worker_slot
from ..understanding.on_demand import EvidenceResult
from ..understanding.strategy_contracts import StrategyModel, StrategySettings
from ..understanding.strategy_store import StrategyStore
from .brief import build_brief
from .contracts import (MAX_VERIFICATION_CALLS, Candidate, Contributor, DecisionResult, StageUsage,
                        VerificationCheck)
from .reasoner import DECISION_REVISION, decide
from .validator import Draft, validate_reply

Investigate = Callable[[VerificationCheck, int], EvidenceResult]
Rebuild = Callable[[], tuple[ComparisonSnapshot, ComparisonInput]]


def full_text_version(data: ComparisonInput, study_id: str) -> str | None:
    """The version Engine 2's on-demand reader can read: the acquired, parsed full text."""
    study = next((item for item in data.studies if item.study_id == study_id), None)
    if study is None:
        return None
    return next((item.version_id for item in study.versions if "acquired" in item.roles
                 and item.availability == "full_text" and item.parsing in {"parsed", "partial"}), None)


def run_checks(checks: list[VerificationCheck], data: ComparisonInput, investigate: Investigate,
               budget: int = MAX_VERIFICATION_CALLS) -> list[VerificationCheck]:
    """Run checks in order within a shared call budget, each on the study's readable full-text
    version. A request needs at least two calls (read and verify), so a smaller remainder skips."""
    done, remaining = [], budget
    for check in checks:
        version = full_text_version(data, check.study_id)
        reason = "no_indexed_full_text" if version is None else "verification_budget" if remaining < 2 else None
        if reason is not None:
            done.append(check.model_copy(update={"status": "skipped", "reason": reason}))
            continue
        check = check.model_copy(update={"version_id": version})
        result = investigate(check, min(3, remaining))
        remaining -= result.calls
        done.append(check.model_copy(update={
            "status": result.status, "reason": result.reason, "claim": result.claim, "calls": result.calls,
            "verdict": result.verdict,
            "quotes": tuple(item.quote for item in result.citations),
            "pages": tuple(item.page for item in result.citations)}))
    return done


def confirmed(check: VerificationCheck | None) -> bool:
    """A fully supported on-demand claim (DF-07)."""
    return check is not None and check.status == "verified" and check.verdict == "fully_supported"


def _contributors(snapshot: ComparisonSnapshot, candidate: Candidate, index: int,
                  checks: list[VerificationCheck]) -> tuple[tuple[Contributor, ...], list[GapCheck]]:
    verified = [item for item in checks if item.candidate_index == index and confirmed(item)]
    keys = dict.fromkeys([*((ref.study_id, ref.version_id, ref.field) for ref in candidate.evidence),
                          *((item.study_id, item.version_id, item.field) for item in verified)])
    contributors, results = [], []
    for study_id, version_id, field in keys:
        result = gap_check(snapshot, study_id, version_id, (field,), "hypothesis")
        own = (any(ref.tier == "verified" for ref in candidate.evidence
                   if (ref.study_id, ref.field) == (study_id, field))
               or any((item.study_id, item.field) == (study_id, field) for item in verified))
        if result.strength == "verified_basis" and not own:
            result = result.model_copy(update={"strength": "tentative"})
            reason = "verified_for_another_question"
        else:
            reason = result.reason
        results.append(result)
        contributors.append(Contributor(study_id=study_id, version_id=version_id, field=field,
                                        strength=result.strength, reason=reason))
    return tuple(contributors), results


def finalize(draft: Draft, checks: list[VerificationCheck], snapshot: ComparisonSnapshot) -> dict:
    rejected = list(draft.rejected)
    if draft.verdict == "not_novel":
        example = draft.counterexample
        check = next((item for item in checks if item.purpose == "counterexample"), None)
        tier = "verified" if example.tier == "verified" or confirmed(check) else "abstract"
        return dict(verdict="not_novel", evidence_tier=tier, rejected=rejected,
                    counterexample=example.model_copy(update={"check": check, "tier": tier}))
    if draft.verdict != "gap_candidates":
        return dict(verdict="insufficient_evidence", rejected=rejected)
    candidates = []
    for index, candidate in enumerate(draft.candidates):
        own = [item for item in checks if item.candidate_index == index]
        contributors, results = _contributors(snapshot, candidate, index, checks)
        support = aggregate_gap_support(results)
        if support == "insufficient":
            rejected.append(f"candidate{index + 1}:insufficient_support")
            continue
        candidates.append(candidate.model_copy(update={"checks": tuple(own), "contributors": contributors,
                                                       "support": support}))
    if not candidates:
        return dict(verdict="insufficient_evidence", rejected=rejected)
    established = any(item.support == "established" for item in candidates)
    return dict(verdict="gap_established" if established else "gap_tentative",
                evidence_tier="verified" if established else "abstract", candidates=tuple(candidates),
                rejected=rejected)


def _ledger_tokens(repo: AcquisitionRepository, strategy: str) -> tuple[int, int]:
    """Input and output tokens settled in the shared ledger for one strategy of this job."""
    with repo.jobs.connect() as db:
        if db.execute("SELECT 1 FROM sqlite_master WHERE name='engine2_strategy_calls'").fetchone() is None:
            return 0, 0
        row = db.execute("""SELECT COALESCE(SUM(json_extract(reply, '$.input_tokens')), 0),
                                   COALESCE(SUM(json_extract(reply, '$.output_tokens')), 0)
                            FROM engine2_strategy_calls WHERE session_id=? AND job_id=? AND strategy=?
                            AND reply IS NOT NULL""", (*repo.scope, strategy)).fetchone()
    return int(row[0]), int(row[1])


def make_decision(*, repo: AcquisitionRepository, idea: str, snapshot: ComparisonSnapshot, data: ComparisonInput,
                  model: StrategyModel, settings: StrategySettings, investigate: Investigate, rebuild: Rebuild,
                  screened: tuple[str, ...] = (), unscreened: tuple[str, ...] = (),
                  call_budget: int | None = None) -> DecisionResult:
    """Decide once per (idea, snapshot). A committed decision replays with zero calls.

    `call_budget`, when given, bounds the decision call and its checks together: the checks get at
    most `MAX_VERIFICATION_CALLS` and never more than the budget minus the decision's own calls. The
    reasoner call itself always runs."""
    key = "result:" + stable_key(idea, snapshot.snapshot_id)
    config = stable_key(DECISION_REVISION, model.identity, settings.model_dump_json())
    with worker_slot(repo.jobs.path):
        saved = StrategyStore(repo, "decision", config, settings).plan("@decision", key)
    if saved is not None:
        return DecisionResult.model_validate(saved)

    brief = build_brief(snapshot, data, idea, screened)
    outcome = decide(repo, model, settings, brief)
    stages = [StageUsage(stage="decision", calls=outcome.calls, input_tokens=outcome.input_tokens,
                         output_tokens=outcome.output_tokens, seconds=outcome.seconds)]
    draft = validate_reply(outcome.reply, brief) if outcome.reply else Draft(
        verdict="insufficient_evidence", rejected=[f"reasoner:{outcome.error}"])

    started = monotonic()
    before = _ledger_tokens(repo, "on_demand")
    budget = MAX_VERIFICATION_CALLS if call_budget is None else max(
        0, min(MAX_VERIFICATION_CALLS, call_budget - outcome.calls))
    checks = run_checks(draft.checks, data, investigate, budget)
    after = _ledger_tokens(repo, "on_demand")
    final_snapshot = snapshot
    if any(item.calls for item in checks):
        final_snapshot, _ = rebuild()
    stages.append(StageUsage(stage="verification", calls=sum(item.calls for item in checks),
                             input_tokens=after[0] - before[0], output_tokens=after[1] - before[1],
                             seconds=round(monotonic() - started, 2)))

    result = DecisionResult(
        session_id=snapshot.session_id, job_id=snapshot.job_id, idea=idea, rationale=draft.rationale,
        screened_study_ids=screened, unscreened_study_ids=unscreened, initial_snapshot_id=snapshot.snapshot_id,
        final_snapshot_id=final_snapshot.snapshot_id, corpus_id=final_snapshot.corpus_id, model=model.identity,
        stages=tuple(stages), **finalize(draft, checks, final_snapshot))
    with worker_slot(repo.jobs.path):
        stored = StrategyStore(repo, "decision", config, settings).plan("@decision", key, result.model_dump(mode="json"))
    return DecisionResult.model_validate(stored)
