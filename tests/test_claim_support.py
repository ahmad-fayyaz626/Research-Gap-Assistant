"""Offline guardrails for claim wording and source metrics."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from research_gap.understanding.claim_support import (ClauseSpan, ClauseSupport, claim_clauses, clause_issues,
                                                      complete_clause_qualifiers, missing_metrics)
from research_gap.understanding.on_demand import _EvidenceSession


class MetricSupportTests(TestCase):
    def test_quicknets_speedup_does_not_establish_an_inference_cost_reduction(self):
        quote = ("We also measure the average cost of inference and training for each network. "
                 "Using QuickNets, we are able to speed up inference for MNIST and Fashion-MNIST "
                 "by 1.11x and 1.14x.")
        claim = "QuickNets reduced inference cost by 1.11x on MNIST and 1.14x on Fashion-MNIST."
        self.assertEqual(missing_metrics(claim, (quote,)), ("inference cost",))
        session = object.__new__(_EvidenceSession)
        session.call = Mock(side_effect=AssertionError("should not call the semantic verifier"))
        result = session.verify(claim, (SimpleNamespace(id="cite", quote=quote),))
        self.assertEqual(result["verdict"], "partially_supported")
        self.assertEqual(result["uncovered_parts"], ("metric: inference cost",))
        session.call.assert_not_called()

    def test_unit_and_mapping_stay_distinct(self):
        self.assertEqual(missing_metrics("Gained 6 percentage points.", ("Higher by 6%.",)), ("percentage point",))
        self.assertEqual(missing_metrics("The speedup was 1.11x.", ("A speed-up of 1.11x.",)), ())

    def test_exitlut_qualifier_from_another_result_cannot_support_throughput(self):
        citation = SimpleNamespace(id="exitlut", quote=(
            "ExitLUT reduces LUT usage while preserving accuracy and exit behavior. "
            "Rerunning design-space exploration improves throughput by up to 4.08x."))
        claim = "After design-space exploration, ExitLUT improves throughput by up to 4.08x while preserving accuracy and exit behavior."
        assessment = ClauseSupport(claim=claim, spans=(ClauseSpan(
            passage_id=citation.id, quote=citation.quote, qualifier="preserving accuracy and exit behavior"),))
        issues = clause_issues(claim_clauses(claim), (citation,), (assessment,))
        self.assertEqual(len(issues), 1)
        self.assertIn("while qualifier is not tied", issues[0])
        bounded = "ExitLUT improves throughput by up to 4.08x."
        good = assessment.model_copy(update={"claim": bounded, "spans": (ClauseSpan(
            passage_id=citation.id, quote="improves throughput by up to 4.08x", qualifier=None),)})
        self.assertEqual(clause_issues(claim_clauses(bounded), (citation,), (good,)), ())
        self.assertTrue(clause_issues(claim_clauses(claim), (citation,), ()))

    def test_quoted_same_sentence_condition_can_fill_a_missing_slot(self):
        quote = "NACHOS achieves similar accuracy on CINIC-10 while improving the accuracy\non SVHN."
        claim = "NACHOS achieves similar accuracy on CINIC-10 while improving accuracy on SVHN."
        evidence = SimpleNamespace(id="nachos", quote=quote)
        source = ClauseSupport(claim=claim, spans=(ClauseSpan(passage_id=evidence.id, quote=quote, qualifier=None),))
        completed = complete_clause_qualifiers((source,))
        self.assertEqual(completed[0].spans[0].qualifier, "while improving the accuracy\non SVHN")
        self.assertEqual(clause_issues(claim_clauses(claim), (evidence,), completed), ())
