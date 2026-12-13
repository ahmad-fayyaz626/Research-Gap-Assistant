"""Decision-first Engine 4 (DF-06, DF-07): the validator rejects bad proposals, the verdict rules
are deterministic, targeted verification stays inside its budget, and a decision replays with zero
calls."""

import json
import unittest
import unittest.mock
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch

from pydantic import ValidationError

from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.comparison.contracts import GapCheck
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.contracts import Passage
from research_gap.comparison.engine import ComparisonEngine
from research_gap.comparison.engine2_adapter import load_comparison_input
from research_gap.gaps import decide as decide_module
from research_gap.gaps import runner
from research_gap.gaps.brief import brief_payload, build_brief
from research_gap.gaps.contracts import (DecisionBrief, DecisionReply, DecisionResult, EvidenceRef, GapDiscoveryResult,
                                         VerificationCheck)
from research_gap.gaps.decide import finalize, full_text_version, make_decision, run_checks
from research_gap.gaps.validator import validate_reply
from research_gap.understanding.field_profiles import field_settings
from research_gap.understanding.on_demand import EvidenceResult
from research_gap.understanding.strategy_contracts import InferenceReply

from comparison.seed import scenario, seed_scenario
from test_acquisition import candidate as record, ranked

IDEA = "Knowledge-distilled vision transformer that cuts phone latency, evaluated on phones"


def ref(alias, study, field="methods", tier="verified", version=None):
    return EvidenceRef(alias=alias, study_id=study, version_id=version or f"{study}-v1", field=field, tier=tier,
                       value=f"{study} {field}", evidence_ids=(f"{alias}-span",), quotes=(f"{study} quote",),
                       location="p. 1" if tier == "verified" else "abstract")


BRIEF = DecisionBrief(idea=IDEA, snapshot_id="snap", titles={"a": "Study A", "b": "Study B"}, evidence=(
    ref("E1", "a"), ref("E2", "a", "findings", "abstract"), ref("E3", "b", "limitations"),
    ref("E4", "b", "findings", "abstract")))


def check(study="a", field="methods", question="Does it distil?"):
    return {"study_id": study, "field": field, "question": question}


def counterexample(study="a", facets=("purpose", "mechanism", "evaluation"), evidence=("E1", "E2"), probe=None):
    return {"study_id": study, "matched_facets": list(facets), "evidence": list(evidence),
            "explanation": "Same purpose, mechanism and evaluation.", "check": probe}


def candidate(statement="Energy on phones is unmeasured in the examined studies.", evidence=("E3",),
              attribution="analyst_inference", checks=()):
    return {"statement": statement, "research_question": "What energy does it use?", "attribution": attribution,
            "evidence": list(evidence), "checks": list(checks)}


def judgement(*items):
    """The answer-judgement reply (DF-T8): one (judgement, reason) per judged check, in order."""
    return json.dumps({"items": [{"check": number, "judgement": value, "reason": "fixture"}
                                 for number, value in enumerate(items, 1)]})


def reply(verdict, example=None, candidates=()):
    # Strict schema: parsed from JSON exactly as the model's reply is.
    return DecisionReply.model_validate_json(json.dumps({"verdict": verdict, "counterexample": example,
                                                         "candidates": list(candidates), "rationale": "fixture"}))


class BriefFitTests(unittest.TestCase):
    def test_quotes_are_shortened_only_as_far_as_needed_to_fit_the_context(self):
        """Live run 11: 48 abstract items with 400-character quotes were refused as `context_limit`
        and the verdict fell back to insufficient evidence without a call."""
        from research_gap.gaps.reasoner import INSTRUCTION, fitted_brief_payload
        from research_gap.understanding.field_profiles import WireSizeBound
        from research_gap.understanding.strategy_model import build_payload

        long = BRIEF.model_copy(update={"evidence": tuple(
            item.model_copy(update={"quotes": ("x" * 600,)}) for item in BRIEF.evidence)})
        counter = WireSizeBound()
        size = {limit: counter.input_size(build_payload(field_settings(), INSTRUCTION, brief_payload(long, limit),
                                                        DecisionReply)) for limit in (400, 250, 150)}
        model = unittest.mock.Mock(input_size=counter.input_size)
        for room, cut in ((size[400], 400), (size[250], 250), (size[150], 150), (size[150] - 1, 150)):
            with self.subTest(room=room):
                settings = field_settings(context_tokens=room + 2500, output_tokens=2500)
                payload = fitted_brief_payload(long, model, settings)
                quotes = {len(item["quote"]) for study in payload["studies"] for item in study["evidence"]}
                self.assertEqual(quotes, {cut})
                self.assertEqual([item["value"] for study in payload["studies"] for item in study["evidence"]],
                                 [item.value for item in long.evidence])
        self.assertEqual(fitted_brief_payload(BRIEF, model, field_settings()), brief_payload(BRIEF))


    def test_dashboard_overflow_preserves_all_aliases_and_values(self):
        from research_gap.gaps.reasoner import fitted_brief_payload, decision_instruction
        from research_gap.understanding.field_profiles import WireSizeBound
        from research_gap.understanding.strategy_model import build_payload
        brief = BRIEF.model_copy(update={"readable_versions": {}, "evidence": tuple(
            BRIEF.evidence[n % 4].model_copy(update={"alias": f"E{n+1}", "quotes": ("q" * 180,)})
            for n in range(60))})
        counter = WireSizeBound()
        def size(payload):
            return counter.input_size(build_payload(field_settings(), decision_instruction(brief), payload,
                                                    DecisionReply))
        room = size(brief_payload(brief, 150)) - 1
        packed = fitted_brief_payload(brief, counter, field_settings(context_tokens=room + 1500))
        self.assertLessEqual(size(packed), room)
        self.assertEqual({row[0]: row[1:4] for study in packed["studies"] for row in study["evidence"]},
                         {e.alias: [e.field, e.tier, e.value] for e in brief.evidence})


class ValidatorTests(unittest.TestCase):
    def test_cutoff_is_withheld_without_dropping_other_questions(self):
        brief = BRIEF.model_copy(update={"readable_versions": {}})
        draft = validate_reply(reply("gap_candidates", candidates=[
            candidate(statement="x" * 400), candidate()]), brief)
        self.assertEqual(draft.rejected, ["candidate1:incomplete_statement"])
        self.assertEqual(len(draft.candidates), 1)


    def test_every_seeded_bad_proposal_is_rejected(self):
        cases = {
            "not_novel:no_counterexample": reply("not_novel"),
            "counterexample:study_not_examined:zz": reply("not_novel", counterexample("zz")),
            "counterexample:facets_not_all_matched:evaluation": reply(
                "not_novel", counterexample(facets=("purpose", "mechanism"))),
            "counterexample:unknown_evidence:E9": reply("not_novel", counterexample(evidence=("E1", "E9"))),
            "counterexample:evidence_of_another_study:E3": reply("not_novel", counterexample(evidence=("E1", "E3"))),
            "candidate1:universal_absence_wording": reply("gap_candidates", candidates=[
                candidate("No prior work has measured energy on phones.")]),
            "candidate1:unknown_evidence:E7": reply("gap_candidates", candidates=[candidate(evidence=("E7",))]),
        }
        for reason, proposal in cases.items():
            with self.subTest(reason=reason):
                draft = validate_reply(proposal, BRIEF)
                self.assertEqual(draft.verdict, "insufficient_evidence")
                self.assertIn(reason, draft.rejected)
                self.assertIsNone(draft.counterexample)
                self.assertEqual(draft.candidates, [])

    def test_partial_defects_are_recorded_and_repaired_conservatively(self):
        draft = validate_reply(reply("gap_candidates", counterexample(), [
            candidate(evidence=("E2",), attribution="author_reported", checks=[check("b"), check("a", "findings")]),
            candidate("It has never been studied anywhere.")]), BRIEF)
        self.assertEqual(draft.verdict, "gap_candidates")
        self.assertEqual(len(draft.candidates), 1)
        self.assertEqual(draft.candidates[0].attribution, "analyst_inference")
        self.assertIn("Scoped to the 2 screened studies", draft.candidates[0].scope_note)
        self.assertEqual(sorted(draft.rejected), sorted([
            "gap_candidates:counterexample_ignored", "candidate1:attribution_downgraded:no_cited_limitation",
            "candidate1:check_on_uncited_study:b", "candidate2:universal_absence_wording"]))
        self.assertEqual([(item.study_id, item.field, item.candidate_index) for item in draft.checks],
                         [("a", "findings", 0)])
        # A cited limitation keeps the author's attribution.
        kept = validate_reply(reply("gap_candidates", candidates=[candidate(attribution="author_reported")]), BRIEF)
        self.assertEqual(kept.candidates[0].attribution, "author_reported")

    def test_counterexample_tier_follows_its_weakest_evidence(self):
        self.assertEqual(validate_reply(reply("not_novel", counterexample(evidence=("E1",))), BRIEF)
                         .counterexample.tier, "verified")
        draft = validate_reply(reply("not_novel", counterexample(probe=check())), BRIEF)
        self.assertEqual((draft.verdict, draft.counterexample.tier), ("not_novel", "abstract"))
        self.assertEqual(draft.checks[0].purpose, "counterexample")

    def test_reply_schema_bounds(self):
        with self.assertRaises(ValidationError):
            reply("gap_candidates", candidates=[candidate()] * 4)
        with self.assertRaises(ValidationError):
            reply("maybe")


def gap(study, version, field, strength):
    return GapCheck(study_id=study, version_id=version, fields=(field,), kind="hypothesis", strength=strength,
                    validator="paper_handoff", reason=None if strength != "rejected" else "fixture")


class VerdictTests(unittest.TestCase):
    def finalize(self, proposal, checks, strengths):
        draft = validate_reply(proposal, BRIEF)
        fake = lambda snapshot, study, version, fields, kind: gap(study, version, fields[0], strengths[study])
        with patch.object(decide_module, "gap_check", fake):
            return finalize(draft, checks, None)

    def probe(self, status="verified", verdict="fully_supported", answer="confirms", **update):
        return VerificationCheck(study_id="a", version_id="a-v1", field="methods", question="q",
                                 purpose="counterexample", status=status, verdict=verdict, answer=answer, **update)

    def test_not_novel_is_abstract_until_a_fully_supported_claim_confirms_it(self):
        proposal = reply("not_novel", counterexample(probe=check()))
        self.assertEqual(self.finalize(proposal, [], {})["evidence_tier"], "abstract")
        self.assertEqual(self.finalize(proposal, [self.probe(verdict="partially_supported")], {})["evidence_tier"],
                         "abstract")
        self.assertEqual(self.finalize(proposal, [self.probe(status="skipped", verdict=None)], {})["evidence_tier"],
                         "abstract")
        result = self.finalize(proposal, [self.probe()], {})
        self.assertEqual((result["verdict"], result["evidence_tier"], result["counterexample"].tier),
                         ("not_novel", "verified", "verified"))
        # DF-T8: a fully supported claim confirms nothing unless it confirms what the question asks.
        for answer in (None, "partly", "contradicts", "does_not_answer"):
            with self.subTest(answer=answer):
                self.assertEqual(self.finalize(proposal, [self.probe(answer=answer)], {})["evidence_tier"], "abstract")

    def test_gap_is_established_only_by_two_studies_with_their_own_verified_basis(self):
        both = reply("gap_candidates", candidates=[candidate(evidence=("E1", "E3"))])
        result = self.finalize(both, [], {"a": "verified_basis", "b": "verified_basis"})
        self.assertEqual((result["verdict"], result["candidates"][0].support), ("gap_established", "established"))
        self.assertEqual(result["evidence_tier"], "verified")
        # One study only: tentative.
        one = reply("gap_candidates", candidates=[candidate(evidence=("E1",))])
        self.assertEqual(self.finalize(one, [], {"a": "verified_basis"})["verdict"], "gap_tentative")
        # A verified basis this candidate did not cite or check is not its own evidence.
        borrowed = reply("gap_candidates", candidates=[candidate(evidence=("E2", "E4"))])
        result = self.finalize(borrowed, [], {"a": "verified_basis", "b": "verified_basis"})
        self.assertEqual(result["verdict"], "gap_tentative")
        self.assertEqual({item.reason for item in result["candidates"][0].contributors},
                         {"verified_for_another_question"})
        # Its own fully supported checks make that evidence its own.
        own = [VerificationCheck(study_id=study, version_id=f"{study}-v1", field="findings", question="q",
                                 purpose="candidate", candidate_index=0, status="verified", verdict="fully_supported",
                                 answer="confirms")
               for study in ("a", "b")]
        self.assertEqual(self.finalize(borrowed, own, {"a": "verified_basis", "b": "verified_basis"})["verdict"],
                         "gap_established")
        # A check whose claim is narrower than its question is not the candidate's own evidence (DF-T8).
        narrower = [own[0], own[1].model_copy(update={"answer": "partly"})]
        self.assertEqual(self.finalize(borrowed, narrower, {"a": "verified_basis", "b": "verified_basis"})["verdict"],
                         "gap_tentative")

    def test_rejected_or_failed_reasoning_is_insufficient_evidence(self):
        result = self.finalize(reply("gap_candidates", candidates=[candidate()]), [], {"b": "rejected"})
        self.assertEqual(result["verdict"], "insufficient_evidence")
        self.assertIn("candidate1:insufficient_support", result["rejected"])
        self.assertEqual(self.finalize(reply("insufficient_evidence"), [], {})["verdict"], "insufficient_evidence")


class SeededDecisionTests(unittest.TestCase):
    def setUp(self):
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        job = seed_scenario(directory / "jobs.sqlite", scenario("sc24-abstract-tier"))
        self.repo = job.repository()
        self.data = load_comparison_input(self.repo, corpus_id=job.corpus_id, index_config_key=job.index_config_key)
        self.snapshot = ComparisonEngine().assemble(self.data)
        self.settings = field_settings(output_tokens=400)

    def model(self, *contents):
        settings, sent = self.settings, []

        class Model:
            route = settings.model
            identity = "decision-fixture"

            def input_size(self, payload):
                return 300

            def complete(self, payload, timeout):
                sent.append(json.loads(payload["messages"][1]["content"]))
                content = contents[min(len(sent), len(contents)) - 1]
                return InferenceReply(served_model=self.route, input_tokens=300, output_tokens=80, content=content)

        return Model(), sent

    def investigate(self, calls):
        def run(item, budget):
            calls.append((item.study_id, item.version_id, item.field, budget))
            quote = "EdgeViT cut phone latency by 20%."
            passage = Passage(id="p1", study_id=item.study_id, document_id="d", page=2, start=0, end=len(quote),
                              quote=quote)
            return EvidenceResult(study_id=item.study_id, version_id=item.version_id, request_id="r", status="verified",
                                  claim=quote, citations=(passage,), calls=2, verdict="fully_supported",
                                  field=item.field)
        return run

    def decide(self, model, investigate):
        return make_decision(repo=self.repo, idea=IDEA, snapshot=self.snapshot, data=self.data, model=model,
                             settings=self.settings, investigate=investigate,
                             rebuild=lambda: (self.snapshot, self.data), screened=("edgevit",))

    def test_targeted_checks_use_readable_versions_and_distinct_studies(self):
        from research_gap.gaps.decide import prioritize_checks
        brief = BRIEF.model_copy(update={"readable_versions": {"a": BRIEF.evidence[0].version_id}})
        a, b = brief_payload(brief)["studies"]
        self.assertIn("E1", a["checkable_ids"])
        self.assertFalse(b["readable_full_text"])
        self.assertEqual(b["checkable_ids"], [])
        self.assertNotIn("checkable_ids", brief_payload(BRIEF)["studies"][0])
        draft = validate_reply(reply("gap_candidates", candidates=[
            candidate(evidence=("E1", "E3"), checks=[check("a", "metrics"), check("a"), check("b", "limitations")])
        ]), brief)
        self.assertEqual([(c.study_id, c.field) for c in prioritize_checks(draft)],
                         [("a", "methods"), ("b", "limitations"), ("a", "metrics")])

    def test_brief_lists_cited_evidence_and_unknowns_without_raw_identifiers(self):
        brief = build_brief(self.snapshot, self.data, IDEA)
        self.assertEqual([(item.alias, item.field, item.tier) for item in brief.evidence],
                         [("E1", "methods", "verified"), ("E2", "findings", "abstract")])
        payload = json.dumps(brief_payload(brief))
        self.assertNotIn("sc24-s1", payload)
        self.assertEqual(brief.unknown_fields["edgevit"], ("problem", "datasets", "metrics", "limitations"))
        self.assertEqual(full_text_version(self.data, "edgevit"), "openalex:edgevit-pub")

    def test_not_novel_verified_by_a_targeted_check_then_replayed_with_zero_calls(self):
        answer = json.dumps({"verdict": "not_novel", "candidates": [], "rationale": "EdgeViT already does it.",
                             "counterexample": counterexample("edgevit", evidence=("E1", "E2"),
                                                              probe=check("edgevit", "findings"))})
        model, sent = self.model(answer, judgement("confirms"))
        investigations = []
        result = self.decide(model, self.investigate(investigations))
        self.assertEqual((result.verdict, result.evidence_tier), ("not_novel", "verified"))
        self.assertEqual(result.counterexample.study_id, "edgevit")
        self.assertEqual(result.counterexample.check.answer, "confirms")
        self.assertEqual(investigations, [("edgevit", "openalex:edgevit-pub", "findings", 3)])
        # The checks and the answer judgement share the cap of 6: 2 check calls and 1 judgement.
        self.assertEqual([(item.stage, item.calls) for item in result.stages], [("decision", 1), ("verification", 3)])
        self.assertEqual(len(sent), 2)
        self.assertEqual(sent[0]["studies"][0]["study_id"], "edgevit")
        self.assertEqual([(item["question"], item["claim"]) for item in sent[1]["checks"]],
                         [("Does it distil?", "EdgeViT cut phone latency by 20%.")])

        silent, again = self.model("unused")
        replay = self.decide(silent, self.investigate(investigations))
        self.assertEqual(replay, result)
        self.assertEqual((again, len(investigations)), ([], 1))

    def test_a_claim_that_does_not_confirm_its_question_leaves_the_verdict_abstract(self):
        """Live run 12 (DF-T8): the check asked whether the policy adapts to remaining battery energy;
        the verified claim only said the policy has a threshold structure."""
        answer = json.dumps({"verdict": "not_novel", "candidates": [], "rationale": "EdgeViT already does it.",
                             "counterexample": counterexample("edgevit", evidence=("E1", "E2"),
                                                              probe=check("edgevit", "findings"))})
        for reply_text, expected, reason in ((judgement("partly"), "partly", "fixture"),
                                             (judgement("contradicts"), "contradicts", "fixture"),
                                             ("not json", None, "answer_not_judged:invalid_output")):
            with self.subTest(expected=expected):
                self.setUp()
                model, sent = self.model(answer, reply_text)
                result = self.decide(model, self.investigate([]))
                probe = result.counterexample.check
                self.assertEqual((probe.status, probe.verdict), ("verified", "fully_supported"))
                self.assertEqual((probe.answer, probe.answer_reason), (expected, reason))
                self.assertEqual((result.verdict, result.evidence_tier), ("not_novel", "abstract"))
                # Calls stay within the cap of 6: 2 for the check, the rest for judgement retries.
                self.assertLessEqual(result.stages[1].calls, 6)

    def test_invalid_replies_are_retried_within_the_bound_then_insufficient(self):
        model, sent = self.model("not json")
        result = self.decide(model, self.investigate([]))
        self.assertEqual(result.verdict, "insufficient_evidence")
        self.assertEqual(result.rejected, ("reasoner:invalid_output",))
        self.assertEqual(len(sent), 1 + self.settings.retries)
        self.assertIsNone(result.counterexample)

    def test_verification_skips_studies_without_full_text_and_respects_the_budget(self):
        probes = [VerificationCheck(study_id="edgevit", version_id="openalex:edgevit-preprint", field=field,
                                    question="q", purpose="candidate", candidate_index=0)
                  for field in ("findings", "methods", "metrics", "problem", "datasets")]
        probes.append(probes[0].model_copy(update={"study_id": "missing"}))
        calls = []
        done = run_checks(probes, self.data, self.investigate(calls), budget=8)
        self.assertEqual([item.status for item in done],
                         ["verified", "verified", "verified", "verified", "skipped", "skipped"])
        self.assertEqual([item.reason for item in done[4:]], ["verification_budget", "no_indexed_full_text"])
        self.assertEqual([budget for *_, budget in calls], [3, 3, 3, 2])
        self.assertTrue(all(item.version_id == "openalex:edgevit-pub" for item in done[:4]))

    def test_checks_never_spend_the_calls_kept_for_gaps(self):
        """Live run 9: checks used 7 of 15 calls and left the gap stage 2, too few to read a paper.
        The runner now passes a call budget; the checks and the answer judgement stop at it, and the
        reasoner call always runs. A check runs only when a judgement call is left after it."""
        answer = json.dumps({"verdict": "not_novel", "candidates": [], "rationale": "EdgeViT already does it.",
                             "counterexample": counterexample("edgevit", evidence=("E1", "E2"),
                                                              probe=check("edgevit", "findings"))})
        for budget, expected, status in ((4, [("edgevit", "openalex:edgevit-pub", "findings", 2)], "verified"),
                                         (3, [], "skipped")):
            with self.subTest(budget=budget):
                self.setUp()
                model, sent = self.model(answer, judgement("confirms"))
                investigations = []
                result = make_decision(repo=self.repo, idea=IDEA, snapshot=self.snapshot, data=self.data,
                                       model=model, settings=self.settings,
                                       investigate=self.investigate(investigations),
                                       rebuild=lambda: (self.snapshot, self.data), screened=("edgevit",),
                                       call_budget=budget)
                self.assertEqual(len(sent), 1 if status == "skipped" else 2)
                self.assertEqual(investigations, expected)
                self.assertEqual(result.counterexample.check.status, status)
                self.assertLessEqual(sum(item.calls for item in result.stages), budget)
                if status == "verified":
                    self.assertEqual(result.evidence_tier, "verified")
                if status == "skipped":
                    self.assertEqual(result.counterexample.check.reason, "verification_budget")
                    self.assertEqual(result.evidence_tier, "abstract")

    def test_result_contract_rejects_inconsistent_verdicts(self):
        base = dict(session_id="s", job_id="j", idea=IDEA, initial_snapshot_id="x", final_snapshot_id="x",
                    corpus_id="c", model="m")
        for verdict, extra in (("not_novel", {}), ("gap_tentative", {}), ("gap_established", {}),
                               ("insufficient_evidence", {"evidence_tier": "abstract"})):
            with self.subTest(verdict=verdict), self.assertRaises(ValidationError):
                DecisionResult(**base, verdict=verdict, **extra)


class RunnerTests(unittest.TestCase):
    def test_stages_run_in_order_with_rank_ordered_full_text_tries(self):
        self.run_runner(pinned=None)

    def test_replay_uses_the_pinned_first_snapshot_not_a_fresh_build(self):
        """Live run 8: verified answers joined the Engine 3 input, so a fresh build on replay differed
        and the decision re-ran (10 new calls). The first snapshot is pinned and reused."""
        make = self.run_runner(pinned="first")
        self.assertEqual(make.call_args.kwargs["snapshot"].snapshot_id, "first")

    def test_parallel_index_finishes_before_comparison(self):
        self.run_runner(None, overlap=True)

    def run_runner(self, pinned, overlap=False):
        from types import SimpleNamespace

        from research_gap.discovery.contracts import DiscoveryResult
        from research_gap.gaps import runner
        from research_gap.understanding.strategy_contracts import StrategyUsage

        ids = dict(session_id="s", job_id="j")
        # Shortlist order is the reverse of rank order: the tries must follow rank.
        # s18 has no open PDF location: it must not use up a full-text try.
        studies = tuple(ranked(f"s{i:02}", record(f"p{i}", abstract="A.",
                                                  url=None if i == 18 else f"https://example.org/{i}.pdf"),
                               rank=20 - i) for i in range(20))
        discovery = DiscoveryResult(**ids, idea=IDEA, selected=studies, status="complete", coverage={}, shortfall=0,
                                    stop_reason="test_fixture", model="fixture", ranker="fixture", provider_calls=0,
                                    model_calls=0, model_tokens=0, unresolved_calls=0, elapsed_seconds=0)
        jobs = SimpleNamespace(path=Path("unused.sqlite"),
                               view=lambda _: SimpleNamespace(status="completed", discovery=discovery))
        repo = SimpleNamespace(jobs=jobs, ids=ids, get=lambda _: None)
        top = [f"s{i:02}" for i in range(19, 7, -1)]
        usage = StrategyUsage.model_validate({name: 0 for name in StrategyUsage.model_fields
                                              if name not in {"estimated_cost", "calls_by_phase"}}
                                             | {"calls": 3, "input_tokens": 900, "output_tokens": 300,
                                                "estimated_cost": None, "calls_by_phase": {}})
        screening = SimpleNamespace(papers=[SimpleNamespace(study_id=item) for item in top], usage=usage,
                                    unscreened_study_ids=tuple(f"s{i:02}" for i in range(8)))
        outcome = lambda study, kind: SimpleNamespace(study_id=study, document=SimpleNamespace(availability=kind))
        batch = SimpleNamespace(time_limit_reached=False, corpus=SimpleNamespace(id="corpus"),
                                outcomes=[outcome("s19", "full_text"), outcome("s18", "abstract_only")])
        def acquire(*args, consumer=None, **kwargs):
            if consumer is not None:
                with consumer as submit:
                    for item in batch.outcomes:
                        submit(item)
            return batch

        acquisition = SimpleNamespace(run=unittest.mock.Mock(side_effect=acquire))
        index = SimpleNamespace(index=lambda item: SimpleNamespace(status="indexed"))
        snapshot = SimpleNamespace(snapshot_id="snap", matrix=SimpleNamespace(rows=()))
        stored = {"first": SimpleNamespace(snapshot_id="first", matrix=SimpleNamespace(rows=()))}
        decided = DecisionResult(session_id="s", job_id="j", idea=IDEA, verdict="insufficient_evidence",
                                 initial_snapshot_id=pinned or "snap", final_snapshot_id=pinned or "snap",
                                 corpus_id="corpus", model="m",
                                 stages=(runner.StageUsage(stage="decision", calls=1),))
        found = GapDiscoveryResult(session_id="s", job_id="j", corpus_id="corpus", snapshot_id=pinned or "snap",
                                   status="empty", model="m")
        events, settings = [], field_settings()
        with patch.object(runner, "run_preliminary_profiles", return_value=screening) as screen,                 patch.object(runner.ComparisonEngine, "run", return_value=(snapshot, False)),                 patch.object(runner, "load_comparison_input", return_value="data"),                 patch.object(runner, "worker_slot", return_value=unittest.mock.MagicMock()),                 patch.object(runner, "make_decision", return_value=decided) as make,                 patch.object(runner, "discover_gaps", return_value=found) as gaps,                 patch.object(runner, "pin_snapshot", side_effect=lambda repo, corpus, snapshot_id, settings: pinned
                             or snapshot_id),                 patch.object(runner, "stored_snapshot", side_effect=lambda repo, snapshot_id: stored[snapshot_id]):
            warmed = []
            result = runner.run_fast_path(repo=repo, acquisition=acquisition, index=index, model="model",
                                          settings=settings, index_config_key="key", overlap_index=overlap,
                                          progress=lambda stage, detail: events.append((stage, detail)),
                                          warm=lambda: warmed.append(True))
        self.assertEqual(warmed, [True])
        self.assertEqual(screen.call_args.kwargs, {"sentence_references": True, "limit": 12})
        self.assertEqual(acquisition.run.call_args.kwargs["full_text_studies"],
                         tuple(item for item in top if item != "s18")[:6])
        self.assertEqual(acquisition.run.call_args.kwargs["full_text_target"], 3)
        if overlap:
            self.assertEqual(events.pop(1)[0], "index_wait")
        self.assertEqual([stage for stage, _ in events], ["screen", "acquire", "index", "compare", "decide", "gaps"])
        self.assertEqual(events[2][1]["indexed"], 2)
        self.assertEqual(events[2][1]["overlap"], overlap)
        # The decision and its checks get the 18-call cap minus the 8 kept for gaps and 3 screening calls.
        self.assertEqual(make.call_args.kwargs["call_budget"], 7)
        # The gap stage gets what is left of the 18-call cap after 3 screening calls and 1 decision call.
        self.assertEqual(gaps.call_args.kwargs["max_calls"], 14)
        self.assertIs(gaps.call_args.kwargs["verdict"], decided)
        self.assertIs(result.gaps, found)
        self.assertEqual(events[1][1]["full_text"], ["s19"])
        self.assertEqual(make.call_args.kwargs["screened"], tuple(sorted(top)))
        self.assertEqual(len(make.call_args.kwargs["unscreened"]), 8)
        self.assertEqual(make.call_args.kwargs["settings"].output_tokens, 2500)
        self.assertEqual([item.stage for item in result.stages],
                         ["screen", "acquire", "index", "compare", "decision", "gaps"])
        self.assertEqual(result.stages[0].calls, 3)
        return make

    def test_the_pin_records_the_first_snapshot_once(self):
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        jobs = JobRepository(directory / "jobs.sqlite")
        jobs.initialize()
        repo = AcquisitionRepository(jobs, jobs.submit(SubmitResearch(idea=IDEA)))
        settings = field_settings()
        self.assertEqual(runner.pin_snapshot(repo, "corpus", "first", settings), "first")
        self.assertEqual(runner.pin_snapshot(repo, "corpus", "later", settings), "first")
        self.assertEqual(runner.pin_snapshot(repo, "other-corpus", "later", settings), "later")

    def test_fast_path_bounds_are_checked(self):
        from research_gap.gaps.runner import FastPathConfig

        for bad in ({"screened": 0}, {"screened": 26}, {"full_text_target": 7}, {"full_text_tries": 13},
                    {"acquisition_seconds": 0}):
            with self.subTest(bad=bad), self.assertRaises(ValueError):
                FastPathConfig(**bad)


if __name__ == "__main__":
    unittest.main()
