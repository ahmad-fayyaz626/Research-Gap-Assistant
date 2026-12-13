"""Engine 4 literature gap discovery acceptance checks (specs/004-gap-discovery, GD-01 to GD-07).

Frozen `edge-latency-v1` comparison inputs (`starting-v1`, `expanded-v2`), a scripted model and a
temporary SQLite database. No network.
"""

import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.comparison.engine import ComparisonEngine
from research_gap.contracts import CandidateRevision
from research_gap.gaps import literature
from research_gap.gaps.contracts import GapSignal
from research_gap.gaps.literature import discover_gaps
from research_gap.gaps.signals import extract_signals
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.understanding.field_profiles import field_settings
from research_gap.understanding.on_demand import EvidenceResult
from research_gap.understanding.strategy_contracts import InferenceReply

from comparison.direct import edge_latency_input

IDEA = "Measure inference latency of the benchmark on a Raspberry Pi 4"
GAP_V1 = dict(claim="Inference latency on a Raspberry Pi 4 has not been measured for this benchmark.",
              rationale="The initial benchmark reports no latency measurement on this device; this is a candidate "
                        "to check.",
              question="What is the inference latency of this benchmark on a Raspberry Pi 4?")


def proposal(signals, attribution="author_reported", **text):
    return {**GAP_V1, **text, "attribution": attribution, "signals": list(signals)}


def synthesis(*proposals):
    return json.dumps({"proposals": list(proposals)})


def support(*verdicts, numbers=None):
    """Support items are keyed by each proposal's original number (rejected proposals keep theirs)."""
    numbers = numbers or range(1, len(verdicts) + 1)
    return json.dumps({"items": [{"proposal": number, "verdict": verdict, "reason": "checked"}
                                 for number, verdict in zip(numbers, verdicts)]})


class GapDiscoveryTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        jobs = JobRepository(directory / "jobs.sqlite")
        jobs.initialize()
        ids = jobs.submit(SubmitResearch(idea=IDEA))
        self.repo = AcquisitionRepository(jobs, ids)
        self.settings = field_settings(output_tokens=600)

    def snapshot(self, corpus="starting-v1", strip=False):
        data = edge_latency_input(corpus).model_copy(update={"session_id": self.repo.ids.session_id,
                                                             "job_id": self.repo.ids.job_id})
        if strip:   # GD-02: every cell unknown
            data = data.model_copy(update={"studies": tuple(item.model_copy(update={"claims": (), "observations": ()})
                                                            for item in data.studies)})
        return ComparisonEngine().assemble(data), data

    def model(self, *contents, fail=False):
        settings, sent = self.settings, []

        class Model:
            route = settings.model
            identity = "gap-fixture"

            def input_size(self, payload):
                return 400

            def complete(self, payload, timeout):
                sent.append(json.loads(payload["messages"][1]["content"]))
                if fail:
                    return InferenceReply(error="inference_unavailable")
                content = contents[min(len(sent), len(contents)) - 1]
                return InferenceReply(served_model=self.route, input_tokens=400, output_tokens=120, content=content)

        return Model(), sent

    def run_gaps(self, model, corpus="starting-v1", **options):
        snapshot, data = self.snapshot(corpus)
        return discover_gaps(repo=self.repo, idea=IDEA, snapshot=snapshot, data=data, model=model,
                             settings=self.settings, **options)

    def test_unknown_cells_alone_produce_no_signal_and_no_call(self):
        snapshot, data = self.snapshot(strip=True)
        self.assertEqual(extract_signals(snapshot, data), ())
        model, sent = self.model(synthesis(proposal(["S1"])))
        result = discover_gaps(repo=self.repo, idea=IDEA, snapshot=snapshot, data=data, model=model,
                               settings=self.settings)
        self.assertEqual((result.status, result.candidates, result.model_calls, sent), ("empty", (), 0, []))

    def test_grounded_single_study_limitation_matches_gap_v1(self):
        model, sent = self.model(synthesis(proposal(["S1"])), support("supported"))
        result = self.run_gaps(model)
        self.assertEqual((result.status, result.model_calls, len(result.candidates)), ("complete", 2, 1))
        bundle = result.candidates[0]
        self.assertIsInstance(bundle.revision, CandidateRevision)
        self.assertEqual(bundle.revision.evidence_ids, ("reported-limitation",))
        self.assertEqual((bundle.revision.corpus_id, bundle.revision.previous_revision_id), ("starting-v1", None))
        self.assertEqual((bundle.revision.claim, bundle.revision.question), (GAP_V1["claim"], GAP_V1["question"]))
        self.assertEqual((bundle.metadata.attribution, bundle.metadata.qualitative_strength),
                         ("author_reported", "tentative"))
        self.assertEqual(bundle.metadata.basis_kind, ("missing_evaluation",))
        self.assertIn("Supported by a single study's own statement only.", bundle.metadata.scope_notes)
        # The model saw only signals, never an unknown cell, and the support check saw the quotes.
        self.assertEqual([item["id"] for item in sent[0]["signals"]], ["S1"])
        self.assertEqual(sent[1]["proposals"][0]["cited"][0]["quotes"],
                         ["The benchmark measured accuracy but did not report latency on a Raspberry Pi 4."])

    def test_interactive_support_checks_the_question_in_the_existing_call(self):
        model, sent = self.model(synthesis(proposal(["S1"], claim="The model uses a benchmark.")),
                                 support("not_supported"))
        result = self.run_gaps(model, targeted_checks=True)
        self.assertEqual(sent[1]["proposals"][0]["question"], GAP_V1["question"])
        self.assertEqual(result.rejected_proposals, ("proposal1:not_supported",))
        self.assertEqual((len(sent), result.candidates), (2, ()))

    def test_two_step_grounding_keeps_only_the_valid_sibling(self):
        model, _ = self.model(synthesis(proposal(["S9"], claim="Off-corpus gap"),
                                        proposal(["S2"], claim="Unsupported gap about energy use"),
                                        proposal(["S2"])),
                              support("not_supported", "supported", numbers=(2, 3)))
        result = self.run_gaps(model, corpus="expanded-v2")
        self.assertEqual([item.revision.claim for item in result.candidates], [GAP_V1["claim"]])
        self.assertEqual(result.rejected_proposals, ("proposal1:unknown_signal:S9", "proposal2:not_supported"))

    def test_universal_wording_and_borrowed_attribution_are_handled(self):
        model, _ = self.model(synthesis(proposal(["S2"], claim="No prior work has measured this latency."),
                                        proposal(["S1"], claim="Conflicting coverage of latency on the device.")),
                              support("supported", numbers=(2,)))
        result = self.run_gaps(model, corpus="expanded-v2")
        self.assertIn("proposal1:universal_absence_wording", result.rejected_proposals)
        self.assertIn("proposal2:attribution_downgraded:analyst_inference", result.rejected_proposals)
        only = result.candidates[0].metadata
        self.assertEqual((only.attribution, only.qualitative_strength), ("analyst_inference", "conflict_driven"))

    def test_candidates_are_ranked_by_strength_and_capped_at_five(self):
        signals = tuple(GapSignal(signal_id=f"S{number}", kind=kind, attribution="author_reported"
                                  if kind != "conflicting_findings" else "analyst_inference",
                                  summary=f"Signal {number}", field="metrics",
                                  basis_study_ids=("benchmark",) if kind != "conflicting_findings"
                                  else ("benchmark", "desktop"),
                                  evidence_ids=(f"e{number}",), quotes=(f"quote {number}",), tier="verified",
                                  key=f"k{number}")
                        for number, kind in enumerate(["author_reported_limitation"] * 6
                                                      + ["conflicting_findings"] * 2, 1))
        model, _ = self.model(fail=True)
        with patch.object(literature, "extract_signals", return_value=signals):
            result = self.run_gaps(model)
        self.assertEqual(len(result.candidates), 5)
        self.assertEqual([item.metadata.signal_ids for item in result.candidates],
                         [("S1",), ("S2",), ("S3",), ("S4",), ("S5",)])
        model, _ = self.model(synthesis(*(proposal([f"S{number}"], claim=f"Gap {number}",
                                                   attribution="analyst_inference") for number in (1, 2, 7))),
                              support("supported", "supported", "supported"))
        self.repo = AcquisitionRepository(self.repo.jobs, self.repo.jobs.submit(SubmitResearch(idea=IDEA)))
        with patch.object(literature, "extract_signals", return_value=signals):
            result = self.run_gaps(model)
        self.assertEqual([item.metadata.qualitative_strength for item in result.candidates],
                         ["conflict_driven", "tentative", "tentative"])

    def test_model_outage_falls_back_to_labelled_signal_candidates_and_replays(self):
        model, sent = self.model(fail=True)
        result = self.run_gaps(model)
        self.assertEqual((result.status, result.fallback_used), ("partial", True))
        self.assertEqual(result.candidates[0].metadata.model_identity, "signal_fallback")
        self.assertEqual(result.candidates[0].revision.evidence_ids, ("reported-limitation",))
        self.assertTrue(result.rejected_proposals[0].startswith("synthesis:"))
        calls = len(sent)
        replay = self.run_gaps(self.model(synthesis(proposal(["S1"])))[0])
        self.assertEqual(replay, result)
        self.assertEqual(len(sent), calls)

    def test_fallback_can_be_refused_and_the_call_cap_is_respected(self):
        model, sent = self.model(fail=True)
        self.assertEqual(self.run_gaps(model, allow_fallback=False).status, "failed")
        self.repo = AcquisitionRepository(self.repo.jobs, self.repo.jobs.submit(SubmitResearch(idea=IDEA)))
        model, sent = self.model(synthesis(proposal(["S1"])))
        capped = self.run_gaps(model, max_calls=1)
        self.assertEqual((sent, capped.status, capped.rejected_proposals), ([], "partial", ("synthesis:call_cap_reached",)))

    def test_interrupted_call_resumes_without_duplicate_candidates(self):
        settings, state = self.settings, {"crash": True}

        class Crashing:
            route = settings.model
            identity = "gap-fixture"

            def input_size(self, payload):
                return 400

            def complete(self, payload, timeout):
                if state.pop("crash", False):
                    raise KeyboardInterrupt
                content = support("supported") if "proposals" in payload["messages"][1]["content"] \
                    else synthesis(proposal(["S1"]))
                return InferenceReply(served_model=self.route, input_tokens=400, output_tokens=120, content=content)

        with self.assertRaises(KeyboardInterrupt):
            self.run_gaps(Crashing(), max_calls=3)
        result = self.run_gaps(Crashing(), max_calls=3)
        self.assertEqual((result.status, result.fallback_used), ("complete", False))
        self.assertEqual(len(result.candidates), 1)
        self.assertEqual(len({item.revision.gap_id for item in result.candidates}), 1)
        with self.repo.jobs.connect() as db:
            rows = db.execute("SELECT status FROM engine2_strategy_calls WHERE strategy='gap_discovery' ORDER BY id"
                              ).fetchall()
        self.assertEqual([row[0] for row in rows], ["unresolved", "settled", "settled"])

    def test_limitations_are_read_from_full_text_within_the_call_cap(self):
        snapshot, data = self.snapshot("expanded-v2")
        reads, rebuilds = [], []

        def investigate(check, calls):
            reads.append((check.study_id, check.version_id, check.field, check.purpose, calls))
            return EvidenceResult(study_id=check.study_id, version_id=check.version_id, request_id="r",
                                  status="unresolved", reason="no_answer", calls=2, field="limitations")

        def rebuild():
            rebuilds.append(True)
            return snapshot, data

        model, sent = self.model(synthesis(proposal(["S2"])), support("supported"))
        result = discover_gaps(repo=self.repo, idea=IDEA, snapshot=snapshot, data=data, model=model,
                               settings=self.settings, max_calls=6, investigate=investigate, rebuild=rebuild,
                               studies=("counterexample", "desktop", "benchmark"))
        # The desktop study has no full text and is skipped; 4 calls are read, 2 are left for the gaps.
        self.assertEqual(reads, [("counterexample", "followup-v1", "limitations", "enrichment", 3),
                                 ("benchmark", "benchmark-v1", "limitations", "enrichment", 2)])
        self.assertEqual((len(rebuilds), len(sent), result.model_calls), (1, 2, 6))
        self.assertEqual([item.reason for item in result.enrichment], ["no_answer", "no_answer"])
        self.repo = AcquisitionRepository(self.repo.jobs, self.repo.jobs.submit(SubmitResearch(idea=IDEA)))
        snapshot, data = self.snapshot("expanded-v2")
        reads.clear()
        discover_gaps(repo=self.repo, idea=IDEA, snapshot=snapshot, data=data, model=self.model(fail=True)[0],
                      settings=self.settings, max_calls=3, investigate=investigate, rebuild=rebuild,
                      studies=("benchmark",))
        self.assertEqual(reads, [])   # 3 calls leave fewer than 2 above the 2 kept for synthesis and support

    def test_a_snapshot_of_another_job_is_refused(self):
        snapshot, data = self.snapshot()
        other = snapshot.model_copy(update={"job_id": "another"})
        with self.assertRaisesRegex(ValueError, "another session or job"):
            discover_gaps(repo=self.repo, idea=IDEA, snapshot=other, data=data, model=self.model()[0],
                          settings=self.settings)


if __name__ == "__main__":
    unittest.main()
