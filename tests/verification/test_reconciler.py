"""EV-T08: the revision chain and the reconciler (EV-04, EV-06, EV-07, EV-08, EV-H(4), EV-N)."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from research_gap.comparison.engine import ComparisonEngine
from research_gap.contracts import CandidateRevision
from research_gap.gaps.brief import build_brief
from research_gap.understanding.preliminary import critic_studies
from research_gap.verification.contracts import CriticItemReply, VerificationResult
from research_gap.verification.critic import CriticRound, scoped_brief, validate_items
from research_gap.verification.reconciler import Reconciler, starting
from research_gap.verification.store import DOCUMENT, VerificationLedger, load_fast_path

from comparison.direct import edge_latency_input
from verification import fixtures
from verification.harness import Engine5Job


def item(number, outcome, supporting=(), conflicting=(), queries=(), refined=None,
         reason="Judged on the cited evidence."):
    refined = refined or {}
    return CriticItemReply(revision=number, outcome=outcome, supporting=tuple(supporting),
                           conflicting=tuple(conflicting), reason=reason, refined_claim=refined.get("claim"),
                           refined_rationale=refined.get("rationale"), refined_question=refined.get("question"),
                           queries=tuple(queries))


class Flow:
    """Feeds scripted critic items through the real validator into the reconciler."""

    def __init__(self, e5: Engine5Job, script=None):
        self.e5, self.job = e5, e5.job
        self.script = fixtures.script(script) if script else None
        self.reconciler = Reconciler(e5.ledger, starting(load_fast_path(e5.repo).gaps))
        self.snapshot, self.data = self.job.snapshot, self.job.data
        self.names = {revision.id: label for label, revision in self.job.revisions.items()}

    @property
    def state(self):
        return self.reconciler.state

    def labels(self) -> dict[str, str]:
        return {**self.job.labels, **{self.e5.label(study.id): study.id for study in critic_studies(self.e5.repo)}}

    def brief(self):
        revisions = self.state.active_revisions()
        return scoped_brief(self.snapshot, self.data, self.job.idea, revisions,
                            critic_ids=[study.id for study in critic_studies(self.e5.repo)])

    def name(self, revision_id: str) -> str:
        return self.names[revision_id]

    def convert(self, entries, brief):
        """Script entries -> reply items numbered by the active revisions; refined revisions get a prime."""
        numbers = {self.name(revision.id): number for number, revision in enumerate(self.state.active_revisions(), 1)}
        labels = self.labels()

        def alias(ref):
            if "alias" in ref:
                return ref["alias"]
            ref = {key: value for key, value in ref.items() if key != "tier"}   # the tier is computed, not given
            return fixtures.resolve_ref(brief, labels, ref).alias
        return [item(numbers[entry["gap"]], entry["outcome"], [alias(ref) for ref in entry["supporting"]],
                     [alias(ref) for ref in entry["conflicting"]], entry["queries"], entry.get("refined"),
                     entry["reason"]) for entry in entries]

    def judge(self, stage, round_number, entries):
        brief = self.brief()
        revisions = self.state.active_revisions()
        judgements, rejected = validate_items(
            self.convert(entries, brief), stage=stage, round_number=round_number, revisions=revisions, brief=brief,
            data=self.data, counter_searched={key for key, value in self.state.searched.items() if value})
        return CriticRound(stage, round_number, tuple(judgements), tuple(rejected))

    def plan(self, round_number, entries=None):
        entries = entries if entries is not None else self.script["rounds"][round_number - 1]["plan"]
        queries = self.reconciler.apply_plan(round_number, self.judge("plan", round_number, entries))
        self._name_new()
        return queries

    def reassess(self, round_number, entries=None):
        entries = entries if entries is not None else self.script["rounds"][round_number - 1]["reassess"]
        self.reconciler.apply_reassess(round_number, self.judge("reassess", round_number, entries))
        self._name_new()

    def _name_new(self):
        for revision in self.state.revisions:
            if revision.id not in self.names:
                self.names[revision.id] = self.name(revision.previous_revision_id) + "'"

    def search_and_ingest(self, round_number, queries):
        revisions = {revision.id: revision for revision in self.state.revisions}
        search = self.e5.search(queries, round_number=round_number, revisions=revisions)
        self.reconciler.mark_searched(round_number, search.counter_searched)
        ingested = self.e5.ingest(search, round_number=round_number, corpus_before=self.data.corpus_id,
                                  snapshot_before=self.snapshot, data_before=self.data)
        self.snapshot, self.data = ingested.snapshot, ingested.data
        return search, ingested

    def final(self):
        return {self.name(self.state.latest(gap).id): decision for gap, decision in self.state.final.items()}


class Case(TestCase):
    script = "S1-four-outcomes"

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.e5 = Engine5Job(self.directory)
        self.flow = Flow(self.e5, self.script)
        self.job = self.e5.job

    def alias(self, study, field, quote):
        return fixtures.resolve_ref(self.flow.brief(), self.job.labels,
                                    {"study": study, "field": field, "quote_contains": quote}).alias

    def entry(self, gap, outcome, supporting=(), conflicting=(), queries=(), refined=None):
        ref = {"A": ("limitations", "did not measure energy"), "B": ("limitations", "only English keywords"),
               "C": ("limitations", "English keywords only"), "D": ("limitations", "background noise was not"),
               "E": ("limitations", "Long-term deployment"), "F": ("limitations", "Communication cost per round")}
        refs = lambda studies: [{"study": s, "field": ref[s][0], "quote_contains": ref[s][1]} for s in studies]
        return {"gap": gap, "outcome": outcome, "supporting": refs(supporting), "conflicting": refs(conflicting),
                "queries": [{"side": "counter", "terms": f"terms {gap}", "facet": "evidence"} for _ in queries],
                "refined": refined, "reason": "Judged on the cited evidence."}

    def searched_all(self, round_number=1):
        self.flow.reconciler.mark_searched(round_number,
                                           [revision.id for revision in self.flow.state.active_revisions()])

    def outcomes(self, gap_label):
        gap = self.job.revisions[gap_label].gap_id
        return [(self.flow.name(item.decision.revision_id), item.stage, item.decision.outcome, list(item.reason_codes))
                for item in self.flow.state.history(gap)]


REFINED = {"claim": "Within the examined studies, robustness of federated keyword spotting to background noise "
                    "below 10 dB SNR is not evaluated.",
           "rationale": "Noise is evaluated only at 10 dB SNR and above.",
           "question": "How robust is federated keyword spotting to background noise below 10 dB SNR?"}


class EdgeLatencyTrace(TestCase):
    def test_ev_v01_trace(self):  # T08-1
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        e5 = Engine5Job(directory)
        raw = json.loads((fixtures.DATASET.parent / "edge-latency-v1.json").read_text(encoding="utf-8"))
        revision = CandidateRevision(**raw["revisions"][0])
        reconciler = Reconciler(e5.ledger, [revision])
        idea = "latency of the benchmark on a Raspberry Pi 4"

        def judged(stage, corpus, reply, searched=()):
            data = edge_latency_input(corpus)
            brief = build_brief(ComparisonEngine().assemble(data), data, idea)
            alias = {evidence_id: ref.alias for ref in brief.evidence for evidence_id in ref.evidence_ids}
            judgements, _ = validate_items([reply(alias)], stage=stage, round_number=1, revisions=[revision],
                                           brief=brief, data=data, counter_searched=searched)
            return CriticRound(stage, 1, tuple(judgements)), brief, data
        plan, _, _ = judged("plan", "starting-v1", lambda alias: item(
            1, "search", [alias["reported-limitation"]],
            queries=[{"side": "counter", "terms": "Raspberry Pi 4 inference latency", "facet": "addressed"}]))
        queries = reconciler.apply_plan(1, plan)
        self.assertEqual([query.revision_id for query in queries], ["gap-v1"])
        reconciler.mark_searched(1, ["gap-v1"])
        reassess, brief, data = judged("reassess", "expanded-v2", lambda alias: item(
            1, "reject", conflicting=[alias["known-counterexample"]]), searched={"gap-v1"})
        reconciler.apply_reassess(1, reassess)
        history = [(item.decision.outcome, item.decision.corpus_id, item.reason_codes)
                   for item in reconciler.state.history("latency-gap")]
        self.assertEqual(history, [("uncertain", "starting-v1", ("needs_search",)), ("reject", "expanded-v2", ())])
        self.assertFalse(reconciler.next_round(1, max_rounds=2, slots=30, remaining_calls=10))
        final = reconciler.finalize(data, last_round=1, stop_reason="all_resolved")["latency-gap"]
        self.assertEqual((final.decision.outcome, final.decision.corpus_id, final.stage, final.reason_codes),
                         ("reject", "expanded-v2", "reassess", ()))
        quote = next(entry["quote"] for entry in raw["passages"] if entry["id"] == "known-counterexample")
        cited = [ref for ref in brief.evidence if set(ref.evidence_ids) & set(final.decision.conflicting_ids)]
        self.assertEqual([ref.study_id for ref in cited], ["counterexample"])
        self.assertIn(quote, cited[0].quotes)


class ChainTests(Case):
    def test_refine_creates_a_linked_revision_without_a_decision(self):  # T08-2
        self.flow.plan(1, [self.entry(gap, "search", [], queries=[1]) for gap in ("G1", "G2", "G3", "G4", "G5")])
        self.searched_all()
        self.flow.reassess(1, [self.entry("G3", "refine", ["D"], refined=REFINED),
                               *(self.entry(gap, "uncertain", []) for gap in ("G1", "G2", "G4", "G5"))])
        old = self.job.revisions["G3"]
        new = self.flow.state.latest(old.gap_id)
        self.assertEqual((new.previous_revision_id, new.gap_id, new.corpus_id, new.claim),
                         (old.id, old.gap_id, self.job.corpus_id, REFINED["claim"]))
        self.assertEqual(self.flow.state.active[old.gap_id], new.id)
        self.assertEqual([item.decision.outcome for item in self.flow.state.decisions
                          if item.decision.revision_id == old.id], ["uncertain", "refine"])
        self.assertEqual([item for item in self.flow.state.decisions if item.decision.revision_id == new.id], [])
        self.assertEqual(self.outcomes("G3")[-1], ("G3", "reassess", "refine", []))

    def test_a_late_refine_is_final_uncertain_and_inherits_nothing(self):  # T08-3 (S6)
        flow = Flow(self.e5, "S6-refine-late")
        script = fixtures.script("S6-refine-late")["rounds"]
        gaps = ("G1", "G2", "G3", "G4", "G5")
        flow.plan(1, [self.entry(gap, "search", [], queries=[1]) for gap in gaps])
        self.flow = flow
        self.searched_all()
        late = next(entry for entry in script[0]["reassess"] if entry["gap"] == "G3")
        flow.reassess(1, [self.entry("G3", "refine", ["D"], refined=late["refined"]),
                          *(self.entry(gap, "uncertain", []) for gap in ("G1", "G2", "G4", "G5"))])
        flow.plan(2, [self.entry(name, "search", [], queries=[1]) for name in ("G1", "G2", "G3'", "G4", "G5")])
        self.searched_all(2)
        second = next(entry for entry in script[1]["reassess"] if entry["gap"] == "G3'")
        flow.reassess(2, [self.entry("G3'", "refine", ["D"], refined=second["refined"]),
                          *(self.entry(gap, "uncertain", []) for gap in ("G1", "G2", "G4", "G5"))])
        final = flow.reconciler.finalize(self.job.data, last_round=2, stop_reason="max_rounds")
        gap = self.job.revisions["G3"].gap_id
        chain = [flow.name(revision.id) for revision in flow.state.revisions if revision.gap_id == gap]
        self.assertEqual(chain, ["G3", "G3'", "G3''"])
        self.assertEqual((flow.name(final[gap].decision.revision_id), final[gap].decision.outcome,
                          final[gap].reason_codes, final[gap].evidence_tier),
                         ("G3''", "uncertain", ("refined_without_recheck",), None))
        self.assertEqual(final[gap].decision.supporting_ids, ())

    def test_plan_reject_resolves_before_search_and_drops_queries(self):  # T08-7
        queries = self.flow.plan(1, [self.entry("G1", "reject", [], ["D"], queries=[1]),
                                     *(self.entry(gap, "search", [], queries=[1]) for gap in ("G2", "G3", "G4", "G5"))])
        g1 = self.job.revisions["G1"]
        self.assertNotIn(g1.id, {query.revision_id for query in queries})
        self.assertEqual(len(queries), 4)
        self.assertEqual(self.flow.state.resolved[g1.gap_id].decision.outcome, "reject")
        self.assertNotIn(g1.gap_id, self.flow.state.active)

    def test_plan_refine_is_searched_in_the_same_round(self):  # T08-8
        keep = {"side": "counter", "terms": "low SNR keyword spotting", "facet": "addressed"}
        entries = [{**self.entry("G3", "refine", ["D"], refined=REFINED), "queries": [keep]},
                   self.entry("G4", "refine", ["E"], refined={"claim": "Within the examined studies, deployment "
                                                              "beyond one month is not evaluated.",
                                                              "rationale": "Narrower.",
                                                              "question": "How does keyword spotting behave after "
                                                                          "months of deployment?"}),
                   *(self.entry(gap, "search", [], queries=[1]) for gap in ("G1", "G2", "G5"))]
        queries = self.flow.plan(1, entries)
        g3 = self.flow.state.latest(self.job.revisions["G3"].gap_id)
        g4 = self.flow.state.latest(self.job.revisions["G4"].gap_id)
        by_revision = {}
        for query in queries:
            by_revision.setdefault(query.revision_id, []).append(query)
        self.assertEqual([query.terms for query in by_revision[g3.id]], ["low SNR keyword spotting"])
        self.assertEqual([(query.side, query.terms) for query in by_revision[g4.id]],
                         [("counter", "does keyword spotting behave after months deployment")])
        self.assertNotIn(self.job.revisions["G3"].id, by_revision)
        self.assertEqual(self.flow.state.active[g3.gap_id], g3.id)


class StopTests(Case):
    def round_one(self, reassess):
        gaps = ("G1", "G2", "G3", "G4", "G5")
        self.flow.plan(1, [self.entry(gap, "search", [], queries=[1]) for gap in gaps])
        self.searched_all()
        self.flow.reassess(1, reassess)

    def test_a_weak_retain_keeps_the_gap_active(self):  # T08-6
        self.round_one([self.entry("G2", "retain", ["C"]),
                        *(self.entry(gap, "uncertain", []) for gap in ("G1", "G3", "G4", "G5"))])
        g2 = self.job.revisions["G2"]
        decision = self.flow.state.history(g2.gap_id)[-1]
        self.assertEqual((decision.decision.outcome, decision.evidence_tier, decision.stops_search),
                         ("retain", "abstract", False))
        self.assertIn(g2.gap_id, self.flow.state.active)
        self.assertTrue(self.flow.reconciler.next_round(1, max_rounds=2, slots=20, remaining_calls=8))

    def test_the_next_round_rule(self):  # T08-12
        self.round_one([self.entry("G4", "uncertain", []),
                        *(self.entry(gap, "reject", [], ["D"]) for gap in ("G1", "G2", "G3", "G5"))])
        rule = self.flow.reconciler.next_round
        self.assertTrue(rule(1, max_rounds=2, slots=1, remaining_calls=2))
        self.assertFalse(rule(1, max_rounds=2, slots=1, remaining_calls=1))
        self.assertFalse(rule(2, max_rounds=2, slots=10, remaining_calls=8))
        self.assertFalse(rule(1, max_rounds=2, slots=0, remaining_calls=8))     # G4 was searched
        g4 = self.job.revisions["G4"].id
        self.flow.state.searched.pop(g4)
        self.assertTrue(rule(1, max_rounds=2, slots=0, remaining_calls=8))      # an unsearched active revision
        other = Engine5Job(Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))))
        self.flow = Flow(other, self.script)
        self.round_one([self.entry(gap, "reject", [], ["D"]) for gap in ("G1", "G2", "G3", "G4", "G5")])
        self.assertFalse(self.flow.reconciler.next_round(1, max_rounds=2, slots=10, remaining_calls=8))

    def test_finalize_carries_forward_and_marks_the_budget(self):  # T08-9, T08-10
        self.round_one([self.entry("G4", "uncertain", ["E"]), self.entry("G2", "retain", ["B", "C"]),
                        *(self.entry(gap, "reject", [], ["D"]) for gap in ("G1", "G3", "G5"))])
        advanced = self.job.data.model_copy(update={"corpus_id": "corpus-after-round-2"})
        final = self.flow.reconciler.finalize(advanced, last_round=2, stop_reason="budget_exhausted")
        for label in ("G1", "G2", "G3", "G5"):
            decision = final[self.job.revisions[label].gap_id]
            earlier = self.flow.state.resolved[decision.gap_id]
            self.assertEqual((decision.stage, decision.reason_codes, decision.decision.corpus_id),
                             ("finalize", ("carried_forward",), "corpus-after-round-2"))
            self.assertEqual((decision.decision.outcome, decision.decision.supporting_ids,
                              decision.decision.conflicting_ids, decision.evidence_tier, decision.stops_search),
                             (earlier.decision.outcome, earlier.decision.supporting_ids,
                              earlier.decision.conflicting_ids, earlier.evidence_tier, earlier.stops_search))
            self.assertIn(decision, self.flow.state.decisions)
        g4 = final[self.job.revisions["G4"].gap_id]
        self.assertEqual((g4.decision.outcome, g4.reason_codes, g4.decision.corpus_id),
                         ("uncertain", ("budget_exhausted",), "corpus-after-round-2"))

    def test_an_early_stop_marks_the_active_uncertain_gaps(self):  # T08-10 (decided on the final corpus)
        self.round_one([self.entry("G4", "uncertain", ["E"]), self.entry("G2", "retain", ["C"]),
                        *(self.entry(gap, "reject", [], ["D"]) for gap in ("G1", "G3", "G5"))])
        final = self.flow.reconciler.finalize(self.job.data, last_round=1, stop_reason="time_limit")
        g4 = final[self.job.revisions["G4"].gap_id]
        self.assertEqual((g4.decision.outcome, g4.stage, g4.reason_codes), ("uncertain", "finalize",
                                                                            ("budget_exhausted",)))
        g2 = final[self.job.revisions["G2"].gap_id]            # a weak retain stays a retain
        self.assertEqual((g2.decision.outcome, g2.stage, g2.reason_codes), ("retain", "reassess", ()))
        g1 = final[self.job.revisions["G1"].gap_id]            # resolved gaps are not marked
        self.assertEqual((g1.stage, g1.reason_codes), ("reassess", ()))
        other = Engine5Job(Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))))
        self.flow = Flow(other, self.script)
        self.round_one([self.entry(gap, "uncertain", []) for gap in ("G1", "G2", "G3", "G4", "G5")])
        final = self.flow.reconciler.finalize(other.job.data, last_round=1, stop_reason="rounds_limit")
        self.assertEqual({item.reason_codes for item in final.values()}, {("not_reached",)})
        # After a natural end (`max_rounds`) the same decisions keep no code: S1's G4 in FourOutcomes.

    def test_carrying_forward_rechecks_the_evidence(self):  # T08-9 (EV-05)
        self.round_one([*(self.entry(gap, "reject", [], ["D"]) for gap in ("G1", "G2", "G3", "G4", "G5"))])
        studies = tuple(study for study in self.job.data.studies if study.study_id != self.job.labels["D"])
        broken = self.job.data.model_copy(update={"corpus_id": "corpus-without-d", "studies": studies})
        with self.assertRaisesRegex(ValueError, "does not resolve in the final corpus"):
            self.flow.reconciler.finalize(broken, last_round=2, stop_reason="max_rounds")
        self.assertIsNone(self.e5.ledger.get(DOCUMENT, "final"))

    def test_total_outage(self):  # T08-11 (S5)
        flow = Flow(self.e5, "S5-outage")
        for number in (1, 2):
            flow.plan(number)
            flow.reassess(number)                                      # no page: nothing is marked as searched
        final = flow.reconciler.finalize(self.job.data, last_round=2, stop_reason="search_outage")
        expected = {entry["revision"]: (entry["outcome"], tuple(entry["reason_codes"]))
                    for entry in fixtures.scenario("S5-outage")["expected"]["final"]}
        self.assertEqual({name: (item.decision.outcome, item.reason_codes) for name, item in flow.final().items()},
                         expected)
        self.assertNotIn("retain", {item.decision.outcome for item in final.values()})
        other = Engine5Job(Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))))
        skipped = Flow(other, "S5-outage")
        skipped.plan(1)                                                # the reassessment never ran
        final = skipped.reconciler.finalize(other.job.data, last_round=1, stop_reason="search_outage")
        self.assertEqual({item.reason_codes for item in final.values()}, {("search_outage",)})


class PersistenceTests(Case):
    def test_the_state_is_rebuilt_from_the_ledger(self):  # T08-13
        self.flow.plan(1, [self.entry(gap, "search", [], queries=[1]) for gap in ("G1", "G2", "G3", "G4", "G5")])
        self.searched_all()
        self.flow.reassess(1, [self.entry("G3", "refine", ["D"], refined=REFINED), self.entry("G1", "reject", [], ["A"]),
                               *(self.entry(gap, "uncertain", []) for gap in ("G2", "G4", "G5"))])
        self.flow.reconciler.finalize(self.job.data, last_round=1, stop_reason="max_rounds")
        ledger = VerificationLedger(self.e5.repo, self.e5.CRITIC_IDENTITY, self.e5.critic_settings)
        rebuilt = Reconciler(ledger, starting(load_fast_path(self.e5.repo).gaps)).state
        self.assertEqual(rebuilt, self.flow.state)

    def test_replayed_writes_add_nothing(self):  # T08-14
        self.flow.plan(1, [self.entry(gap, "search", [], queries=[1]) for gap in ("G1", "G2", "G3", "G4", "G5")])
        self.searched_all()
        entries = [self.entry("G3", "refine", ["D"], refined=REFINED),
                   *(self.entry(gap, "uncertain", []) for gap in ("G1", "G2", "G4", "G5"))]
        critic = self.flow.judge("reassess", 1, entries)
        self.flow.reconciler.apply_reassess(1, critic)
        before = (list(self.flow.state.revisions), list(self.flow.state.decisions))
        self.flow.reconciler.apply_reassess(1, critic)
        fresh = Reconciler(self.e5.ledger, starting(load_fast_path(self.e5.repo).gaps))
        fresh.apply_reassess(1, critic)
        for state in (self.flow.state, fresh.state):
            self.assertEqual((state.revisions, state.decisions), before)
        rows = self.e5.count("SELECT count(*) FROM engine2_strategy_plans WHERE document_id=? AND operation LIKE ?",
                             DOCUMENT, "round:1:%")
        self.assertEqual(rows, 3)                     # plan, searched, reassess

    def test_a_reassessment_must_judge_every_active_revision(self):  # EV-04
        self.flow.plan(1, [self.entry(gap, "search", [], queries=[1]) for gap in ("G1", "G2", "G3", "G4", "G5")])
        critic = self.flow.judge("reassess", 1, [])
        partial = CriticRound("reassess", 1, critic.judgements[:4])
        with self.assertRaisesRegex(ValueError, "exactly the active revisions"):
            self.flow.reconciler.apply_reassess(1, partial)


class FourOutcomes(TestCase):
    """S1 and S2 through the real search, screening and ingestion (EV-V03, early stop, VerificationResult)."""

    @classmethod
    def setUpClass(cls):
        directory = Path(cls.enterClassContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        cls.e5 = Engine5Job(directory)
        flow = cls.flow = Flow(cls.e5, "S1-four-outcomes")
        # "1.8 J" is in N1's full text only and enters the brief through the EV-T09 check. Until then, G1's
        # reject cites N1's abstract sentence instead; EV-T10 runs S1 with the real check.
        flow.script = json.loads(json.dumps(flow.script))
        g1 = next(entry for entry in flow.script["rounds"][0]["reassess"] if entry["gap"] == "G1")
        g1["conflicting"] = [{"study": "N1", "field": "methods", "quote_contains": "Cortex-M4"}]
        cls.start = (flow.data.corpus_id, flow.snapshot.snapshot_id)
        cls.queries = {1: flow.plan(1)}
        cls.search1, cls.ingest1 = flow.search_and_ingest(1, cls.queries[1])
        flow.reassess(1)
        cls.round_one = (flow.data.corpus_id, list(flow.state.active))
        cls.opened = flow.reconciler.next_round(1, max_rounds=2, slots=45 - 12, remaining_calls=10)
        cls.queries[2] = flow.plan(2)
        cls.search2, cls.ingest2 = flow.search_and_ingest(2, cls.queries[2])
        flow.reassess(2)
        cls.final = flow.reconciler.finalize(flow.data, last_round=2, stop_reason="max_rounds")

    def test_cross_candidate_reject(self):  # T08-4 (EV-V03)
        g5 = self.e5.job.revisions["G5"]
        self.assertEqual(self.search1.selection_reason[f"{g5.id}:counter"], "no_new_hits")
        decision = next(item for item in self.flow.state.history(g5.gap_id) if item.stage == "reassess")
        self.assertEqual((decision.decision.outcome, decision.decision.corpus_id), ("reject", self.round_one[0]))
        n1 = self.flow.labels()["N1"]
        self.assertEqual(self.search1.hits[n1], (f"{self.e5.job.revisions['G1'].id}:counter",))
        cited = {e for ref in self.flow.brief().evidence if ref.study_id == n1 for e in ref.evidence_ids}
        self.assertTrue(set(decision.decision.conflicting_ids) <= cited)
        self.assertEqual(self.flow.final()["G5"].reason_codes, ("carried_forward",))

    def test_early_stop(self):  # T08-5 (S2)
        expected = fixtures.scenario("S2-early-stop")["expected"]
        self.assertTrue(self.opened)
        searched = sorted({self.flow.name(query.revision_id) for query in self.queries[2]})
        self.assertEqual(searched, sorted(expected["round2_queries_only_for"]))
        self.assertEqual(sorted(self.e5.job.revisions[label].gap_id for label in ("G1", "G2", "G5")),
                         sorted(self.flow.state.stopped_in(1)))
        self.assertEqual(len(self.round_one[1]), 2)

    def test_history_and_final_outcomes(self):  # S1 expectations reachable without the EV-T09 checks
        expected = fixtures.scenario("S1-four-outcomes")["expected"]
        self.assertEqual(self.outcomes("G3"), [tuple(row[:3]) + (row[3],) for row in expected["history"]["G3"]])
        self.assertEqual(self.outcomes("G5"), [tuple(row[:3]) + (row[3],) for row in expected["history"]["G5"]])
        final = self.flow.final()
        for entry in expected["final"]:
            decision = final[entry["revision"]]
            self.assertEqual((decision.decision.outcome, list(decision.reason_codes)),
                             (entry["outcome"], entry["reason_codes"]), entry["gap"])
            if entry["gap"] != "G1":     # G1's verified tier needs the full-text check of EV-T09
                self.assertEqual(decision.evidence_tier, entry["tier"], entry["gap"])
            self.assertEqual(decision.decision.corpus_id, self.flow.data.corpus_id)

    def outcomes(self, label):
        gap = self.e5.job.revisions[label].gap_id
        return [(self.flow.name(item.decision.revision_id), item.stage, item.decision.outcome, list(item.reason_codes))
                for item in self.flow.state.history(gap) if item.stage != "finalize"]

    def test_the_verification_result_validates(self):  # T08-15
        state = self.flow.state
        attempted = 12
        result = VerificationResult(
            session_id=self.e5.repo.scope[0], job_id=self.e5.repo.scope[1], gaps_key="gaps",
            starting_corpus_id=self.start[0], starting_snapshot_id=self.start[1],
            final_corpus_id=self.flow.data.corpus_id, final_snapshot_id=self.flow.snapshot.snapshot_id,
            revisions=tuple(state.revisions), decisions=tuple(state.decisions), final=state.final,
            status="complete", stop_reason="max_rounds", attempted_studies=attempted, analyzed_studies=attempted,
            remaining_study_slots=45 - attempted, model="critic-fixture")
        self.assertEqual(set(result.final), {bundle.revision.gap_id for bundle in
                                             load_fast_path(self.e5.repo).gaps.candidates})
        wrong = dict(state.final)
        gap = self.e5.job.revisions["G3"].gap_id
        wrong[gap] = next(item for item in state.decisions if item.gap_id == gap and item.stage == "plan")
        with self.assertRaises(ValueError):
            VerificationResult.model_validate({**result.model_dump(), "final": wrong})
