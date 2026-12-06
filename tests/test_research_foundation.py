import json
import subprocess
import sys
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory

from pydantic import ValidationError

from research_gap.contracts import ResearchSession
from research_gap.fixture import FrozenExample, load_example


FIXTURE = Path(__file__).resolve().parents[1] / "evaluation/datasets/edge-latency-v1.json"


class ResearchFoundationTests(unittest.TestCase):
    def setUp(self):
        self.data = json.loads(FIXTURE.read_text(encoding="utf-8"))

    def test_frozen_fixture_from_session_to_counterexample(self):
        example = load_example(FIXTURE)
        self.assertEqual(example.study_count(example.starting_corpus_id), 2)
        self.assertEqual(example.study_count(example.discoverable_corpus_id), 3)
        self.assertEqual(
            {v.kind for v in example.versions if v.study_id == "benchmark"},
            {"preprint", "published"},
        )
        self.assertEqual(example.documents[2].availability, "abstract_only")
        self.assertEqual(example.extractions[1].status, "unreported")
        self.assertIsNone(example.extractions[1].value)
        self.assertEqual(example.extractions[0].status, "explicit_negative")
        self.assertEqual([d.outcome for d in example.decisions], ["uncertain", "reject"])
        self.assertEqual(example.decisions[-1].conflicting_ids, ("known-counterexample",))

    def test_cli_exposes_walkthrough(self):
        result = subprocess.run(
            [sys.executable, "-m", "research_gap", str(FIXTURE)],
            capture_output=True,
            text=True,
            check=True,
        )
        self.assertIn("starting-v1: 2 unique studies", result.stdout)
        self.assertIn("gap-v1 on starting-v1: uncertain", result.stdout)
        self.assertIn("gap-v1 on expanded-v2: reject", result.stdout)
        self.assertIn("Counterexample (followup-paper, page 1)", result.stdout)

    def test_cli_fails_on_tampered_quote(self):
        self.data["passages"][0]["quote"] = "Changed quote"
        with TemporaryDirectory() as directory:
            path = Path(directory) / "tampered.json"
            path.write_text(json.dumps(self.data), encoding="utf-8")
            result = subprocess.run(
                [sys.executable, "-m", "research_gap", str(path)],
                capture_output=True,
                text=True,
            )
        self.assertEqual(result.returncode, 1)
        self.assertIn("invalid passage location or quote", result.stderr)

    def test_rejects_cross_session_document(self):
        self.data["documents"][0]["session_id"] = "other-session"
        with self.assertRaisesRegex(ValidationError, "different session"):
            FrozenExample.model_validate(self.data)

    def test_rejects_passage_citing_wrong_study(self):
        self.data["passages"][0]["study_id"] = "counterexample"
        with self.assertRaisesRegex(ValidationError, "does not own the cited version"):
            FrozenExample.model_validate(self.data)

    def test_rejects_counterexample_before_entering_corpus(self):
        self.data["decisions"][1]["corpus_id"] = "starting-v1"
        with self.assertRaisesRegex(ValidationError, "outside the examined corpus"):
            FrozenExample.model_validate(self.data)

    def test_unknown_cannot_claim_a_value(self):
        self.data["extractions"][1]["value"] = "10 trials"
        with self.assertRaisesRegex(ValidationError, "unknown extractions cannot assert"):
            FrozenExample.model_validate(self.data)

    def test_reject_decision_requires_counterevidence(self):
        self.data["decisions"][1]["conflicting_ids"] = []
        with self.assertRaisesRegex(ValidationError, "reject requires conflicting evidence"):
            FrozenExample.model_validate(self.data)

    def test_reversed_date_range_is_invalid(self):
        with self.assertRaisesRegex(ValidationError, "date_from must be"):
            ResearchSession(
                id="session-two",
                idea="Edge benchmark",
                date_from="2025-01-01",
                date_to="2024-01-01",
            )


if __name__ == "__main__":
    unittest.main()
