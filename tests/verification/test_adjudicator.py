"""EV-T12: evidence adjudication of reject and retain decisions (rule EV-O)."""

import inspect
import io
import json
from contextlib import contextmanager, redirect_stderr, redirect_stdout
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from types import SimpleNamespace as NS
from unittest import TestCase, mock

from research_gap.contracts import CandidateRevision, Decision
from research_gap.understanding.strategy_contracts import InferenceReply
from research_gap.gaps.contracts import DecisionBrief, EvidenceRef
from research_gap.verification import __main__ as cli
from research_gap.verification.adjudicator import _upheld, adjudicate, verdict
from research_gap.verification.contracts import AdjudicatedQuote, AdjudicationItemReply, CriticDecision
from research_gap.verification.critic import CriticRound, Judgement, run_critic
from research_gap.verification.reconciler import Reconciler, keyword_query, starting
from research_gap.verification.store import DOCUMENT, load_fast_path

from verification import fixtures
from verification.fakes import Crash, CriticModel, RoutedModel, ScriptedAdjudicator, ScriptedCritic, script_stances
from verification.harness import Engine5Job, pool_observations
from verification.test_critic import Case, item, reply
from verification.test_replay import counts
from verification.test_workflow import CHECK_SENTENCES, parts

S1 = "S1-four-outcomes"
PROBE = Path(__file__).resolve().parents[2] / "evaluation" / "datasets" / "engine5-adjudication-v1.json"


def assessment(number=1, quotes=(("Q1", "direct", "same"),), gap_status="contradicted", strength="entails",
               extraction_error=False, note_stance=None, reason="Judged on the quotes."):
    return {"number": number, "quotes": [{"id": q, "relevance": r, "scope": s} for q, r, s in quotes],
            "gap_status": gap_status, "strength": strength, "extraction_error": extraction_error,
            "note_stance": note_stance or gap_status, "reason": reason}


class Synthetic(TestCase):
    """One or two hand-built decisions over a hand-built brief: the verdict rules in isolation. The EV-T12
    tests pin rule set `ev-t12` (adjudicator v2), which recorded runs keep (EV-T13)."""
    rules = "ev-t12"

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.e5 = Engine5Job(self.directory)
        self.settings = self.e5.critic_settings
        self.corpus = self.e5.job.corpus_id
        self.refs, self.studies = [], {}

    def ref(self, study, field, quote, *, tier="abstract", evidence=None):
        evidence = evidence or f"ev-{study}-{len(self.refs) + 1}"
        self.refs.append(EvidenceRef(alias=f"E{len(self.refs) + 1}", study_id=f"study-{study}",
                                     version_id=f"openalex:W-{study}", field=field, tier=tier, value=quote[:80],
                                     evidence_ids=(evidence,), quotes=(quote,), location="abstract"))
        self.studies.setdefault(f"study-{study}", []).append(evidence)
        return evidence

    def brief(self):
        return DecisionBrief(idea="An idea", snapshot_id="snapshot", evidence=tuple(self.refs),
                             titles={study: f"A title about {study[-1]}" for study in self.studies})

    def data(self):
        return NS(studies=[NS(study_id=study, claims=[], observations=[
            NS(span=NS(resolved=True, evidence_id=evidence)) for evidence in ids]) for study, ids in self.studies.items()])

    def revision(self, label="gap-a", source=(), claim="The study does not report energy per round."):
        return CandidateRevision(id=f"rev-{label}", gap_id=label, corpus_id=self.corpus, claim=claim,
                                 rationale="From the source study's limitation.",
                                 question="How much energy does a round use?", evidence_ids=tuple(source))

    def judgement(self, revision, outcome, ids, *, tier="abstract", reason="The evidence settles it.", codes=(),
                  stage="reassess"):
        side = "conflicting_ids" if outcome == "reject" else "supporting_ids"
        decision = CriticDecision(
            decision=Decision(revision_id=revision.id, corpus_id=self.corpus, outcome=outcome, reason=reason,
                              **{side: tuple(ids)}),
            gap_id=revision.gap_id, round_number=1, stage=stage, evidence_tier=tier, reason_codes=tuple(codes),
            stops_search=outcome == "reject" or tier == "verified")
        return Judgement(revision, decision, (), None)

    def adjudicate(self, judgements, replies, *, max_calls=2, stage="reassess", counter_query=None):
        model = CriticModel(self.settings, replies)
        critic = CriticRound(stage, 1, tuple(judgements), brief=self.brief())
        chains = {judgement.revision.id: judgement.revision.evidence_ids for judgement in judgements}
        result = adjudicate(self.e5.repo, model, self.settings, critic, data=self.data(), chains=chains,
                            max_calls=max_calls, counter_query=counter_query, snapshot_id="snapshot",
                            rules=self.rules)
        return result, model

    def outcome(self, result, index=0):
        decision = result.judgements[index].decision
        return decision.decision.outcome, decision.reason_codes


class ProbeRegression(Synthetic):
    def probe(self):
        case = json.loads(PROBE.read_text(encoding="utf-8"))
        source = [self.ref("P", item["field"], item["quote"]) for item in case["conflicting"]]
        revision = CandidateRevision(id="rev-probe", gap_id="gap-probe", corpus_id=self.corpus,
                                     evidence_ids=tuple(source[1:]), **case["revision"])
        return case, revision, self.judgement(revision, "reject", source, reason=case["critic"]["reason"])

    def test_the_ev_t11_probe_reject_does_not_stand(self):  # T12-1
        case, revision, proposed = self.probe()
        # What the live adjudicator said (EV-T12 probe check): the quotes are on topic but do not establish the
        # gap is addressed, and the critic's own note confirms the comparison is not reported.
        found = assessment(quotes=(("Q1", "partial", "same"), ("Q2", "direct", "same"), ("Q3", "partial", "same")),
                           gap_status="not_established", strength="partial", note_stance="confirmed")
        result, model = self.adjudicate([proposed], [{"items": [found]}])
        outcome, codes = self.outcome(result)
        self.assertEqual(outcome, "uncertain")
        for code in ("adjudication_failed", "evidence_does_not_contradict", "exceeds_evidence",
                     "critic_reason_contradicts", "self_source_only"):
            self.assertIn(code, codes)
        self.assertEqual(result.judgements[0].decision.decision.conflicting_ids,
                         proposed.decision.decision.conflicting_ids)               # kept for the audit
        self.assertEqual(result.proposed, (proposed.decision,))
        record = result.adjudications[0]
        self.assertEqual((record.proposed, record.upheld, [quote.source_study for quote in record.quotes]),
                         ("reject", False, [True, True, True]))
        self.assertEqual(case["critic"]["reason"], model.sent()["items"][0]["reviewer_note"])

    def test_the_self_source_rule_holds_even_if_the_adjudicator_is_persuaded(self):  # T12-1, T12-2
        _, _, proposed = self.probe()
        persuaded = assessment(quotes=(("Q1", "direct", "same"), ("Q2", "direct", "same"), ("Q3", "direct", "same")))
        result, _ = self.adjudicate([proposed], [{"items": [persuaded]}])
        self.assertEqual(self.outcome(result), ("uncertain", ("adjudication_failed", "self_source_only")))


class RuleTests(Synthetic):
    def test_self_source_only_reject(self):  # T12-2
        source = self.ref("A", "limitations", "We did not measure energy on the device.")
        revision = self.revision(source=[source])
        result, _ = self.adjudicate([self.judgement(revision, "reject", [source])], [{"items": [assessment()]}])
        self.assertEqual(self.outcome(result), ("uncertain", ("adjudication_failed", "self_source_only")))

    def test_a_source_that_shows_the_gap_was_extracted_wrongly_may_reject(self):  # T12-3
        basis = self.ref("A", "limitations", "Energy was not compared with centralised training.")
        shown = self.ref("A", "findings", "Each training round used 1.8 J on the device.")
        revision = self.revision(source=[basis])
        proposed = self.judgement(revision, "reject", [shown])
        result, _ = self.adjudicate([proposed], [{"items": [assessment(extraction_error=True)]}])
        decision = result.judgements[0].decision
        self.assertEqual((decision.decision.outcome, decision.reason_codes, decision.stops_search),
                         ("reject", ("adjudicated",), True))
        self.assertTrue(result.adjudications[0].upheld)

    def test_irrelevant_external_citations(self):  # T12-4
        other = self.ref("B", "findings", "Keyword spotting accuracy rose with more microphones.")
        revision = self.revision(source=[self.ref("A", "limitations", "Energy was not measured.")])
        proposed = self.judgement(revision, "reject", [other])
        result, _ = self.adjudicate([proposed], [{"items": [assessment(quotes=(("Q1", "unrelated", "unclear"),))]}])
        self.assertEqual(self.outcome(result), ("uncertain", ("adjudication_failed", "irrelevant_evidence")))
        # A different payload (the same one would replay the settled call): direct, but another setting.
        proposed = self.judgement(revision, "reject", [other], reason="Measured with more microphones.")
        result, _ = self.adjudicate([proposed], [{"items": [assessment(quotes=(("Q1", "direct", "different"),))]}])
        self.assertEqual(self.outcome(result), ("uncertain", ("adjudication_failed", "scope_mismatch")))

    def test_contradictory_critic_reasoning(self):  # T12-5
        other = self.ref("B", "findings", "Energy per round was 1.8 J on the microcontroller.")
        revision = self.revision(source=[self.ref("A", "limitations", "Energy was not measured.")])
        proposed = self.judgement(revision, "reject", [other], reason="The gap still stands: nobody measured it.")
        result, _ = self.adjudicate([proposed], [{"items": [assessment(note_stance="confirmed")]}])
        self.assertEqual(self.outcome(result), ("uncertain", ("adjudication_failed", "critic_reason_contradicts")))

    def test_partial_evidence_and_a_truncated_brief(self):  # T12-6
        other = self.ref("B", "findings", "Energy was estimated in simulation only.")
        revision = self.revision(source=[self.ref("A", "limitations", "Energy was not measured.")])
        proposed = self.judgement(revision, "reject", [other], codes=("brief_truncated",))
        result, _ = self.adjudicate([proposed], [{"items": [assessment(strength="partial")]}])
        self.assertEqual(self.outcome(result),
                         ("uncertain", ("brief_truncated", "adjudication_failed", "exceeds_evidence")))
        proposed = self.judgement(revision, "reject", [other], codes=("brief_truncated",), reason="Estimated.")
        result, _ = self.adjudicate([proposed], [{"items": [assessment()]}])
        self.assertEqual(self.outcome(result), ("reject", ("brief_truncated", "adjudicated")))

    def test_retention_is_verified_or_provisional_and_never_proof_of_absence(self):  # T12-9
        source = self.ref("A", "limitations", "We did not measure energy on the device.", tier="verified")
        revision = self.revision(source=[source])
        verified = self.judgement(revision, "retain", [source], tier="verified")
        abstract = self.judgement(self.revision("gap-b", source=[source]), "retain", [source])
        stance = dict(gap_status="confirmed")
        result, _ = self.adjudicate([verified, abstract], [{"items": [assessment(1, **stance),
                                                                      assessment(2, **stance)]}])
        found = [(entry.decision.decision.outcome, entry.decision.retention, entry.decision.reason_codes)
                 for entry in result.judgements]
        self.assertEqual(found, [("retain", "verified", ("adjudicated", "counter_search_bounded")),
                                 ("retain", "provisional", ("adjudicated", "counter_search_bounded"))])

    def test_a_retain_the_evidence_does_not_confirm_is_uncertain_not_reject(self):  # T12-9, R5
        source = self.ref("A", "limitations", "We did not measure energy on the device.")
        proposed = self.judgement(self.revision(source=[source]), "retain", [source])
        result, _ = self.adjudicate([proposed], [{"items": [assessment(gap_status="contradicted")]}])
        self.assertEqual(self.outcome(result)[0], "uncertain")
        self.assertIsNone(result.judgements[0].decision.retention)

    def test_a_missing_item_fails_only_its_decision(self):  # T12-10
        source = self.ref("A", "limitations", "We did not measure energy on the device.")
        other = self.ref("B", "findings", "Energy per round was 1.8 J.")
        first = self.judgement(self.revision("gap-a", source=[source]), "reject", [other])
        second = self.judgement(self.revision("gap-b", source=[source]), "reject", [other])
        result, _ = self.adjudicate([first, second], [{"items": [assessment(1)]}])
        self.assertEqual(self.outcome(result, 0), ("reject", ("adjudicated",)))
        self.assertEqual(self.outcome(result, 1), ("uncertain", ("adjudication_failed", "adjudication_missing_item")))

    def test_the_payload_is_blind_to_the_proposed_outcome(self):  # T12-11
        source = self.ref("A", "limitations", "We did not measure energy on the device.")
        support = self.ref("A", "methods", "We trained on 20 devices.")
        other = self.ref("B", "findings", "Energy per round was 1.8 J.")
        revision = self.revision(source=[source])
        decision = CriticDecision(
            decision=Decision(revision_id=revision.id, corpus_id=self.corpus, outcome="reject",
                              supporting_ids=(support,), conflicting_ids=(other,), reason="Measured elsewhere."),
            gap_id=revision.gap_id, round_number=1, stage="reassess", evidence_tier="verified",
            reason_codes=("brief_truncated",), stops_search=True)
        _, model = self.adjudicate([Judgement(revision, decision, (), None)], [{"items": [assessment()]}])
        sent = model.sent()
        entry = sent["items"][0]
        self.assertEqual(list(sent), ["items"])
        self.assertEqual(list(entry), ["number", "gap", "quotes", "reviewer_note"])     # the note comes last
        self.assertEqual(len(entry["quotes"]), 2)                                       # both sides, merged
        self.assertEqual(set(entry["quotes"][0]), {"id", "study", "title", "source_study", "field",
                                                   "evidence_tier", "location", "quote", "quote_truncated"})
        text = json.dumps(sent)
        for hidden in ("supporting", "conflicting", "outcome", "stops_search", "brief_truncated", "reason_codes",
                       revision.id, revision.gap_id, source, support, other, "study-A", "study-B", self.corpus):
            self.assertNotIn(hidden, text)


class LiveFindingTests(Synthetic):
    """Defects found by the EV-T12 live audit (5b, 4a, 5a, 2b, 4b)."""

    def test_long_quotes_are_sent_whole_or_flagged(self):  # T12-17
        opening = "The experiments were conducted in simulation and the dataset is modest. " * 9   # ~650 chars
        decisive = "Partial participation should be evaluated with more than 50 clients."
        source = self.ref("A", "limitations", opening + decisive, tier="verified")
        proposed = self.judgement(self.revision(source=[source]), "retain", [source], tier="verified")
        _, model = self.adjudicate([proposed], [{"items": [assessment(gap_status="confirmed")]}])
        quote = model.sent()["items"][0]["quotes"][0]
        self.assertIn(decisive, quote["quote"])
        self.assertFalse(quote["quote_truncated"])
        longest = self.ref("B", "findings", "x" * 2000)
        proposed = self.judgement(self.revision("gap-b", source=[source]), "retain", [longest])
        _, model = self.adjudicate([proposed], [{"items": [assessment(gap_status="confirmed")]}])
        quote = model.sent()["items"][0]["quotes"][0]
        self.assertEqual((len(quote["quote"]), quote["quote_truncated"]), (1500, True))
        self.assertIn("what is not shown is unknown, not absent", model.payloads[0]["messages"][0]["content"])

    def test_scope_is_judged_against_the_claim(self):  # T12-18
        from research_gap.verification.adjudicator import INSTRUCTION
        self.assertIn("judge scope against the claim, and use the research question only as context", INSTRUCTION)

    def test_the_note_rule_fails_only_when_the_note_contradicts(self):  # T12-19
        quotes = [AdjudicatedQuote(quote="Q1", study_id="a", evidence_ids=("e",), source_study=False,
                                   side=side) for side in ("supporting", "conflicting")]
        def judged(proposed, stance):
            status = "confirmed" if proposed == "retain" else "contradicted"
            reply = AdjudicationItemReply.model_validate_json(json.dumps(
                assessment(quotes=(("Q1", "direct", "same"),), gap_status=status, note_stance=stance)))
            return verdict(proposed, reply, [quotes[0] if proposed == "retain" else quotes[1]])
        self.assertEqual(judged("retain", "mixed"), (True, ()))
        self.assertEqual(judged("retain", "not_established"), (False, ("critic_reason_contradicts",)))
        self.assertEqual(judged("retain", "contradicted"), (False, ("critic_reason_contradicts",)))
        self.assertEqual(judged("reject", "mixed"), (True, ()))
        self.assertEqual(judged("reject", "confirmed"), (False, ("critic_reason_contradicts",)))

    def test_identical_quotes_are_merged(self):  # T12-20
        sentence = "Experiments on Elliptic show model-dependent gains for graph-based models."
        ids = [self.ref("A", field, sentence) for field in ("findings", "limitations", "methods")]
        proposed = self.judgement(self.revision(source=ids[:1]), "retain", ids)
        result, model = self.adjudicate([proposed], [{"items": [assessment(gap_status="confirmed")]}])
        self.assertEqual(len(model.sent()["items"][0]["quotes"]), 1)
        self.assertEqual(result.adjudications[0].quotes[0].evidence_ids, tuple(ids))


class FailureTests(Synthetic):
    def proposals(self):
        source = self.ref("A", "limitations", "We did not measure energy on the device.")
        other = self.ref("B", "findings", "Energy per round was 1.8 J.")
        return [self.judgement(self.revision("gap-a", source=[source]), "reject", [other]),
                self.judgement(self.revision("gap-b", source=[source]), "retain", [source], tier="verified")]

    def check_closed(self, result, error):
        for entry in result.judgements:
            self.assertEqual(entry.decision.decision.outcome, "uncertain")
            self.assertEqual(entry.decision.reason_codes, ("adjudication_failed", "adjudication_unavailable", error))
            self.assertIsNone(entry.decision.retention)
        self.assertEqual(result.adjudication_error, error)

    def test_invalid_output_until_the_cap(self):  # T12-7
        result, model = self.adjudicate(self.proposals(), ["not json", "still not json", "never sent"], max_calls=2)
        self.assertEqual((len(model.payloads), result.adjudication_calls), (2, 2))
        self.check_closed(result, "invalid_output")

    def test_a_timeout(self):  # T12-7
        # The live adapter turns a gateway timeout (ModelUnavailable) into `inference_unavailable`.
        timeout = InferenceReply(error="inference_unavailable")
        result, model = self.adjudicate(self.proposals(), [timeout, timeout], max_calls=2)
        self.assertEqual(len(model.payloads), 2)                                  # one bounded retry
        self.check_closed(result, "inference_unavailable")

    def test_no_call_left(self):  # T12-7
        result, model = self.adjudicate(self.proposals(), [], max_calls=0)
        self.assertEqual(model.payloads, [])
        self.check_closed(result, "adjudicate_budget_or_retry_limit")

    def test_a_failed_plan_reject_keeps_its_counter_query(self):  # T12-13 (unit)
        source = self.ref("A", "limitations", "We did not measure energy on the device.")
        other = self.ref("B", "findings", "Energy per round was 1.8 J.")
        revision = self.revision(source=[source])
        proposed = self.judgement(revision, "reject", [other], stage="plan")
        result, _ = self.adjudicate([proposed], [{"items": [assessment(gap_status="not_established")]}],
                                    stage="plan", counter_query=keyword_query)
        self.assertEqual(result.judgements[0].queries, (keyword_query(revision),))


class PlanRejectTests(Case):
    def test_a_failed_plan_reject_is_still_searched_this_round(self):  # T12-13
        conflicting = self.alias("D", "limitations", "background noise")
        plan = self.plan_reply()
        plan["items"][0] = item(1, "reject", conflicting=[conflicting]).model_dump(mode="json")
        model = CriticModel(self.e5.critic_settings, [plan, {"items": [assessment(gap_status="not_established")]}])
        critic = self.call(model)
        self.assertEqual(critic.judgements[0].decision.decision.outcome, "reject")
        fast = load_fast_path(self.e5.repo)
        reconciler = Reconciler(self.e5.ledger, starting(fast.gaps))
        chains = {revision.id: revision.evidence_ids for revision in reconciler.state.revisions}
        critic = adjudicate(self.e5.repo, model, self.e5.critic_settings, critic, data=self.job.data, chains=chains,
                            max_calls=2, counter_query=keyword_query, snapshot_id=self.job.snapshot.snapshot_id,
                            rules="ev-t12")
        queries = reconciler.apply_plan(1, critic)
        g1 = self.job.revisions["G1"]
        self.assertIn(keyword_query(g1), queries)
        self.assertIn(g1.gap_id, reconciler.state.active)
        stored = self.e5.ledger.get(DOCUMENT, "round:1:plan")
        self.assertEqual(stored["proposed"][0]["decision"]["outcome"], "reject")            # T12-15
        self.assertEqual(stored["adjudications"][0]["upheld"], False)

    def test_existing_validation_runs_first(self):  # T12-14
        model = CriticModel(self.e5.critic_settings, [reply(item(1, "reject", conflicting=["E999"]))])
        critic = self.call(model, stage="reassess")
        self.assertEqual(critic.rejected[0], (1, "unknown_alias"))
        self.assertNotIn(critic.judgements[0].decision.decision.outcome, {"reject", "retain"})
        adjudicated = adjudicate(self.e5.repo, model, self.e5.critic_settings, critic, data=self.job.data,
                                 chains={}, max_calls=2, snapshot_id=self.job.snapshot.snapshot_id)
        self.assertIs(adjudicated, critic)                                     # nothing to adjudicate, no call
        self.assertEqual(len(model.payloads), 1)


# --- end to end ----------------------------------------------------------------------------------------

def adjudicating(e5, *, overrides=None, skip=(), fail=None, strict=True):
    script = fixtures.script(S1)
    critic = ScriptedCritic(script, strict=strict)
    judge = ScriptedAdjudicator(critic.claims, script_stances(script), overrides=overrides, skip=skip)
    return RoutedModel(e5.critic_settings, critic, pool_observations(), CHECK_SENTENCES, adjudicator=judge,
                       fail=fail), judge


def run_adjudicated(e5, model, rules="ev-t12"):
    from research_gap.verification.workflow import run_verification
    lines = []
    result = run_verification(**parts(e5, model, adjudicate=True), progress=lambda stage, d: lines.append((stage, d)),
                              rules=rules)
    return result, lines


def finals(e5, result):
    names = {revision.id: label for label, revision in e5.job.revisions.items()}
    for revision in result.revisions:
        if revision.id not in names:
            names[revision.id] = names[revision.previous_revision_id] + "'"
    return {names[item.decision.revision_id]: (item.decision.outcome, item.evidence_tier, item.retention)
            for item in result.final.values()}


class EndToEnd(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = Path(cls.enterClassContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        cls.e5 = Engine5Job(cls.directory, fixed_ids=True)
        cls.model, cls.judge = adjudicating(cls.e5)
        cls.result, cls.lines = run_adjudicated(cls.e5, cls.model)

    def test_s1_with_an_upholding_adjudicator_keeps_the_frozen_outcomes(self):  # T12-12
        expected = fixtures.scenario(S1)["expected"]["final"]
        self.assertEqual({gap: value[0] for gap, value in finals(self.e5, self.result).items()},
                         {entry["revision"]: entry["outcome"] for entry in expected})
        self.assertEqual(finals(self.e5, self.result)["G2"], ("retain", "abstract", "provisional"))
        self.assertLessEqual(self.result.model_calls, 16)
        self.assertTrue(all(item.calls <= 8 for item in self.result.rounds))
        adjudication_calls = self.model.kinds().count("adjudicate")
        self.assertEqual(adjudication_calls, 2)                     # one per reassessment with a stop
        self.assertEqual(self.result.model_calls, fixtures.scenario(S1)["expected"]["model_calls"] + 2)
        self.assertEqual(self.result.status, "complete")

    def test_provenance(self):  # T12-15
        records = [record for item in self.result.rounds for record in item.adjudications]
        self.assertEqual(sorted((record.proposed, record.upheld) for record in records),
                         [("reject", True), ("reject", True), ("retain", True), ("retain", True)])
        self.assertTrue(all(record.quotes and record.reason for record in records))
        stored = self.e5.ledger.get(DOCUMENT, "round:1:reassess")
        self.assertEqual([item["decision"]["outcome"] for item in stored["proposed"]], ["reject", "retain", "reject"])
        adjudicate_lines = [detail for stage, detail in self.lines if stage == "adjudicate"]
        self.assertEqual([(detail["of"], detail["upheld"], detail["failed"]) for detail in adjudicate_lines],
                         [("reassess", 3, 0), ("reassess", 1, 0)])

    def test_the_adjudicator_is_blind(self):  # T12-11 (end to end)
        for payload in self.judge.payloads:
            for entry in payload["items"]:
                self.assertEqual(list(entry), ["number", "gap", "quotes", "reviewer_note"])

    def test_carried_forward_decisions_keep_their_adjudication_codes(self):  # T12-24 (D-T12-1)
        names = {revision.id: label for label, revision in self.e5.job.revisions.items()}
        final = {names.get(item.decision.revision_id): item for item in self.result.final.values()}
        for label in ("G1", "G2", "G5"):
            self.assertEqual(final[label].stage, "finalize")
            self.assertEqual(final[label].reason_codes[-1], "carried_forward")
            self.assertIn("adjudicated", final[label].reason_codes)
        self.assertIn("counter_search_bounded", final["G2"].reason_codes)
        self.assertEqual(final["G2"].retention, "provisional")
        self.assertTrue(all(len(item.reason_codes) == len(set(item.reason_codes))
                            for item in self.result.final.values()))

    def test_zero_call_replay(self):  # T12-8
        again = Engine5Job.reopen(self.e5)
        model, _ = adjudicating(again)
        result, _ = run_adjudicated(again, model)
        self.assertEqual(model.log, [])
        self.assertEqual(result.model_dump(mode="json"), self.result.model_dump(mode="json"))


class EndToEndFailures(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.e5 = Engine5Job(self.directory, fixed_ids=True)

    def test_a_reject_not_upheld_stays_open_and_ends_uncertain(self):  # T12-1 (end to end), R5
        model, _ = adjudicating(self.e5, overrides={"G5": {"gap_status": "not_established", "strength": "partial"}},
                                strict=False)
        result, _ = run_adjudicated(self.e5, model)
        g5 = finals(self.e5, result)["G5"]
        self.assertEqual(g5[0], "uncertain")
        history = [item for item in result.decisions if item.gap_id == "gap-G5"]
        failed = [item for item in history if "adjudication_failed" in item.reason_codes]
        self.assertEqual([(item.stage, item.round_number) for item in failed][:1], [("reassess", 1)])
        plans = [sent for kind, sent in model.log if kind == "plan"]
        self.assertIn(self.e5.job.revisions["G5"].claim,                     # the gap stays open: re-judged
                      [revision["claim"] for revision in plans[-1]["revisions"]])
        self.assertNotIn("retain", [item.decision.outcome for item in history])

    def test_an_adjudicator_outage_fails_closed_and_reports_partial(self):  # T12-7 (end to end)
        def down(kind, sent):
            if kind == "adjudicate":
                return InferenceReply(error="inference_unavailable")
        model, _ = adjudicating(self.e5, fail=down, strict=False)
        result, _ = run_adjudicated(self.e5, model)
        self.assertNotIn("reject", {value[0] for value in finals(self.e5, result).values()})
        self.assertNotIn("retain", {value[0] for value in finals(self.e5, result).values()})
        self.assertEqual(result.status, "partial")
        self.assertLessEqual(result.model_calls, 16)

    def test_crash_inside_the_adjudication_resumes_without_duplicates(self):  # T12-8
        baseline_dir = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        baseline_job = Engine5Job(baseline_dir, fixed_ids=True)
        baseline, _ = run_adjudicated(baseline_job, adjudicating(baseline_job)[0])
        seen = []

        def crash(kind, sent):
            if kind == "adjudicate":
                seen.append(kind)
                if len(seen) == 1:
                    raise Crash("inside the first adjudication")
        with self.assertRaises(Crash):
            run_adjudicated(self.e5, adjudicating(self.e5, fail=crash)[0])
        resumed = Engine5Job.reopen(self.e5)
        result, _ = run_adjudicated(resumed, adjudicating(resumed)[0])
        self.assertEqual(finals(resumed, result), finals(baseline_job, baseline))
        self.assertLessEqual(result.model_calls, baseline.model_calls + 1)
        self.assertEqual(counts(resumed)["duplicates"], [])
        again = Engine5Job.reopen(resumed)
        model, _ = adjudicating(again)
        replayed, _ = run_adjudicated(again, model)
        self.assertEqual((model.log, replayed.model_dump(mode="json")), ([], result.model_dump(mode="json")))



class CarryForwardTests(Synthetic):
    """D-T12-1: a decision carried forward at finalize keeps its earlier codes and adds carried_forward once."""

    def setUp(self):
        super().setUp()
        self.a = self.ref("a", "limitations", "Edge direction is ignored.", tier="verified")
        self.b = self.ref("b", "limitations", "Communication cost is high.")
        self.c = self.ref("c", "limitations", "Communication efficiency is an open challenge.")
        self.d = self.ref("d", "findings", "Energy per round was 2 J.", tier="verified")
        self.verified = self.revision("gap-v", (self.a,), claim="The study names edge direction as a limitation.")
        self.provisional = self.revision("gap-p", (self.b,), claim="The studies name communication cost as open.")
        self.rejected = self.revision("gap-r", (self.d,), claim="The study does not report energy per round.")
        self.reconciler = Reconciler(self.e5.ledger, [self.verified, self.provisional, self.rejected])

    def resolve(self, extra_codes=()):
        """Round 1: upheld verified retain, upheld provisional retain (stops: 2 studies), upheld reject."""
        stopping = lambda judgement: replace(judgement, decision=judgement.decision.model_copy(
            update={"stops_search": True}))
        judgements = [
            self.judgement(self.verified, "retain", [self.a], tier="verified", codes=extra_codes),
            stopping(self.judgement(self.provisional, "retain", [self.b, self.c], codes=("brief_truncated",))),
            self.judgement(self.rejected, "reject", [self.d], tier="verified"),
        ]
        upheld = tuple(_upheld(judgement) for judgement in judgements)
        self.reconciler.apply_reassess(1, CriticRound("reassess", 1, upheld, brief=self.brief()))
        return {judgement.revision.gap_id: judgement.decision for judgement in upheld}

    def finalize(self):
        final_data = NS(corpus_id="corpus-final", studies=self.data().studies)
        return self.reconciler.finalize(final_data, last_round=2, stop_reason="max_rounds")

    def test_carried_forward_keeps_codes_retention_and_identity(self):  # T12-21
        earlier = self.resolve()
        final = self.finalize()
        self.assertEqual(final["gap-v"].reason_codes, ("adjudicated", "counter_search_bounded", "carried_forward"))
        self.assertEqual(final["gap-p"].reason_codes,
                         ("brief_truncated", "adjudicated", "counter_search_bounded", "carried_forward"))
        self.assertEqual(final["gap-r"].reason_codes, ("adjudicated", "carried_forward"))
        self.assertEqual((final["gap-v"].retention, final["gap-p"].retention, final["gap-r"].retention),
                         ("verified", "provisional", None))
        for gap, decision in final.items():
            before = earlier[gap]
            self.assertEqual((decision.stage, decision.round_number, decision.decision.corpus_id),
                             ("finalize", 2, "corpus-final"))
            self.assertEqual(
                (decision.decision.revision_id, decision.decision.outcome, decision.decision.supporting_ids,
                 decision.decision.conflicting_ids, decision.decision.reason, decision.evidence_tier,
                 decision.stops_search),
                (before.decision.revision_id, before.decision.outcome, before.decision.supporting_ids,
                 before.decision.conflicting_ids, before.decision.reason, before.evidence_tier, before.stops_search))
            self.assertEqual(before.decision.corpus_id, self.corpus)        # the round-1 record is unchanged
        stored = self.e5.ledger.get(DOCUMENT, "round:1:reassess")
        self.assertEqual([item["reason_codes"] for item in stored["decisions"]],
                         [list(earlier[gap].reason_codes) for gap in ("gap-v", "gap-p", "gap-r")])

    def test_carried_forward_is_never_duplicated(self):  # T12-22
        self.resolve(extra_codes=("carried_forward",))
        codes = self.finalize()["gap-v"].reason_codes
        self.assertEqual(codes.count("carried_forward"), 1)
        self.assertEqual(len(codes), len(set(codes)))

    def test_replay_of_a_finalized_run(self):  # T12-23
        self.resolve()
        first = {gap: item.model_dump(mode="json") for gap, item in self.finalize().items()}
        rows = len(self.e5.ledger.entries(DOCUMENT))
        again = Reconciler(self.e5.ledger, [self.verified, self.provisional, self.rejected])
        self.assertEqual({gap: item.model_dump(mode="json") for gap, item in again.state.final.items()}, first)
        replayed = again.finalize(NS(corpus_id="corpus-final", studies=self.data().studies), last_round=2,
                                  stop_reason="max_rounds")
        self.assertEqual({gap: item.model_dump(mode="json") for gap, item in replayed.items()}, first)
        self.assertEqual(len(self.e5.ledger.entries(DOCUMENT)), rows)
        for item in replayed.values():
            self.assertEqual(len(item.reason_codes), len(set(item.reason_codes)))


class CliTests(TestCase):
    def test_the_cli_always_adjudicates(self):  # T12-16
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        e5 = Engine5Job(directory)
        model, _ = adjudicating(e5)

        @contextmanager
        def build(args, settings):
            yield {key: value for key, value in parts(e5, model).items() if key != "adjudicate"}
        argv = ["--database", str(e5.job.database), "--session-id", e5.repo.scope[0], "--job-id", e5.repo.scope[1],
                "--storage", str(directory / "sources"), "--vector-path", str(directory / "vectors")]
        with (mock.patch.object(cli, "build", build),
              mock.patch.object(cli, "settings_from_environment", return_value=e5.critic_settings),
              redirect_stdout(io.StringIO()), redirect_stderr(io.StringIO())):
            self.assertEqual(cli.main(argv), 0)
        self.assertIn("adjudicate", model.kinds())
        self.assertNotIn("adjudicate", inspect.getsource(cli))              # no option to turn it off


class VerdictTests(TestCase):
    def test_verdict_rules_are_deterministic(self):  # EV-O table
        quotes = [AdjudicatedQuote(quote="Q1", study_id="b", evidence_ids=("e",), source_study=False,
                                   side="conflicting")]
        reply = AdjudicationItemReply.model_validate_json(json.dumps(assessment()))
        self.assertEqual(verdict("reject", reply, quotes), (True, ()))
        self.assertEqual(verdict("retain", reply, quotes)[0], False)       # a reject's evidence never retains
