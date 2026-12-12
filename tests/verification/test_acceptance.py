"""EV-T10: offline acceptance on `engine5-critic-v1` and `edge-latency-v1` (EV-V01 to EV-V05, EV-05 audit,
determinism). Every run goes through `run_verification`; S1 also runs through the CLI `main`."""

import io
import json
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from research_gap.comparison.engine import ComparisonEngine
from research_gap.comparison.engine2_adapter import load_comparison_input
from research_gap.contracts import CandidateRevision, Decision
from research_gap.discovery.providers import SearchError
from research_gap.gaps.brief import build_brief
from research_gap.verification import __main__ as cli
from research_gap.verification.contracts import CriticItemReply, VerificationResult
from research_gap.verification.critic import CriticRound, corpus_documents, validate_items
from research_gap.verification.reconciler import Reconciler
from research_gap.verification.search import SearchRound
from research_gap.verification.store import DOCUMENT

from comparison.direct import edge_latency_input
from verification import fixtures
from verification.fakes import FrozenProvider, RoutedModel, ScriptedCritic
from verification.harness import SOURCES, Engine5Job, pool_observations
from verification.test_workflow import CHECK_SENTENCES, parts, quotes, run

RUNS: list[tuple[Engine5Job, VerificationResult]] = []     # every acceptance run, for the EV-05 audit


def scenario_run(directory: Path, name: str, *, padding=0, providers=None, fixed_ids=False):
    e5 = Engine5Job(directory, scenario=name, padding=padding, fixed_ids=fixed_ids)
    model = RoutedModel(e5.critic_settings, ScriptedCritic(fixtures.script(name)), pool_observations(),
                        CHECK_SENTENCES)
    result, lines, model = run(e5, model, providers=providers or e5.providers(name))
    RUNS.append((e5, result))
    return e5, result, lines, model


def names(e5: Engine5Job, result) -> dict[str, str]:
    labels = {revision.id: label for label, revision in e5.job.revisions.items()}
    for revision in result.revisions:
        if revision.id not in labels:
            labels[revision.id] = labels[revision.previous_revision_id] + "'"
    return labels


def history(e5, result, gap_label):
    labels = names(e5, result)
    return [(labels[item.decision.revision_id], item.stage, item.decision.outcome, list(item.reason_codes))
            for item in result.decisions if item.gap_id == f"gap-{gap_label}"]


class Acceptance(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = Path(cls.enterClassContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        cls.s1 = scenario_run(cls.directory / "s1", "S1-four-outcomes")

    def test_v01_four_outcomes_and_the_edge_latency_trace(self):  # T10-V01
        e5, result, _, _ = self.s1
        outcomes = {item.decision.outcome for item in result.decisions}
        self.assertEqual(outcomes, {"retain", "refine", "reject", "uncertain"})
        # The CLI gives the same result (replayed from the ledger).
        @contextmanager
        def build(args, settings):
            yield parts(e5, RoutedModel(e5.critic_settings, ScriptedCritic(fixtures.script("S1-four-outcomes")),
                                        pool_observations(), CHECK_SENTENCES))
        stdout = io.StringIO()
        argv = ["--database", str(e5.job.database), "--session-id", e5.repo.scope[0], "--job-id", e5.repo.scope[1],
                "--storage", str(e5.directory / "sources"), "--vector-path", str(e5.directory / "vectors")]
        with (mock.patch.object(cli, "build", build),
              mock.patch.object(cli, "settings_from_environment", return_value=e5.critic_settings),
              redirect_stdout(stdout), redirect_stderr(io.StringIO())):
            self.assertEqual(cli.main(argv), 0)
        self.assertEqual(json.loads(stdout.getvalue()), result.model_dump(mode="json"))
        self.assertEqual(edge_latency_trace(self, e5), [("uncertain", "starting-v1", ("needs_search",)),
                                                        ("reject", "expanded-v2", ())])

    def test_v02_refinement_is_rechecked(self):  # T10-V02
        e5, result, _, _ = self.s1
        expected = fixtures.scenario("S1-four-outcomes")["expected"]["history"]["G3"]
        self.assertEqual(history(e5, result, "G3"), [(*row[:3], row[3]) for row in expected])
        g3 = next(item for item in result.revisions if item.previous_revision_id == "rev-G3")
        self.assertEqual((g3.gap_id, result.final["gap-G3"].decision.revision_id), ("gap-G3", g3.id))
        e6, late, _, _ = scenario_run(self.directory / "s6", "S6-refine-late")
        labels = names(e6, late)
        chain = [labels[item.id] for item in late.revisions if item.gap_id == "gap-G3"]
        self.assertEqual(chain, fixtures.scenario("S6-refine-late")["expected"]["chain"])
        final = late.final["gap-G3"]
        self.assertEqual((labels[final.decision.revision_id], final.decision.outcome, final.reason_codes,
                          final.decision.supporting_ids), ("G3''", "uncertain", ("refined_without_recheck",), ()))

    def test_v03_cross_candidate(self):  # T10-V03
        e5, result, _, _ = self.s1
        expected = fixtures.scenario("S1-four-outcomes")["expected"]["cross_candidate"]
        selection = SearchRound.model_validate(e5.ledger.get(DOCUMENT, "round:1:selection"))
        decided = next(item for item in result.decisions
                       if item.gap_id == f"gap-{expected['gap']}" and item.stage == "reassess")
        data = load_comparison_input(e5.repo, corpus_id=decided.decision.corpus_id,
                                     index_config_key=e5.job.index_config_key)
        owners = {evidence_id: study.study_id for study in data.studies
                  for evidence_id in {span.evidence_id for claim in study.claims for span in claim.citations}
                  | {item.span.evidence_id for item in study.observations}}
        decider = {owners[evidence_id] for evidence_id in decided.decision.conflicting_ids}
        self.assertEqual({e5.label(study) for study in decider}, {expected["decided_by"]})
        self.assertEqual(selection.hits[decider.pop()],
                         (f"{e5.job.revisions[expected['found_by_query_of']].id}:counter",))
        own = selection.selection_reason[f"{e5.job.revisions[expected['gap']].id}:counter"]
        self.assertEqual(own == "selected", expected["own_query_found_new_studies"])

    def test_v04_limits_and_early_stop(self):  # T10-V04
        e5, result, _, _ = self.s1
        expected = fixtures.scenario("S2-early-stop")["expected"]
        labels = names(e5, result)
        self.assertEqual(sorted({labels[query.revision_id] for query in result.rounds[1].queries}),
                         sorted(expected["round2_queries_only_for"]))
        # S3: existing copies use no slot; the title-only match X is a new, ambiguous study; nothing merges.
        e3, dedupe, _, _ = scenario_run(self.directory / "s3", "S3-dedupe")
        wanted = fixtures.scenario("S3-dedupe")["expected"]["round1"]
        selection = SearchRound.model_validate(e3.ledger.get(DOCUMENT, "round:1:selection"))
        round_one = dedupe.rounds[0]
        self.assertEqual((round_one.existing_hits, round_one.ambiguous_hits, round_one.new_studies_attempted),
                         (wanted["existing_hits"], wanted["ambiguous_hits"], wanted["new_studies_attempted"]))
        self.assertEqual(sorted(e3.label(study.id) for study in selection.selected), sorted(wanted["new_studies"]))
        self.assertEqual({e3.label(study) for study in selection.existing.values()}, set(wanted["existing"].values()))
        # S4: 25 attempted before, 10 per round, 45 in all, at most 2 rounds.
        wanted = fixtures.scenario("S4-caps")["expected"]
        e4, caps, _, _ = scenario_run(self.directory / "s4", "S4-caps", padding=19)
        self.assertEqual([item.new_studies_attempted for item in caps.rounds], wanted["round_attempted"])
        self.assertEqual((caps.attempted_studies, caps.remaining_study_slots, len(caps.rounds)),
                         (wanted["attempted_studies"], wanted["remaining_study_slots"], wanted["max_rounds_opened"]))
        self.assertLessEqual(caps.model_calls, 16)

    def test_v05_outage(self):  # T10-V05
        directory = self.directory / "s5"
        e5 = Engine5Job(directory, scenario="S5-outage")
        model = RoutedModel(e5.critic_settings, ScriptedCritic(fixtures.script("S5-outage")), pool_observations())
        # Down for the whole run: an error for every attempt (6 queries a source, with a retry each).
        down = [FrozenProvider(source, script=[SearchError("connection_error", True)] * 100, clock=e5.clock)
                for source in SOURCES]
        result, _, model = run(e5, model, providers=down)
        RUNS.append((e5, result))
        expected = fixtures.scenario("S5-outage")["expected"]
        self.assertNotIn("retain", {item.decision.outcome for item in result.final.values()})
        labels = names(e5, result)
        self.assertEqual({labels[item.decision.revision_id]: (item.decision.outcome, list(item.reason_codes))
                          for item in result.final.values()},
                         {item["revision"]: (item["outcome"], item["reason_codes"]) for item in expected["final"]})
        self.assertEqual([item.new_studies_attempted for item in result.rounds], expected["new_studies_attempted"])
        self.assertEqual(sum(item.corpus_id_before != item.corpus_id_after for item in result.rounds),
                         expected["corpus_changes"])
        for item in result.rounds:
            self.assertEqual({source: value.status for source, value in item.coverage.items()}, expected["coverage"])
        self.assertEqual((result.model_calls, result.status), (expected["model_calls"], "partial"))

    def test_z_ev05_audit_over_every_run(self):  # T10-A1 (runs after the others in this class)
        self.assertGreaterEqual(len(RUNS), 4)
        violations = []
        for e5, result in RUNS:
            documents = corpus_documents(e5.repo)
            revisions = {item.id: item for item in result.revisions}
            resolved = {}
            for item in result.decisions:
                Decision.model_validate(item.decision.model_dump())
                corpus = item.decision.corpus_id
                if corpus not in resolved:
                    resolved[corpus] = set(quotes(load_comparison_input(
                        e5.repo, corpus_id=corpus, index_config_key=e5.job.index_config_key)))
                cited = {*item.decision.supporting_ids, *item.decision.conflicting_ids}
                if not cited <= resolved[corpus]:
                    violations.append((e5.scenario, item.gap_id, "unresolved evidence"))
                if not documents(revisions[item.decision.revision_id].corpus_id) <= documents(corpus):
                    violations.append((e5.scenario, item.gap_id, "corpus does not contain the revision's"))
            for revision in result.revisions:
                CandidateRevision.model_validate(revision.model_dump())
            VerificationResult.model_validate(result.model_dump())
        self.assertEqual(violations, [])


class Determinism(TestCase):
    def test_s1_twice_on_fresh_databases(self):  # T10-A3
        results = []
        for _ in range(2):
            directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
            _, result, _, _ = scenario_run(directory, "S1-four-outcomes", fixed_ids=True)
            payload = result.model_dump(mode="json")
            payload.pop("elapsed_seconds")
            for item in payload["rounds"]:
                item.pop("seconds")
            results.append(payload)
        self.assertEqual(results[0], results[1])


def edge_latency_trace(case: TestCase, e5: Engine5Job) -> list:
    """EV-V01 on `edge-latency-v1`: gap-v1 is judged on starting-v1, searched, and rejected on expanded-v2
    through the real validator and reconciler (a separate ledger key space: its own gap)."""
    raw = json.loads((fixtures.DATASET.parent / "edge-latency-v1.json").read_text(encoding="utf-8"))
    revision = CandidateRevision(**raw["revisions"][0])
    directory = Path(case.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
    ledger = Engine5Job(directory).ledger
    reconciler = Reconciler(ledger, [revision])
    idea = "latency of the benchmark on a Raspberry Pi 4"

    def judged(stage, corpus, outcome, side, evidence):
        data = edge_latency_input(corpus)
        brief = build_brief(ComparisonEngine().assemble(data), data, idea)
        alias = next(ref.alias for ref in brief.evidence if evidence in ref.evidence_ids)
        item = CriticItemReply(revision=1, outcome=outcome, supporting=(alias,) if side == "supporting" else (),
                               conflicting=(alias,) if side == "conflicting" else (), reason="Judged.",
                               refined_claim=None, refined_rationale=None, refined_question=None,
                               queries=({"side": "counter", "terms": "Raspberry Pi 4 latency", "facet": "addressed"},)
                               if outcome == "search" else ())
        judgements, _ = validate_items([item], stage=stage, round_number=1, revisions=[revision], brief=brief,
                                       data=data, counter_searched={revision.id})
        return CriticRound(stage, 1, tuple(judgements)), data
    plan, _ = judged("plan", "starting-v1", "search", "supporting", "reported-limitation")
    reconciler.apply_plan(1, plan)
    reconciler.mark_searched(1, [revision.id])
    reassess, data = judged("reassess", "expanded-v2", "reject", "conflicting", "known-counterexample")
    reconciler.apply_reassess(1, reassess)
    final = reconciler.finalize(data, last_round=1, stop_reason="all_resolved")[revision.gap_id]
    passage = next(item["quote"] for item in raw["passages"] if item["id"] == "known-counterexample")
    cited = quotes(data)
    case.assertEqual((final.decision.outcome, final.decision.corpus_id), ("reject", "expanded-v2"))
    case.assertTrue(all(passage in cited[evidence_id] for evidence_id in final.decision.conflicting_ids))
    return [(item.decision.outcome, item.decision.corpus_id, item.reason_codes)
            for item in reconciler.state.history(revision.gap_id)]
