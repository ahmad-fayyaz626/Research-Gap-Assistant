"""EV-T01: Engine 5 contracts and limits (specs/005-evidence-verification/tasks/EV-T01-contracts)."""

import json
import unittest

from pydantic import ValidationError

from research_gap.contracts import CandidateRevision, Decision
from research_gap.verification.contracts import (CriticDecision, CriticItemReply, CriticPlanReply,
                                                 CriticReassessReply, RoundOutcome, VerificationLimits,
                                                 VerificationResult)


def item(**changes):
    values = dict(revision=1, outcome="search", supporting=[], conflicting=[], reason="fixture",
                  refined_claim=None, refined_rationale=None, refined_question=None,
                  queries=[{"side": "counter", "terms": "raspberry pi latency benchmark", "facet": "counter"}])
    values.update(changes)
    return CriticItemReply.model_validate_json(json.dumps(values))


def revision(rid, gap="gap-1", previous=None, corpus="c0"):
    return CandidateRevision(id=rid, gap_id=gap, previous_revision_id=previous, corpus_id=corpus,
                             claim=f"claim {rid}", rationale="rationale", question="question?", evidence_ids=("e1",))


def decided(rid, outcome="reject", corpus="c1", gap="gap-1", stage="reassess", tier="verified", round_number=1,
            **extra):
    sides = {"reject": dict(conflicting_ids=("e9",)), "retain": dict(supporting_ids=("e1",)),
             "refine": dict(supporting_ids=("e1",)), "uncertain": {}}[outcome]
    return CriticDecision(decision=Decision(revision_id=rid, corpus_id=corpus, outcome=outcome, reason="r", **sides),
                          gap_id=gap, round_number=round_number, stage=stage,
                          evidence_tier=None if outcome == "uncertain" else tier, **extra)


def result(revisions, decisions, final, **changes):
    values = dict(session_id="s", job_id="j", gaps_key="result:k", starting_corpus_id="c0",
                  starting_snapshot_id="snap0", final_corpus_id="c1", final_snapshot_id="snap1",
                  revisions=revisions, decisions=decisions, final=final, rounds=(), status="complete",
                  stop_reason="finished", attempted_studies=30, analyzed_studies=20, remaining_study_slots=15,
                  model="critic-fixture")
    values.update(changes)
    return VerificationResult(**values)


class LimitsTests(unittest.TestCase):
    def test_defaults(self):  # T01-1
        limits = VerificationLimits()
        self.assertEqual(
            (limits.max_rounds, limits.max_new_studies_per_round, limits.max_total_studies, limits.max_luna_calls,
             limits.max_calls_per_round, limits.max_screen_calls, limits.max_checks_per_round,
             limits.max_full_text_per_round, limits.max_full_text_tries_per_round, limits.max_queries_per_round,
             limits.max_provider_calls_per_round, limits.max_seconds),
            (2, 10, 45, 16, 8, 2, 2, 2, 4, 6, 18, 600))

    def test_architecture_caps_cannot_be_raised(self):  # T01-2
        for change in (dict(max_rounds=3), dict(max_new_studies_per_round=11), dict(max_total_studies=46)):
            with self.subTest(change), self.assertRaises(ValidationError):
                VerificationLimits(**change)
        lowered = VerificationLimits(max_rounds=1, max_new_studies_per_round=5, max_total_studies=40)
        self.assertEqual(lowered.max_rounds, 1)

    def test_stage_caps_must_fit_the_round(self):  # T01-3
        with self.assertRaises(ValidationError):
            VerificationLimits(max_checks_per_round=4)
        with self.assertRaises(ValidationError):
            VerificationLimits(max_screen_calls=3, max_calls_per_round=7)
        with self.assertRaises(ValidationError):
            VerificationLimits(max_full_text_per_round=3, max_full_text_tries_per_round=2)


class ReplyTests(unittest.TestCase):
    def test_refined_text_iff_refine(self):  # T01-4
        with self.assertRaises(ValidationError):
            item(outcome="refine", queries=[])
        with self.assertRaises(ValidationError):
            item(outcome="retain", supporting=["E1"], refined_claim="narrower", queries=[])
        ok = item(outcome="refine", supporting=["E1"], refined_claim="narrower claim",
                  refined_rationale="because", refined_question="what?", queries=[])
        self.assertEqual(ok.outcome, "refine")

    def test_query_bounds(self):  # T01-5
        counter = {"side": "counter", "terms": "a b", "facet": "f"}
        supporting = {"side": "supporting", "terms": "c d", "facet": "f"}
        for queries in ([counter, counter], [counter, supporting, counter],
                        [{"side": "counter", "terms": "x" * 241, "facet": "f"}]):
            with self.subTest(len(queries)), self.assertRaises(ValidationError):
                item(queries=queries)
        self.assertEqual(len(item(queries=[counter, supporting]).queries), 2)

    def test_alias_shape_and_repeats(self):  # T01-6
        with self.assertRaises(ValidationError):
            item(supporting=["X1"])
        with self.assertRaises(ValidationError):
            item(conflicting=["E2", "E2"])
        self.assertEqual(item(supporting=["E1"], conflicting=["E2"]).conflicting, ("E2",))

    def test_reply_schemas_are_strict(self):  # T01-7
        def objects(node):
            if isinstance(node, dict):
                if node.get("type") == "object":
                    yield node
                for value in node.values():
                    yield from objects(value)
            elif isinstance(node, list):
                for value in node:
                    yield from objects(value)

        for schema in (CriticPlanReply, CriticReassessReply):
            found = list(objects(schema.model_json_schema()))
            self.assertTrue(found)
            for node in found:
                self.assertIs(node.get("additionalProperties"), False)
                self.assertEqual(set(node.get("required", ())), set(node.get("properties", {})))
        with self.assertRaises(ValidationError):
            CriticPlanReply.model_validate_json(json.dumps({"items": [json.loads(item().model_dump_json())] * 6}))


class DecisionTests(unittest.TestCase):
    def test_shared_decision_rules_still_apply(self):  # T01-8
        with self.assertRaises(ValidationError):
            Decision(revision_id="r", corpus_id="c", outcome="reject", supporting_ids=("e1",),
                     conflicting_ids=("e1",), reason="r")
        with self.assertRaises(ValidationError):
            Decision(revision_id="r", corpus_id="c", outcome="retain", reason="r")
        with self.assertRaises(ValidationError):
            Decision(revision_id="r", corpus_id="c", outcome="reject", reason="r")

    def test_tier_and_stop_rules(self):  # T01-9
        uncertain = Decision(revision_id="r", corpus_id="c", outcome="uncertain", reason="r")
        with self.assertRaises(ValidationError):
            CriticDecision(decision=uncertain, gap_id="g", round_number=1, stage="reassess", evidence_tier="abstract")
        with self.assertRaises(ValidationError):
            decided("r", "retain", tier=None)
        with self.assertRaises(ValidationError):
            decided("r", "refine", stops_search=True)
        self.assertTrue(decided("r", "reject", stops_search=True).stops_search)
        with self.assertRaises(ValidationError):
            decided("r", "reject", round_number=3)


class ResultTests(unittest.TestCase):
    def chain(self):
        revisions = (revision("rev-1"), revision("rev-2", previous="rev-1", corpus="c1"))
        refine = decided("rev-1", "refine", corpus="c1", tier="abstract")
        final = decided("rev-2", "retain", corpus="c1", tier="abstract")
        return revisions, (refine, final), {"gap-1": final}

    def test_refinement_chain_is_accepted(self):  # T01-10
        revisions, decisions, final = self.chain()
        self.assertEqual(result(revisions, decisions, final).final["gap-1"].decision.revision_id, "rev-2")

    def test_bad_lineage_is_rejected(self):  # T01-11
        _, decisions, final = self.chain()
        other_gap = (revision("rev-1"), revision("rev-x", gap="gap-2"),
                     revision("rev-2", gap="gap-2", previous="rev-1", corpus="c1"))
        with self.assertRaises(ValidationError):
            result(other_gap, decisions, final)
        later = (revision("rev-2", previous="rev-1", corpus="c1"), revision("rev-1"))
        with self.assertRaises(ValidationError):
            result(later, decisions, final)

    def test_final_must_be_latest_revision_on_final_corpus(self):  # T01-12
        revisions, decisions, _ = self.chain()
        stale = decided("rev-2", "retain", corpus="c0", tier="abstract")
        with self.assertRaises(ValidationError):
            result(revisions, (*decisions, stale), {"gap-1": stale})
        old = decided("rev-1", "reject", corpus="c1")
        with self.assertRaises(ValidationError):
            result(revisions, (*decisions, old), {"gap-1": old})
        with self.assertRaises(ValidationError):   # a gap without a final decision
            result((*revisions, revision("rev-9", gap="gap-9")), decisions, {"gap-1": decisions[1]})

    def test_empty_status(self):  # T01-13
        revisions, decisions, final = self.chain()
        with self.assertRaises(ValidationError):
            result(revisions, decisions, final, status="empty")
        empty = result((), (), {}, status="empty", final_corpus_id="c0", final_snapshot_id="snap0",
                       attempted_studies=25, analyzed_studies=20, remaining_study_slots=20)
        self.assertEqual(empty.status, "empty")

    def test_remaining_slots(self):  # T01-14
        revisions, decisions, final = self.chain()
        with self.assertRaises(ValidationError):
            result(revisions, decisions, final, remaining_study_slots=14)
        with self.assertRaises(ValidationError):
            result(revisions, decisions, final, attempted_studies=46, remaining_study_slots=0)

    def test_round_trip(self):  # T01-15
        revisions, decisions, final = self.chain()
        rounds = (RoundOutcome(round_number=1, corpus_id_before="c0", corpus_id_after="c1",
                               snapshot_id_after="snap1"),)
        original = result(revisions, decisions, final, rounds=rounds)
        again = VerificationResult.model_validate(original.model_dump(mode="json"))
        self.assertEqual(again, original)


if __name__ == "__main__":
    unittest.main()
