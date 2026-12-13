"""Revision chain and reconciler (EV-T08).

Pure logic over validated critic judgements, plus ledger writes. The state is rebuilt from the ledger
on every start and never lives only in memory:

- `round:<r>:plan`      plan decisions, refined revisions and the round's queries;
- `round:<r>:searched`  the revisions whose counter query got a provider page (the search's `counter_searched`);
- `round:<r>:reassess`  reassessment decisions and refined revisions;
  (with EV-O adjudication, the `plan` and `reassess` entries also hold the critic's `proposed` decisions
  and the `adjudications`; the applied `decisions` are the adjudicated ones; under rule set `ev-t13`
  they also hold the `labels` maps of the stage's critic and adjudicator calls)
- `final`               the decisions made by finalization.

Each entry is written with one `put_many`. The first stored payload wins, so a replayed write is a no-op
and the state is always rebuilt from what was stored.
"""

import re
from collections.abc import Iterable
from dataclasses import dataclass, field

from ..acquisition.repository import stable_key
from ..comparison.contracts import ComparisonInput
from ..contracts import CandidateRevision, Decision
from ..discovery.planner import keyword_terms
from ..gaps.contracts import GapDiscoveryResult
from .contracts import MAX_QUERY_LENGTH, Adjudication, CallLabels, CriticDecision, CriticQuery
from .critic import CriticRound
from .store import DOCUMENT, VerificationLedger

COUNTER_FACET = "evidence that the gap is already addressed"
BUDGET_STOPS = {"budget_exhausted", "call_cap", "study_cap", "time_limit"}
# Early stops other than the budget: the user lowered `--rounds`, or the provider quota stopped dispatch.
UNREACHED_STOPS = {"rounds_limit", "provider_quota"}


def stop_code(stop_reason: str) -> str | None:
    """The reason code an early stop adds to a gap that is still active and `uncertain` at the end."""
    return "budget_exhausted" if stop_reason in BUDGET_STOPS else "not_reached" if stop_reason in UNREACHED_STOPS         else None


@dataclass
class ReconcilerState:
    revisions: list[CandidateRevision] = field(default_factory=list)
    decisions: list[CriticDecision] = field(default_factory=list)
    active: dict[str, str] = field(default_factory=dict)            # gap ID -> latest revision still in work
    resolved: dict[str, CriticDecision] = field(default_factory=dict)
    searched: dict[str, bool] = field(default_factory=dict)         # revision ID -> counter-searched with a page
    created: dict[str, tuple[int, str]] = field(default_factory=dict)   # refined revision -> (round, stage)
    final: dict[str, CriticDecision] = field(default_factory=dict)
    queries: dict[int, tuple[CriticQuery, ...]] = field(default_factory=dict)
    gap_order: list[str] = field(default_factory=list)
    adjudications: dict[int, list[Adjudication]] = field(default_factory=dict)   # round -> EV-O records
    labels: dict[int, list[CallLabels]] = field(default_factory=dict)          # round -> EV-T13 label maps

    def all_adjudications(self) -> list[Adjudication]:
        return [item for number in sorted(self.adjudications) for item in self.adjudications[number]]

    def revision(self, revision_id: str) -> CandidateRevision:
        return next(item for item in self.revisions if item.id == revision_id)

    def latest(self, gap_id: str) -> CandidateRevision:
        return [item for item in self.revisions if item.gap_id == gap_id][-1]

    def active_revisions(self) -> list[CandidateRevision]:
        return [self.revision(self.active[gap]) for gap in self.gap_order if gap in self.active]

    def history(self, gap_id: str) -> list[CriticDecision]:
        return [item for item in self.decisions if item.gap_id == gap_id]

    def stopped_in(self, round_number: int) -> tuple[str, ...]:
        return tuple(gap for gap in self.gap_order if gap in self.resolved
                     and self.resolved[gap].round_number == round_number and self.resolved[gap].stage != "finalize")


def refined_revision(old: CandidateRevision, refined: dict, corpus_id: str) -> CandidateRevision:
    """EV-06: the new revision links to the old one and starts with no decision."""
    claim, rationale, question = refined["claim"], refined["rationale"], refined["question"]
    return CandidateRevision(id=stable_key("revision", old.gap_id, claim, rationale, question, old.id),
                             gap_id=old.gap_id, previous_revision_id=old.id, corpus_id=corpus_id, claim=claim,
                             rationale=rationale, question=question, evidence_ids=tuple(refined["evidence_ids"]))


def keyword_query(revision: CandidateRevision) -> CriticQuery:
    terms = keyword_terms(revision.question)
    if len(terms) > MAX_QUERY_LENGTH:
        terms = terms[:MAX_QUERY_LENGTH].rsplit(" ", 1)[0]
    return CriticQuery(revision_id=revision.id, side="counter", terms=terms, facet=COUNTER_FACET)


def fallback_counter(revision: CandidateRevision, topic: str, round_number: int) -> CriticQuery:
    """A failed plan may trigger retrieval, never a supporting or rejecting decision."""
    skip = {"does", "do", "which", "within", "best", "provides", "using", "use", "than", "that",
            "when", "this", "from", "examined", "attempts", "complete", "compare", "compared",
            "proportion", "under", "its", "their", "between", "by", "study", "studies"}
    anchor = keyword_terms(topic).split()[:4]
    words = list(dict.fromkeys(w for w in keyword_terms(revision.question).split()
                              if w not in skip and w not in anchor))
    # Broaden the second search around the other end of the question.
    selected = words[:4] if round_number == 1 else words[-3:]
    terms = " ".join(anchor + selected)
    if not terms or len(terms) > MAX_QUERY_LENGTH:
        return keyword_query(revision)
    return CriticQuery(revision_id=revision.id, side="counter", terms=terms,
                       facet="fallback counter search from research topic and revision")


def starting(gaps: GapDiscoveryResult) -> tuple[CandidateRevision, ...]:
    """Rule 1: the first revision of every Engine 4 gap. No decision is copied from Engine 4."""
    return tuple(bundle.revision for bundle in gaps.candidates)


def _provenance(critic: CriticRound) -> dict:
    """EV-O: the critic's proposed decisions and the adjudications, stored next to the applied decisions,
    and (EV-T13) the label maps of the stage's calls. Each part is absent when empty, so the entries of
    runs without adjudication or under `ev-t12` keep their earlier form."""
    found = {}
    if critic.adjudications:
        found["proposed"] = [item.model_dump(mode="json") for item in critic.proposed]
        found["adjudications"] = [item.model_dump(mode="json") for item in critic.adjudications]
    if critic.labels:
        found["labels"] = [item.model_dump(mode="json") for item in critic.labels]
    return found


def _round_of(key: str) -> tuple[int, int]:
    match = re.fullmatch(r"round:(\d+):(plan|searched|reassess)", key)
    return (int(match[1]), ("plan", "searched", "reassess").index(match[2])) if match else (0, -1)


class Reconciler:
    def __init__(self, ledger: VerificationLedger, starting: Iterable[CandidateRevision]):
        """`starting`: the first revision of each gap, in the `GapDiscoveryResult` order (see `starting`)."""
        self.ledger = ledger
        self.starting = tuple(starting)
        if len({item.gap_id for item in self.starting}) != len(self.starting):
            raise ValueError("one starting revision per gap")
        self.state = self.load()

    # --- rebuilding ------------------------------------------------------------------------------------
    def load(self) -> ReconcilerState:
        """Rule 1, then every stored entry in round and stage order."""
        state = ReconcilerState()
        for revision in self.starting:
            state.revisions.append(revision)
            state.active[revision.gap_id] = revision.id
            state.gap_order.append(revision.gap_id)
        entries = self.ledger.entries(DOCUMENT, "round:")
        for key in sorted((key for key in entries if _round_of(key)[1] >= 0), key=_round_of):
            round_number, stage = _round_of(key)
            payload = entries[key]
            if stage == 1:
                for revision_id in payload["revisions"]:
                    state.searched[revision_id] = True
            else:
                self._apply(state, payload, round_number, ("plan", None, "reassess")[stage])
        final = self.ledger.get(DOCUMENT, "final")
        if final is not None:
            self._apply_final(state, final)
        return state

    @staticmethod
    def _apply(state: ReconcilerState, payload: dict, round_number: int, stage: str) -> None:
        for raw in payload["revisions"]:
            revision = CandidateRevision.model_validate(raw)
            if revision.id not in {item.id for item in state.revisions}:
                state.revisions.append(revision)
                state.created[revision.id] = (round_number, stage)
        for raw in payload["decisions"]:
            decision = CriticDecision.model_validate(raw)
            state.decisions.append(decision)
            gap = decision.gap_id
            if decision.decision.outcome == "reject" or (decision.decision.outcome == "retain"
                                                          and decision.stops_search):
                state.resolved[gap] = decision
                state.active.pop(gap, None)
            elif decision.decision.outcome == "refine":
                state.active[gap] = state.latest(gap).id
        if stage == "plan":
            state.queries[round_number] = tuple(CriticQuery.model_validate(raw) for raw in payload["queries"])
        state.adjudications.setdefault(round_number, []).extend(
            Adjudication.model_validate(raw) for raw in payload.get("adjudications", ()))
        state.labels.setdefault(round_number, []).extend(
            CallLabels.model_validate(raw) for raw in payload.get("labels", ()))

    @staticmethod
    def _apply_final(state: ReconcilerState, payload: dict) -> None:
        state.decisions.extend(CriticDecision.model_validate(raw) for raw in payload["added"])
        state.final = {gap: CriticDecision.model_validate(raw) for gap, raw in payload["final"].items()}

    # --- rounds ----------------------------------------------------------------------------------------
    def _write(self, key: str, payload: dict, round_number: int, stage: str) -> dict:
        if self.ledger.get(DOCUMENT, key) is not None:
            return self.ledger.get(DOCUMENT, key)        # already applied when the state was rebuilt
        stored = self.ledger.put_many([(DOCUMENT, key, payload)])[0]
        self._apply(self.state, stored, round_number, stage)
        return stored

    def apply_plan(self, round_number: int, critic: CriticRound, *,
                   query_limit: int = 6, fallback_topic: str | None = None) -> tuple[CriticQuery, ...]:
        """Rule 2. Returns the round's queries: those of `search` items and those of plan refinements,
        pointed at the new revision. A rejected gap gets none."""
        if critic.stage != "plan" or critic.round_number != round_number:
            raise ValueError("not this round's plan")
        stored = self.ledger.get(DOCUMENT, f"round:{round_number}:plan")
        if stored is not None:
            return self.state.queries[round_number]
        self._check_covers(critic, round_number)
        revisions, decisions, queries = [], [], []
        for judgement in critic.judgements:
            decision = judgement.decision
            decisions.append(decision.model_dump(mode="json"))
            outcome = decision.decision.outcome
            if outcome == "reject":
                continue
            if outcome == "refine":
                new = refined_revision(judgement.revision, judgement.refined, decision.decision.corpus_id)
                revisions.append(new.model_dump(mode="json"))
                retargeted = [query.model_copy(update={"revision_id": new.id}) for query in judgement.queries]
                if not any(query.side == "counter" for query in retargeted):
                    retargeted.insert(0, keyword_query(new))
                queries.extend(retargeted)
            elif (fallback_topic is not None and outcome == "uncertain"
                  and not any(q.side == "counter" for q in judgement.queries)):
                queries.append(fallback_counter(judgement.revision, fallback_topic, round_number))
            else:
                queries.extend(judgement.queries)
        # Allocate one counter search per revision before optional supporting searches.
        if len(queries) > query_limit:
            queries = sorted(queries, key=lambda query: query.side != "counter")[:query_limit]
        self._write(f"round:{round_number}:plan", {
            "revisions": revisions, "decisions": decisions,
            "queries": [query.model_dump(mode="json") for query in queries], **_provenance(critic)},
            round_number, "plan")
        return self.state.queries[round_number]

    def mark_searched(self, round_number: int, revision_ids) -> None:
        """Record the round's counter-searched revisions (the search's `counter_searched`). The first stored
        list of a round wins."""
        stored = self.ledger.put(DOCUMENT, f"round:{round_number}:searched", {"revisions": sorted(revision_ids)})
        for revision_id in stored["revisions"]:
            self.state.searched[revision_id] = True

    def apply_reassess(self, round_number: int, critic: CriticRound) -> None:
        """Rule 3: every active revision gets a decision on the round's final corpus."""
        if critic.stage != "reassess" or critic.round_number != round_number:
            raise ValueError("not this round's reassessment")
        if self.ledger.get(DOCUMENT, f"round:{round_number}:reassess") is not None:
            return
        self._check_covers(critic, round_number)
        revisions, decisions = [], []
        for judgement in critic.judgements:
            decision = judgement.decision
            decisions.append(decision.model_dump(mode="json"))
            if decision.decision.outcome == "refine":
                new = refined_revision(judgement.revision, judgement.refined, decision.decision.corpus_id)
                revisions.append(new.model_dump(mode="json"))
        self._write(f"round:{round_number}:reassess", {"revisions": revisions, "decisions": decisions,
                                                         **_provenance(critic)}, round_number, "reassess")

    def _check_covers(self, critic: CriticRound, round_number: int) -> None:
        judged = [item.revision.id for item in critic.judgements]
        expected = [item.id for item in self.state.active_revisions()]
        if sorted(judged) != sorted(expected):
            raise ValueError("a critic call must judge exactly the active revisions")
        corpora = {item.decision.decision.corpus_id for item in critic.judgements}
        if len(corpora) > 1:
            raise ValueError("one critic call decides on one corpus")
        if any(item.decision.round_number != round_number for item in critic.judgements):
            raise ValueError("a decision belongs to another round")

    def next_round(self, round_number: int, *, max_rounds: int, slots: int, remaining_calls: int) -> bool:
        """Rule 5."""
        active = self.state.active_revisions()
        unsearched = any(not self.state.searched.get(item.id) for item in active)
        return bool(active) and round_number < max_rounds and (slots >= 1 or unsearched) and remaining_calls >= 2

    # --- finalization ----------------------------------------------------------------------------------
    def finalize(self, final: ComparisonInput, *, last_round: int, stop_reason: str) -> dict[str, CriticDecision]:
        """Rule 6. One final decision per gap, on `final.corpus_id`, for the gap's latest revision."""
        stored = self.ledger.get(DOCUMENT, "final")
        if stored is not None:
            return self.state.final
        corpus_id = final.corpus_id
        known = {span.evidence_id for study in final.studies for claim in study.claims
                 for span in claim.citations if span.resolved}
        known |= {item.span.evidence_id for study in final.studies for item in study.observations}
        added, result = [], {}
        for gap in self.state.gap_order:
            latest = self.state.latest(gap)
            own = [item for item in self.state.decisions if item.decision.revision_id == latest.id]
            on_final = [item for item in own if item.decision.corpus_id == corpus_id
                        and "needs_search" not in item.reason_codes]
            if on_final:
                decision = on_final[-1]
                code = stop_code(stop_reason)
                if (gap in self.state.active and decision.decision.outcome == "uncertain" and code
                        and code not in decision.reason_codes):
                    # Still in work when the run stopped early: say so, on a finalize-stage copy.
                    decision = decision.model_copy(update={"round_number": last_round, "stage": "finalize",
                                                           "reason_codes": (*decision.reason_codes, code)})
                    added.append(decision)
                result[gap] = decision
                continue
            resolved = self.state.resolved.get(gap)
            if resolved is not None and resolved.decision.revision_id == latest.id:
                cited = (*resolved.decision.supporting_ids, *resolved.decision.conflicting_ids)
                if not set(cited) <= known:                                   # EV-05, checked again
                    raise ValueError(f"the evidence of {gap} does not resolve in the final corpus")
                # Keep the earlier codes (e.g. adjudicated, counter_search_bounded); add carried_forward once.
                codes = tuple(dict.fromkeys((*resolved.reason_codes, "carried_forward")))
                decision = resolved.model_copy(update={
                    "decision": resolved.decision.model_copy(update={"corpus_id": corpus_id}),
                    "round_number": last_round, "stage": "finalize", "reason_codes": codes})
            else:
                if latest.id in self.state.created and self.state.created[latest.id][1] == "reassess" and not own:
                    code, reason = "refined_without_recheck", "The refined revision was not checked again."
                elif stop_reason in BUDGET_STOPS:
                    code, reason = "budget_exhausted", "The budget ran out before this revision was decided."
                elif not self.state.searched.get(latest.id):
                    code, reason = "search_outage", "No search for this revision returned a page."
                else:
                    code, reason = "not_reached", "The run stopped before this revision was decided."
                decision = CriticDecision(
                    decision=Decision(revision_id=latest.id, corpus_id=corpus_id, outcome="uncertain", reason=reason),
                    gap_id=gap, round_number=last_round, stage="finalize", evidence_tier=None, reason_codes=(code,))
            added.append(decision)
            result[gap] = decision
        payload = {"added": [item.model_dump(mode="json") for item in added],
                   "final": {gap: item.model_dump(mode="json") for gap, item in result.items()}}
        stored = self.ledger.put_many([(DOCUMENT, "final", payload)])[0]
        self._apply_final(self.state, stored)
        return self.state.final
