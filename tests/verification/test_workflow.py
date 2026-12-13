"""EV-T09: the Engine 5 controller, the round checks and the CLI."""

import io
import json
import os
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from research_gap.comparison.engine2_adapter import load_comparison_input
from research_gap.jobs.worker import worker_slot
from research_gap.understanding.preliminary import critic_studies
from research_gap.understanding.strategy_contracts import InferenceReply
from research_gap.verification import __main__ as cli
from research_gap.verification import workflow
from research_gap.verification.contracts import VerificationLimits
from research_gap.verification.store import load_fast_path
from research_gap.verification.workflow import run_slot, run_verification

from verification import fixtures
from verification.fakes import FakeRanker, RoutedModel, ScriptedCritic
from verification.harness import Engine5Job, pool_observations, record

S1 = "S1-four-outcomes"
STAGES = ["plan", "search", "screen", "acquire", "index", "rebuild", "check", "reassess"]
CHECK_SENTENCES = [item["quote"] for item in fixtures.load()["checks"]]


def routed(e5: Engine5Job, scenario=S1, **options) -> RoutedModel:
    return RoutedModel(e5.critic_settings, ScriptedCritic(fixtures.script(scenario)), pool_observations(),
                       CHECK_SENTENCES, **options)


def parts(e5: Engine5Job, model, providers=None, *, adjudicate=False) -> dict:
    """`adjudicate=False`: the EV-T09/T10 tests pin the critic layer alone; EV-T12 tests turn it on."""
    return dict(repo=e5.repo, model=model, settings=e5.critic_settings, acquisition=e5.acquisition, index=e5.index,
                index_config_key=e5.job.index_config_key, providers=providers or e5.providers(), ranker=FakeRanker(),
                clock=e5.clock, wait=e5.clock.wait, adjudicate=adjudicate)


def run(e5: Engine5Job, model=None, *, providers=None, limits=VerificationLimits(), on_line=None):
    lines = []

    def progress(stage, detail):
        lines.append((stage, detail))
        if on_line:
            on_line(stage, detail)
    model = model or routed(e5)
    result = run_verification(**parts(e5, model, providers), limits=limits, progress=progress)
    return result, lines, model


def fast_path_rows(e5: Engine5Job) -> list:
    with e5.job.jobs.connect() as db:
        return db.execute("""SELECT strategy, document_id, operation, payload FROM engine2_strategy_plans
            WHERE strategy IN ('decision', 'gap_discovery') ORDER BY strategy, document_id, operation""").fetchall()


def quotes(data) -> dict[str, str]:
    """Evidence ID -> quote, for claim citations and abstract observations."""
    found = {span.evidence_id: span.quote for study in data.studies for claim in study.claims
             for span in claim.citations if span.resolved}
    found.update({item.span.evidence_id: item.span.quote for study in data.studies for item in study.observations
                  if item.span.resolved})
    return found


class FourOutcomes(TestCase):
    """S1 once, end to end (T09-1, T09-2, T09-3, T09-4, T09-16, T09-17)."""

    @classmethod
    def setUpClass(cls):
        cls.directory = Path(cls.enterClassContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        cls.e5 = Engine5Job(cls.directory)
        cls.before = fast_path_rows(cls.e5)
        cls.result, cls.lines, cls.model = run(cls.e5)
        cls.data = load_comparison_input(cls.e5.repo, corpus_id=cls.result.final_corpus_id,
                                         index_config_key=cls.e5.job.index_config_key)
        cls.names = {revision.id: label for label, revision in cls.e5.job.revisions.items()}
        for revision in cls.result.revisions:
            if revision.id not in cls.names:
                cls.names[revision.id] = cls.names[revision.previous_revision_id] + "'"

    def test_s1_end_to_end(self):  # T09-1
        expected = fixtures.scenario(S1)["expected"]
        found = quotes(self.data)
        for entry in expected["final"]:
            decision = self.result.final[f"gap-{entry['gap']}"]
            decisive = (decision.decision.conflicting_ids if decision.decision.outcome == "reject"
                        else decision.decision.supporting_ids if decision.decision.outcome == "retain" else ())
            self.assertEqual(
                (self.names[decision.decision.revision_id], decision.decision.outcome, decision.evidence_tier,
                 decision.stops_search if entry["outcome"] != "uncertain" else False, list(decision.reason_codes)),
                (entry["revision"], entry["outcome"], entry["tier"], entry["stops_search"], entry["reason_codes"]),
                entry["gap"])
            # A verified citation quotes its passage (cut at a fixed length); the dataset gives the sentence the
            # passage must contain. An abstract span quotes the sentence itself.
            shown = sorted((self.e5.label(next(study.study_id for study in self.data.studies
                                               if evidence_id in quotes_of(study))), found[evidence_id])
                           for evidence_id in decisive)
            wanted = sorted(tuple(item) for item in entry["decisive"])
            self.assertEqual([label for label, _ in shown], [label for label, _ in wanted], entry["gap"])
            for (_, quote), (_, sentence) in zip(shown, wanted):
                self.assertIn(sentence, quote, entry["gap"])
        self.assertEqual((self.result.attempted_studies, self.result.remaining_study_slots, self.result.model_calls),
                         (expected["attempted_studies"], expected["remaining_study_slots"], expected["model_calls"]))
        self.assertEqual((self.result.status, self.result.stop_reason), ("complete", "max_rounds"))
        for outcome, wanted in zip(self.result.rounds, expected["rounds"], strict=True):
            queries = {}
            for query in outcome.queries:
                label = self.names[query.revision_id]
                queries[label] = queries.get(label, 0) + 1
            self.assertEqual(queries, wanted["queries"])
            self.assertEqual(outcome.new_studies_attempted, wanted["new_studies_attempted"])
            self.assertEqual(sorted(self.e5.label(study) for study in outcome.full_text_studies), wanted["full_text"])
            self.assertEqual([(self.e5.label(item.study_id), item.field, item.status) for item in outcome.checks],
                             [(item["study"], item["field"], item["status"]) for item in wanted["checks"]])
            self.assertEqual(sorted(gap.removeprefix("gap-") for gap in outcome.early_stopped_gap_ids),
                             sorted(wanted["early_stopped"]))
            self.assertEqual((outcome.existing_hits, outcome.ambiguous_hits),
                             (wanted["existing_hits"], wanted["ambiguous_hits"]))
        new = [[self.e5.label(study.id) for study in critic_studies(self.e5.repo, before=2)],
               [self.e5.label(study.id) for study in critic_studies(self.e5.repo)
                if study not in critic_studies(self.e5.repo, before=2)]]
        # The frozen lists are sets; the selection order itself is EV-T05's round-robin (N1, N2, N3, N6).
        self.assertEqual([sorted(item) for item in new], [sorted(item["new_studies"]) for item in expected["rounds"]])

    def test_a_check_does_not_hide_other_abstract_statements(self):  # brief rule (EV-G, EV-04)
        from research_gap.comparison.repository import ComparisonRepository
        from research_gap.verification.critic import scoped_brief
        with worker_slot(self.e5.job.database):
            snapshot = ComparisonRepository(self.e5.repo).get(self.result.final_snapshot_id)
        n1 = next(study.id for study in critic_studies(self.e5.repo) if self.e5.label(study.id) == "N1")
        brief = scoped_brief(snapshot, self.data, self.e5.job.idea, list(self.e5.job.revisions.values()),
                             critic_ids=[n1])
        findings = [(item.tier, item.quotes[0]) for item in brief.evidence if item.study_id == n1
                    and item.field == "findings"]
        self.assertEqual([tier for tier, _ in findings], ["verified", "abstract"])
        self.assertIn("1.8 J", findings[0][1])
        self.assertEqual(findings[1][1], "Each device sends 42 kB per training round.")
        row = next(row for row in snapshot.matrix.rows if row.study_id == n1)
        from research_gap.comparison.contracts import FACTUAL_STATUSES
        self.assertIn(row.cells["findings"].status, FACTUAL_STATUSES)   # gaps/brief.py would list the claim only
        self.assertEqual(len(build_brief_items(snapshot, self.data, self.e5.job.idea, n1)), 1)
        self.assertEqual(len({item.alias for item in brief.evidence}), len(brief.evidence))

    def test_calls_per_round_and_in_total(self):  # T09-2
        calls = {}
        for stage, detail in self.lines:
            if "calls" in detail and stage != "finish":
                key = (detail["round"], stage)
                calls[key] = calls.get(key, 0) + detail["calls"]
        expected = fixtures.scenario(S1)["expected"]["rounds"]
        for number, wanted in enumerate(expected, 1):
            stages = {"plan": "plan", "screen": "screen", "check": "check", "reassess": "reassess"}
            self.assertEqual({name: calls.get((number, stage), 0) for name, stage in stages.items()}, wanted["calls"])
        self.assertTrue(all(item.calls <= 8 for item in self.result.rounds))
        self.assertEqual([item.calls for item in self.result.rounds], [5, 3])
        self.assertEqual(self.result.model_calls, self.e5.ledger.calls_used())
        self.assertLessEqual(self.result.model_calls, 16)
        self.assertEqual(len(self.model.log), self.result.model_calls)

    def test_stage_order(self):  # T09-3
        self.assertEqual([stage for stage, _ in self.lines], [*STAGES, *STAGES, "finish"])
        self.assertEqual([detail.get("round") for stage, detail in self.lines if stage != "finish"],
                         [1] * 8 + [2] * 8)

    def test_replay_makes_no_call(self):  # T09-4
        providers = self.e5.providers()
        again, lines, model = run(self.e5, routed(self.e5), providers=providers)
        self.assertEqual(model.log, [])
        self.assertEqual([call for provider in providers for call in provider.calls], [])
        self.assertEqual(again.model_dump_json(), self.result.model_dump_json())
        self.assertEqual(lines, [("finish", {"status": "complete", "replayed": True, "calls": 0})])

    def test_fast_path_results_are_unchanged(self):  # T09-16
        self.assertEqual(fast_path_rows(self.e5), self.before)
        self.assertEqual(load_fast_path(self.e5.repo).gaps_key, self.result.gaps_key)

    def test_final_snapshot_holds_the_new_studies_and_resolves_every_decision(self):  # T09-17
        rows = {row.study_id for row in self.data.studies}
        self.assertTrue({study.id for study in critic_studies(self.e5.repo)} <= rows)
        found = quotes(self.data)
        for decision in self.result.final.values():
            cited = (*decision.decision.supporting_ids, *decision.decision.conflicting_ids)
            self.assertTrue(set(cited) <= set(found), decision.gap_id)
            self.assertEqual(decision.decision.corpus_id, self.result.final_corpus_id)


def build_brief_items(snapshot, data, idea, study_id) -> list:
    from research_gap.gaps.brief import build_brief
    return [item for item in build_brief(snapshot, data, idea).evidence
            if item.study_id == study_id and item.field == "findings"]


def quotes_of(study) -> set[str]:
    return ({span.evidence_id for claim in study.claims for span in claim.citations}
            | {item.span.evidence_id for item in study.observations})


class Case(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.e5 = Engine5Job(self.directory)

    def three_full_texts(self):
        """One more counter-query study and two supporting-query studies, all with a PDF."""
        for name in ("pdfa", "pdfb", "pdfc"):
            self.e5.server.pages[f"https://pdf.example.invalid/{name}.pdf"] = f"Full text of {name}. It is long enough."
        extra = {"federated keyword spotting energy microcontroller": {"openalex": [record("pdfa", pdf=True)]},
                 "multilingual keyword spotting": {"openalex": [record("pdfb", pdf=True), record("pdfc", pdf=True)]}}
        return self.e5.providers(extra=extra)

    def label(self, study_id):
        label = self.e5.label(study_id)
        return label.removeprefix("openalex:W-e5-")


class BriefFitTests(Case):
    """T09-19: the priority order of the critic calls and the report of left-out studies."""

    def test_priority_is_newest_round_then_examined_then_older_rounds(self):  # T09-19
        calls = []
        real = workflow.run_critic

        def recording(*args, **options):
            calls.append((options["stage"], options["round_number"], tuple(options["priority"])))
            return real(*args, **options)
        with mock.patch.object(workflow, "run_critic", recording):
            result, lines, _ = run(self.e5)
        examined = sorted({study for bundle in load_fast_path(self.e5.repo).gaps.candidates
                           for study in bundle.metadata.examined_study_ids})
        first = [study.id for study in critic_studies(self.e5.repo, before=2)]
        second = [study.id for study in critic_studies(self.e5.repo) if study.id not in first]
        self.assertTrue(first and second)
        orders = {(stage, number): priority for stage, number, priority in calls}

        def own(priority):          # the examined studies of the call's active gaps, sorted
            part = [study for study in priority if study not in {*first, *second}]
            self.assertTrue(set(part) <= set(examined))
            self.assertEqual(part, sorted(part))
            return part
        self.assertEqual(orders[("plan", 1)], (*own(orders[("plan", 1)]),))
        self.assertEqual(orders[("reassess", 1)], (*first, *own(orders[("reassess", 1)])))
        self.assertEqual(orders[("plan", 2)], (*first, *own(orders[("plan", 2)])))
        self.assertEqual(orders[("reassess", 2)], (*second, *own(orders[("reassess", 2)]), *first))
        # S1 fits: nothing is left out, so nothing is reported.
        self.assertEqual([item.critic_omitted for item in result.rounds], [{}, {}])
        self.assertEqual({detail["omitted"] for stage, detail in lines if stage in {"plan", "reassess"}}, {0})

    def test_left_out_studies_are_reported_per_stage(self):  # T09-19
        real = workflow.run_critic

        def truncating(*args, **options):
            result = real(*args, **options)
            if options["stage"] == "reassess" and options["round_number"] == 1:
                return replace(result, omitted=("study-left-out",))
            return result
        with mock.patch.object(workflow, "run_critic", truncating):
            result, lines, _ = run(self.e5)
        self.assertEqual(result.rounds[0].critic_omitted, {"reassess": ("study-left-out",)})
        self.assertEqual(result.rounds[1].critic_omitted, {})
        reassess = [detail for stage, detail in lines if stage == "reassess"]
        self.assertEqual([detail["omitted"] for detail in reassess], [1, 0])

class CheckTests(Case):
    def test_two_checks_counter_first(self):  # T09-7
        limits = VerificationLimits(max_rounds=1, max_full_text_per_round=3)
        result, _, model = run(self.e5, providers=self.three_full_texts(), limits=limits)
        round_one = result.rounds[0]
        self.assertEqual(len(round_one.full_text_studies), 3)
        self.assertEqual([(self.label(item.study_id), item.purpose, item.field, item.calls)
                          for item in round_one.checks],
                         [("N1", "counterexample", "findings", 2), ("pdfa", "counterexample", "findings", 2)])
        self.assertEqual(model.kinds().count("read") + model.kinds().count("verify"), 4)
        self.assertIn("pdfb", {self.label(study) for study in round_one.full_text_studies})

    def test_three_calls_left_allow_one_check_and_keep_the_reassessment(self):  # T09-8
        limits = VerificationLimits(max_rounds=1, max_full_text_per_round=3, max_luna_calls=6)
        result, lines, model = run(self.e5, providers=self.three_full_texts(), limits=limits)
        kinds = model.kinds()
        self.assertEqual(kinds, ["plan", "screen", "screen", "read", "verify", "reassess"])
        checks = result.rounds[0].checks
        self.assertEqual([(item.calls, item.status) for item in checks], [(2, "verified"), (0, "skipped")])
        self.assertEqual(checks[1].reason, "verification_budget")
        self.assertEqual(result.model_calls, 6)


class BudgetTests(Case):
    def test_invalid_plan_still_searches_and_never_grants_support(self):
        def answer(kind, sent):
            if kind == "plan":
                return {"items": [{"outcome": "malformed"}]}
            return {"items": []}
        model = RoutedModel(self.e5.critic_settings, answer, pool_observations())
        options = dict(**parts(self.e5, model), targeted_checks=True,
                       limits=VerificationLimits(max_rounds=1, max_queries_per_round=3))
        result = run_verification(**options)
        self.assertEqual(model.kinds().count("plan"), 1)
        self.assertEqual(len(result.rounds[0].queries), 3)
        self.assertTrue(all(q.side == "counter" for q in result.rounds[0].queries))
        self.assertGreater(result.provider_calls, 0)
        self.assertEqual(result.status, "partial")
        self.assertTrue(all(x.decision.outcome == "uncertain" for x in result.final.values()))
        before = list(model.kinds())
        self.assertEqual(run_verification(**options), result)
        self.assertEqual(model.kinds(), before)

    def test_one_call_left_runs_only_the_reassessment(self):  # T09-9
        def undecided(kind, sent):
            return {"items": [{"revision": item["number"], "outcome": "uncertain", "supporting": [],
                               "conflicting": [], "reason": "No new evidence.", "refined_claim": None,
                               "refined_rationale": None, "refined_question": None, "queries": []}
                              for item in sent["revisions"]]}
        model = RoutedModel(self.e5.critic_settings, undecided, pool_observations())
        result, lines, model = run(self.e5, model, limits=VerificationLimits(max_luna_calls=1))
        self.assertEqual(model.kinds(), ["reassess"])
        self.assertEqual((result.model_calls, len(result.rounds), result.status), (1, 1, "partial"))
        plan = next(detail for stage, detail in lines if stage == "plan")
        self.assertEqual((plan["calls"], plan["error"]), (0, "plan_budget_or_retry_limit"))
        self.assertTrue(all(item.decision.outcome == "uncertain" for item in result.final.values()))

    def test_the_time_cap_stops_before_round_two(self):  # T09-10
        def late(stage, detail):
            if (stage, detail.get("round")) == ("reassess", 1):
                self.e5.clock.now += 700
        result, lines, model = run(self.e5, on_line=late)
        self.assertEqual((len(result.rounds), result.stop_reason, result.status), (1, "time_limit", "partial"))
        self.assertNotIn(2, {detail.get("round") for _, detail in lines})
        g3 = result.final["gap-G3"]
        g4 = result.final["gap-G4"]
        self.assertEqual((g3.decision.outcome, g3.reason_codes), ("uncertain", ("refined_without_recheck",)))
        self.assertEqual((g4.decision.outcome, g4.reason_codes), ("uncertain", ("budget_exhausted",)))
        self.assertEqual(result.final["gap-G1"].decision.outcome, "reject")

    def test_a_quota_stop_ends_dispatch(self):  # T09-11
        def quota(kind, sent):
            if kind == "screen":
                return InferenceReply(content="", served_model=self.e5.critic_settings.model,
                                      error="provider_quota_or_rate_limit")
        result, lines, model = run(self.e5, routed(self.e5, fail=quota))
        self.assertEqual(model.kinds(), ["plan", "screen"])
        self.assertEqual((result.stop_reason, result.status), ("provider_quota", "partial"))
        self.assertEqual([stage for stage, _ in lines][-1], "finish")
        self.assertNotIn("reassess", [stage for stage, _ in lines])
        self.assertEqual(len(result.final), 5)

    def test_no_candidates(self):  # T09-5
        fast = load_fast_path(self.e5.repo)
        empty = fast.gaps.model_copy(update={"candidates": (), "status": "empty"})
        with mock.patch("research_gap.verification.workflow.load_fast_path",
                        return_value=type(fast)(**{**fast.__dict__, "gaps": empty})):
            result, lines, model = run(self.e5)
        self.assertEqual((result.status, result.stop_reason, result.model_calls, result.rounds, model.log),
                         ("empty", "no_candidates", 0, (), []))


class CliTests(Case):
    def main(self, *extra, model=None, settings=None, database=None):
        model = model or routed(self.e5)

        @contextmanager
        def build(args, settings):
            yield parts(self.e5, model)
        stdout, stderr = io.StringIO(), io.StringIO()
        argv = ["--database", str(database or self.e5.job.database), "--session-id", self.e5.repo.scope[0],
                "--job-id", self.e5.repo.scope[1], "--storage", str(self.directory / "sources"),
                "--vector-path", str(self.directory / "vectors"), *extra]
        with (mock.patch.object(cli, "build", build),
              mock.patch.object(cli, "settings_from_environment",
                                return_value=settings or self.e5.critic_settings),
              redirect_stdout(stdout), redirect_stderr(stderr)):
            code = cli.main(argv)
        return code, stdout.getvalue(), stderr.getvalue()

    def test_fast_path_not_run(self):  # T09-6
        from datetime import date

        from research_gap.acquisition.repository import AcquisitionRepository
        from research_gap.jobs.contracts import SubmitResearch
        from research_gap.jobs.repository import JobRepository
        jobs = JobRepository(self.directory / "fresh.sqlite3")
        jobs.initialize()
        ids = jobs.submit(SubmitResearch(idea="An idea without a fast path", date_from=date(2020, 1, 1),
                                         language="en"))
        repo = AcquisitionRepository(jobs, ids)

        @contextmanager
        def build(args, settings):
            yield {**parts(self.e5, routed(self.e5)), "repo": repo}
        stderr = io.StringIO()
        argv = ["--database", str(jobs.path), "--session-id", ids.session_id, "--job-id", ids.job_id,
                "--storage", str(self.directory / "s"), "--vector-path", str(self.directory / "v")]
        with (mock.patch.object(cli, "build", build),
              mock.patch.object(cli, "settings_from_environment", return_value=self.e5.critic_settings),
              redirect_stdout(io.StringIO()), redirect_stderr(stderr)):
            code = cli.main(argv)
        self.assertEqual(code, 1)
        error = json.loads(stderr.getvalue().strip().splitlines()[-1])["error"]
        self.assertIn("run the fast path first", error)

    def test_rounds_one(self):  # T09-12
        code, stdout, stderr = self.main("--rounds", "1")
        result = json.loads(stdout)
        self.assertEqual((code, len(result["rounds"]), result["stop_reason"]), (0, 1, "rounds_limit"))
        self.assertEqual((result["final"]["gap-G4"]["decision"]["outcome"], result["final"]["gap-G4"]["reason_codes"]),
                         ("uncertain", ["not_reached"]))
        # The CLI refuses a new revision once there is no search round left.
        final = result["final"]["gap-G3"]
        self.assertEqual(final["decision"]["outcome"], "uncertain")
        self.assertEqual(final["reason_codes"], ["refinement_requires_recheck", "not_reached"])
        self.assertFalse(any(r["gap_id"] == "gap-G3" and r["previous_revision_id"]
                             for r in result["revisions"]))
        self.assertEqual([json.loads(line)["stage"] for line in stderr.splitlines()], [*STAGES, "finish"])

    def test_rounds_three_is_refused(self):  # T09-13
        with self.assertRaises(SystemExit) as raised:
            self.main("--rounds", "3")
        self.assertEqual(raised.exception.code, 2)

    def test_a_second_run_is_busy(self):  # T09-14
        with run_slot(self.e5.job.database):
            code, stdout, stderr = self.main()
        self.assertEqual((code, stdout), (1, ""))
        self.assertIn("already active", json.loads(stderr.strip().splitlines()[-1])["error"])
        with worker_slot(self.e5.job.database):          # the short stage slot is still free afterwards
            pass

    def test_metered_billing_is_refused(self):  # T09-15
        metered = self.e5.critic_settings.model_copy(update={"billing_mode": "metered"})
        with self.assertRaises(SystemExit) as raised:
            self.main(settings=metered)
        self.assertEqual(raised.exception.code, 2)

    def test_no_secret_in_the_output(self):  # T09-18
        secrets = {"OMNIROUTE_API_KEY": "sk-e5-test-secret-1", "CORE_API_KEY": "core-e5-test-secret-2",
                   "OPENALEX_API_KEY": "oa-e5-test-secret-3"}
        with mock.patch.dict(os.environ, secrets):
            code, stdout, stderr = self.main("--rounds", "1")
        self.assertEqual(code, 0)
        for value in secrets.values():
            self.assertNotIn(value, stdout + stderr)
        self.assertNotIn("API_KEY", stdout + stderr)
