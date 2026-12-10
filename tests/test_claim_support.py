"""Offline guardrails for claim wording and source metrics."""

from types import SimpleNamespace
from unittest import TestCase
from unittest.mock import Mock

from research_gap.understanding.claim_support import missing_metrics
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
