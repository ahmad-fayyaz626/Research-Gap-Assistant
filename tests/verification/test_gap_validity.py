"""EV-T13: gap validity, adjudication consistency, versioned rules with historical replay, study labels."""

import hashlib
import itertools
import json
from dataclasses import replace
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase, mock

from research_gap.contracts import Decision
from research_gap.gaps.contracts import DecisionBrief, EvidenceRef, GapSignal
from research_gap.verification import adjudicator as adj
from research_gap.verification.adjudicator import RULE_SETS, RuleSet, evidence_key, verdict
from research_gap.verification.audit import refinalize, replay_check, without_new_fields
from research_gap.verification.contracts import (AdjudicatedQuote, Adjudication, AdjudicationItemReply,
                                                 AdjudicationItemReplyV3, CriticDecision, VerificationLimits,
                                                 VerificationResult)
from research_gap.verification.critic import CriticRound, Judgement, validate_items
from research_gap.verification.labels import (call_map, resolve_adjudication, resolve_critic, resolve_engine4,
                                              revision_source)
from research_gap.verification.reconciler import Reconciler
from research_gap.verification.store import DOCUMENT
from research_gap.verification.workflow import pin_rules

from verification import fixtures
from verification.fakes import Crash, CriticModel, ScriptedAdjudicator, ScriptedCritic, RoutedModel, script_stances
from verification.harness import Engine5Job, pool_observations
from verification.test_adjudicator import S1, Synthetic, adjudicating, assessment, finals, run_adjudicated
from verification.test_critic import Case, item
from verification.test_replay import counts, summary
from verification.test_workflow import CHECK_SENTENCES

DATASET = Path(__file__).resolve().parents[2] / "evaluation" / "datasets" / "engine5-adjudication-v2.json"
DATASET_SHA256 = "5f2fe1d6ecda5858bf1d9f007d6742877a7f614fb8d6ab0727211d4ad5288d6b"
PASSING = dict(gap_status="confirmed", strength="entails", extraction_error=False, note_stance="confirmed")


def v3(number=1, quotes=(("Q1", "direct", "same"),), gap_form="stated_limitation", stated_absence=False,
       gap_status="confirmed", strength="entails", extraction_error=False, note_stance=None,
       reason="Judged on the quotes."):
    """A v3 item reply, in schema order."""
    return {"number": number, "quotes": [{"id": q, "relevance": r, "scope": s} for q, r, s in quotes],
            "gap_form": gap_form, "stated_absence": stated_absence, "gap_status": gap_status, "strength": strength,
            "extraction_error": extraction_error, "note_stance": note_stance or gap_status, "reason": reason}


def dataset() -> dict:
    return json.loads(DATASET.read_text(encoding="utf-8"))


class V3(Synthetic):
    """Hand-built decisions under rule set `ev-t13`."""
    rules = "ev-t13"

    def vref(self, study, version, field, quote, *, tier="abstract"):
        evidence = f"ev-{study}-{len(self.refs) + 1}"
        self.refs.append(EvidenceRef(alias=f"E{len(self.refs) + 1}", study_id=f"study-{study}", version_id=version,
                                     field=field, tier=tier, value=quote[:80], evidence_ids=(evidence,),
                                     quotes=(quote,), location="abstract"))
        self.studies.setdefault(f"study-{study}", []).append(evidence)
        return evidence

    def decide(self, judgements, replies, *, brief=None, history=(), round_number=1, rules=None, stage="reassess",
               max_calls=2):
        """One adjudication in a fresh job: a document allows `1 + retries` attempts, and an identical payload
        would replay the earlier answer, so each case gets its own ledger."""
        job = Engine5Job(Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True))))
        model = CriticModel(self.settings, replies)
        critic = CriticRound(stage, round_number, tuple(judgements), brief=brief or self.brief())
        chains = {judgement.revision.id: judgement.revision.evidence_ids for judgement in judgements}
        result = adj.adjudicate(job.repo, model, self.settings, critic, data=self.data(), chains=chains,
                                max_calls=max_calls, snapshot_id="snapshot", rules=rules or self.rules,
                                history=history)
        return result, model

    def retain(self, ids, *, tier="abstract", revision=None, round_number=1, reason="The evidence settles it.",
               **revision_options):
        revision = revision or self.revision(**revision_options)
        judgement = self.judgement(revision, "retain", ids, tier=tier, reason=reason)
        if round_number != 1:
            judgement = replace(judgement, decision=judgement.decision.model_copy(update={"round_number": round_number}))
        return judgement


class SchemaTests(V3):
    def test_v2_reply_is_invalid_under_ev_t13_and_v3_under_ev_t12(self):  # T13-1
        source = self.ref("A", "limitations", "We did not measure energy on the device.")
        proposed = self.retain([source], source=[source])
        result, model = self.decide([proposed], [{"items": [assessment(gap_status="confirmed")]}] * 2)
        self.assertEqual(self.outcome(result)[0], "uncertain")
        self.assertIn("invalid_output", self.outcome(result)[1])
        self.assertEqual(len(model.payloads), 2)                                    # bounded retries, then closed
        result, _ = self.decide([proposed], [{"items": [v3()]}] * 2, rules="ev-t12")
        self.assertIn("invalid_output", self.outcome(result)[1])
        other = self.retain([source], label="gap-c", source=[source])          # a new call, not the spent one
        result, _ = self.decide([other], [{"items": [v3(gap_form="new_kind")]}] * 2)
        self.assertIn("invalid_output", self.outcome(result)[1])
        self.assertNotIn("retain", {item.decision.decision.outcome for item in result.judgements})


class GapFormTests(V3):
    FINDING = "The classifier performance dropped compared to binary classification; however, the prediction " \
              "can be improved with simple ensemble techniques for some services."

    def test_a_reported_finding_is_uncertain_never_reject(self):  # T13-2
        source = self.ref("A", "limitations", self.FINDING)
        for question in ("How large was the improvement?", "Future work: how far do ensembles improve each service?"):
            proposed = self.retain([source], source=[source], claim="Ensembles improved prediction for some services.")
            proposed = replace(proposed, revision=proposed.revision.model_copy(update={"question": question}))
            result, _ = self.decide([proposed], [{"items": [v3(gap_form="reported_finding")]}])
            decision = result.judgements[0].decision
            self.assertEqual((decision.decision.outcome, decision.reason_codes),
                             ("uncertain", ("adjudication_failed", "not_a_gap_statement")))
            self.assertEqual(decision.decision.supporting_ids, (source,))
            self.assertEqual(result.adjudications[0].gap_form, "reported_finding")

    def test_a_stated_limitation_keeps_its_tier(self):  # T13-3
        abstract = self.ref("A", "limitations", "Partial participation was not evaluated.")
        verified = self.ref("B", "limitations", "Asynchronous updates were not evaluated.", tier="verified")
        first = self.retain([abstract], source=[abstract])
        second = self.retain([verified], tier="verified", label="gap-b", source=[verified])
        result, _ = self.decide([first, second], [{"items": [v3(1), v3(2)]}])
        self.assertEqual([(item.decision.decision.outcome, item.decision.retention, item.decision.reason_codes)
                          for item in result.judgements],
                         [("retain", "provisional", ("adjudicated", "counter_search_bounded")),
                          ("retain", "verified", ("adjudicated", "counter_search_bounded"))])

    def test_unclear_form(self):  # T13-4
        source = self.ref("A", "limitations", "Partial participation was not evaluated.")
        result, _ = self.decide([self.retain([source], source=[source])], [{"items": [v3(gap_form="unclear")]}])
        self.assertEqual(self.outcome(result), ("uncertain", ("adjudication_failed", "gap_form_unclear")))

    def test_missing_evaluation_needs_a_stated_absence(self):  # T13-5
        silent = self.ref("A", "methods", "We trained the model on 20 devices.")
        proposed = self.retain([silent], source=[silent], claim="The study does not report energy per round.")
        result, _ = self.decide([proposed], [{"items": [v3(gap_form="missing_evaluation")]}])
        self.assertEqual(self.outcome(result), ("uncertain", ("adjudication_failed", "absence_not_stated")))
        result, model = self.decide([proposed], [{"items": [v3(gap_form="missing_evaluation", stated_absence=True,
                                                            quotes=(("Q1", "unrelated", "same"),))]}])
        self.assertEqual(self.outcome(result), ("uncertain", ("adjudication_failed", "irrelevant_evidence")))
        self.assertNotIn("unknown_fields", json.dumps(model.sent()))
        self.assertIn("silence, an unknown field or a missing quote is never absence", adj.INSTRUCTION_V3)
        stated = self.ref("B", "limitations", "We did not measure energy per round.")
        proposed = self.retain([stated], label="gap-b", source=[stated])
        result, _ = self.decide([proposed], [{"items": [v3(gap_form="missing_evaluation", stated_absence=True)]}])
        self.assertEqual(self.outcome(result), ("retain", ("adjudicated", "counter_search_bounded")))


class ConstructedVerdicts(V3):
    """The constructed verdict fixtures of `engine5-adjudication-v2` (conflict, finding, absence)."""

    def test_constructed_verdicts(self):  # T13-2, T13-5, T13-6
        cases = [entry for entry in dataset()["constructed"] if entry["kind"] == "verdict"]
        self.assertGreaterEqual(len(cases), 6)
        for case in cases:
            with self.subTest(case["id"]):
                self.refs, self.studies = [], {}
                ids = [self.vref(quote["study"], quote["version"], quote["field"], quote["text"], tier=quote["tier"])
                       for quote in case["quotes"]]
                revision = self.revision(label=case["id"].split(":")[1], source=ids[:1], claim=case["claim"])
                if case.get("question"):
                    revision = revision.model_copy(update={"question": case["question"]})
                proposed = self.retain(ids, tier=case["tier"], revision=revision)
                quotes = [(f"Q{number}", quote["relevance"], quote["scope"]) for number, quote in
                          enumerate(case["quotes"], 1)]
                result, _ = self.decide([proposed], [{"items": [v3(quotes=quotes, **case["reply"])]}])
                decision = result.judgements[0].decision
                self.assertEqual(result.adjudications[0].upheld, case["expected"]["upheld"])
                self.assertEqual(list(decision.reason_codes), case["expected"]["codes"])
                self.assertEqual(decision.retention, case["expected"]["retention"])
                self.assertNotEqual(decision.decision.outcome, "reject")


class RejectRulesUnchanged(TestCase):
    def test_reject_verdicts_are_identical_under_both_rule_sets(self):  # T13-7
        grid = itertools.product(("contradicted", "confirmed", "not_established"), ("entails", "partial"),
                                 (True, False), ("contradicted", "confirmed", "not_established", "mixed"),
                                 ("direct", "partial", "unrelated"), ("same", "different"), (True, False),
                                 ("stated_limitation", "missing_evaluation", "conflict", "reported_finding", "unclear"))
        checked = 0
        for status, strength, extraction, note, relevance, scope, source, form in grid:
            quotes = [AdjudicatedQuote(quote="Q1", study_id="s", evidence_ids=("e",), source_study=source,
                                       side="conflicting", relevance=relevance, scope=scope)]
            common = dict(number=1, quotes=[{"id": "Q1", "relevance": relevance, "scope": scope}], gap_status=status,
                          strength=strength, extraction_error=extraction, note_stance=note, reason="r")
            old_reply = AdjudicationItemReply.model_validate_json(json.dumps(common))
            new_reply = AdjudicationItemReplyV3.model_validate_json(json.dumps(
                {**common, "gap_form": form, "stated_absence": False}))
            old = verdict("reject", old_reply, quotes)
            new = verdict("reject", new_reply, quotes)
            self.assertEqual(old, new)
            retain_quotes = [quote.model_copy(update={"side": "supporting"}) for quote in quotes]
            old_retain = verdict("retain", old_reply, retain_quotes)
            new_retain = verdict("retain", new_reply, retain_quotes)
            self.assertEqual(new_retain[1][:len(old_retain[1])], old_retain[1])   # v3 only adds codes to a retain
            self.assertLessEqual(new_retain[0], old_retain[0])                      # and never upholds more
            checked += 1
        self.assertEqual(checked, 3 * 2 * 2 * 4 * 3 * 2 * 2 * 5)


class PayloadTests(V3):
    def test_the_payload_is_unchanged_and_the_form_comes_before_the_note(self):  # T13-8
        source = self.ref("A", "limitations", "We did not measure energy on the device.")
        proposed = self.retain([source], source=[source])
        _, new = self.decide([proposed], [{"items": [v3()]}])
        _, old = self.decide([proposed], [{"items": [assessment(gap_status="confirmed")]}], rules="ev-t12")
        self.assertEqual(new.sent(), old.sent())                                    # blind, as in EV-T12
        self.assertIn(adj.INSTRUCTION_V3, new.payloads[0]["messages"][0]["content"])
        fields = list(AdjudicationItemReplyV3.model_fields)
        self.assertLess(fields.index("gap_form"), fields.index("note_stance"))
        self.assertLess(fields.index("stated_absence"), fields.index("note_stance"))
        for phrase in ("stated_limitation", "missing_evaluation", "conflict", "reported_finding", "unclear",
                       "a research question asking for more work does not change this",
                       "Then, still before the note, classify gap_form, the form of the claim"):
            self.assertIn(phrase, adj.INSTRUCTION_V3)
        self.assertEqual(adj.INSTRUCTION, adj.INSTRUCTION_V3)
        self.assertEqual(RULE_SETS["ev-t12"].instruction, adj.INSTRUCTION_V2)


class ConsistencyTests(V3):
    def setUp(self):
        super().setUp()
        case = next(entry for entry in dataset()["constructed"] if entry["id"] == "constructed:consistency")
        self.case = case
        self.ids = [self.vref(quote["study"], quote["version"], quote["field"], quote["text"])
                    for quote in case["quotes"]]
        self.base = self.revision(source=self.ids[:1])

    def reply_of(self, name):
        return v3(quotes=(("Q1", "direct", "same"), ("Q2", "partial", "same")), **self.case[name])

    def key(self, judgement, brief=None, replies=None):
        result, _ = self.decide([judgement], replies or [{"items": [self.reply_of("first")]}], brief=brief)
        return result.adjudications[0].evidence_key

    def test_evidence_identity(self):  # T13-9
        base = self.key(self.retain(self.ids, revision=self.base))
        reordered = self.brief().model_copy(update={"evidence": tuple(reversed(self.brief().evidence))})
        self.assertEqual(self.key(self.retain(self.ids, revision=self.base), brief=reordered), base)
        duplicate = self.refs[0].model_copy(update={"alias": "E9", "evidence_ids": ("ev-A-dup",)})
        doubled = self.brief().model_copy(update={"evidence": (*self.brief().evidence, duplicate)})
        self.studies["study-A"].append("ev-A-dup")
        self.assertEqual(self.key(self.retain([*self.ids, "ev-A-dup"], revision=self.base), brief=doubled), base)
        moved = self.judgement(self.base, "reject", [self.ids[1]])
        moved = replace(moved, decision=moved.decision.model_copy(update={"decision": moved.decision.decision.model_copy(
            update={"supporting_ids": (self.ids[0],)})}))
        self.assertEqual(self.key(moved), base)                                          # the side is not shown
        extra = self.vref("C", "openalex:W-C", "findings", "Energy per round was 1.8 J.")
        self.assertNotEqual(self.key(self.retain([*self.ids, extra], revision=self.base)), base)
        changed = self.base.model_copy(update={"id": "rev-changed", "claim": "A narrower claim."})
        self.assertNotEqual(self.key(self.retain(self.ids, revision=changed)), base)
        retiered = self.brief().model_copy(update={"evidence": tuple(
            ref.model_copy(update={"tier": "verified"}) if index == 0 else ref
            for index, ref in enumerate(self.brief().evidence))})
        self.assertNotEqual(self.key(self.retain(self.ids, revision=self.base), brief=retiered), base)
        recut = self.brief().model_copy(update={"evidence": tuple(
            ref.model_copy(update={"quotes": (ref.quotes[0] + " More text.",)}) if index == 0 else ref
            for index, ref in enumerate(self.brief().evidence))})
        self.assertNotEqual(self.key(self.retain(self.ids, revision=self.base), brief=recut), base)

    def test_an_incompatible_verdict_on_identical_evidence_fails_closed(self):  # T13-10
        first, _ = self.decide([self.retain(self.ids, revision=self.base)], [{"items": [self.reply_of("first")]}])
        before = first.adjudications[0].model_copy(deep=True)
        self.assertTrue(first.adjudications[0].upheld)
        for name, flagged in (("same", False), ("incompatible", True), ("form_flip", True)):
            with self.subTest(name):
                # A distinct note per case, so that each is a new call rather than a replay of the last.
                second, _ = self.decide([self.retain(self.ids, revision=self.base, round_number=2, reason=f"Note {name}.")],
                                     [{"items": [self.reply_of(name)]}], history=first.adjudications, round_number=2)
                record = second.adjudications[0]
                self.assertEqual("adjudication_inconsistent" in record.reason_codes, flagged)
                self.assertEqual(record.inconsistent_with, "r1:reassess" if flagged else None)
                if flagged:
                    self.assertEqual(second.judgements[0].decision.decision.outcome, "uncertain")
                    self.assertTrue(record.reason)
                self.assertEqual(first.adjudications[0], before)                   # history is never rewritten
        extra = self.vref("C", "openalex:W-C", "findings", "Energy per round was 1.8 J.")
        new_evidence, _ = self.decide([self.retain([*self.ids, extra], revision=self.base, round_number=2)],
                                   [{"items": [self.reply_of("incompatible")]}], history=first.adjudications,
                                   round_number=2)
        self.assertNotIn("adjudication_inconsistent", new_evidence.adjudications[0].reason_codes)
        changed = self.base.model_copy(update={"id": "rev-changed", "claim": "A narrower claim."})
        new_revision, _ = self.decide([self.retain(self.ids, revision=changed, round_number=2)],
                                   [{"items": [self.reply_of("incompatible")]}], history=first.adjudications,
                                   round_number=2)
        self.assertNotIn("adjudication_inconsistent", new_revision.adjudications[0].reason_codes)

    def test_no_consistency_rule_under_ev_t12(self):  # T13-10
        first, _ = self.decide([self.retain(self.ids, revision=self.base)],
                            [{"items": [assessment(gap_status="confirmed")]}], rules="ev-t12")
        self.assertIsNone(first.adjudications[0].evidence_key)
        second, _ = self.decide([self.retain(self.ids, revision=self.base, round_number=2)],
                             [{"items": [assessment(gap_status="not_established")]}], rules="ev-t12",
                             history=first.adjudications, round_number=2)
        self.assertNotIn("adjudication_inconsistent", second.adjudications[0].reason_codes)
        self.assertEqual({record.rules for record in (*first.adjudications, *second.adjudications)}, {None})


class LabelRuleTests(Case):
    def refine(self, field, text, *, check_labels=True, literature=None):
        support = self.alias("A", "limitations", "")
        refined = {"claim": "A narrower scoped claim about partial participation.",
                   "rationale": "The source names partial participation.",
                   "question": "How does partial participation change accuracy?"}
        refined[field] = text
        brief = self.brief
        if literature:
            brief = brief.model_copy(update={"idea": brief.idea + " " + literature})
        judgements, _ = validate_items([item(1, "refine", [support], refined=refined)], stage="reassess",
                                       round_number=1, revisions=self.revisions, brief=brief, data=self.job.data,
                                       counter_searched={revision.id for revision in self.revisions},
                                       check_labels=check_labels)
        return judgements[0].decision

    def test_constructed_label_fixtures(self):  # T13-16
        self.assertLess(len(self.brief.titles), 9)                           # so "S9" is not a label of the call
        for case in (entry for entry in dataset()["constructed"] if entry["kind"] == "label"):
            with self.subTest(case["id"]):
                decision = self.refine(case["field"], case["text"], literature=case.get("literature"))
                if case["expected"] is None:
                    self.assertEqual(decision.decision.outcome, "refine")
                else:
                    self.assertEqual((decision.decision.outcome, list(decision.reason_codes)),
                                     ("uncertain", case["expected"]))
                    self.assertEqual(decision.decision.supporting_ids, ())             # nothing is rewritten

    def test_no_label_rule_under_ev_t12(self):  # T13-16
        decision = self.refine("claim", "For S2, partial participation is not evaluated.", check_labels=False)
        self.assertEqual(decision.decision.outcome, "refine")

    def test_a_label_rewrite_cannot_become_a_final_retain(self):  # T13-16 (end to end)
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        e5 = Engine5Job(directory, fixed_ids=True)
        script = fixtures.script(S1)
        for round_entry in script["rounds"]:
            for stage in ("plan", "reassess"):
                for entry in round_entry[stage]:
                    if entry["outcome"] == "refine":
                        entry["refined"]["claim"] = entry["refined"]["claim"].rstrip(".") + " for S2."
        critic = ScriptedCritic(script, strict=False)
        judge = ScriptedAdjudicator(critic.claims, script_stances(script))
        model = RoutedModel(e5.critic_settings, critic, pool_observations(), CHECK_SENTENCES, adjudicator=judge)
        result, _ = run_adjudicated(e5, model, rules="ev-t13")
        refined = [revision for revision in result.revisions if revision.previous_revision_id is not None]
        self.assertEqual(refined, [])
        labelled = [item for item in result.decisions if "internal_label" in item.reason_codes]
        self.assertTrue(labelled)
        self.assertTrue(all(item.decision.outcome == "uncertain" for item in labelled))
        for decision in result.final.values():
            revision = next(item for item in result.revisions if item.id == decision.decision.revision_id)
            self.assertNotRegex(revision.claim, r"\bS2\b")


# --- end to end under ev-t13 ----------------------------------------------------------------------------

class EndToEndV3(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = Path(cls.enterClassContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        cls.e5 = Engine5Job(cls.directory, fixed_ids=True)
        cls.model, cls.judge = adjudicating(cls.e5)
        cls.result, cls.lines = run_adjudicated(cls.e5, cls.model, rules=None)
        legacy_directory = Path(cls.enterClassContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        cls.legacy_e5 = Engine5Job(legacy_directory, fixed_ids=True)
        cls.legacy, _ = run_adjudicated(cls.legacy_e5, adjudicating(cls.legacy_e5)[0], rules="ev-t12")

    def test_a_fresh_run_is_pinned_to_ev_t13(self):  # T13-11
        self.assertEqual(self.e5.ledger.get(DOCUMENT, "rules"), {"version": "ev-t13"})
        self.assertEqual(self.result.rules, "ev-t13")
        records = [record for item in self.result.rounds for record in item.adjudications]
        self.assertTrue(records)
        self.assertTrue(all(record.rules == "ev-t13" and record.gap_form == "stated_limitation"
                            and record.evidence_key for record in records))
        self.assertTrue(all("stated_absence" in system for system in self.judge.systems))
        with self.assertRaises(ValueError):
            pin_rules(self.e5.ledger, "ev-t12")
        self.assertEqual(pin_rules(self.e5.ledger), "ev-t13")

    def test_budgets_and_outcomes_are_unchanged(self):  # T13-20, T13-21
        self.assertEqual(VerificationLimits().model_dump(), {
            "max_rounds": 2, "max_new_studies_per_round": 10, "max_total_studies": 45, "max_luna_calls": 16,
            "max_calls_per_round": 8, "max_screen_calls": 2, "max_checks_per_round": 2, "max_full_text_per_round": 2,
            "max_full_text_tries_per_round": 4, "max_queries_per_round": 6, "max_provider_calls_per_round": 18,
            "max_seconds": 600.0})
        self.assertEqual(self.result.model_calls, self.legacy.model_calls)
        self.assertEqual(self.result.model_calls, fixtures.scenario(S1)["expected"]["model_calls"] + 2)
        self.assertTrue(all(item.calls <= 8 for item in self.result.rounds))
        self.assertEqual(finals(self.e5, self.result), finals(self.legacy_e5, self.legacy))
        names = {revision.id: label for label, revision in self.e5.job.revisions.items()}
        final = {names.get(item.decision.revision_id): item for item in self.result.final.values()}
        for label in ("G1", "G2", "G5"):
            self.assertEqual(final[label].reason_codes[-1], "carried_forward")
            self.assertIn("adjudicated", final[label].reason_codes)
        self.assertIn("counter_search_bounded", final["G2"].reason_codes)
        self.assertTrue(all(len(item.reason_codes) == len(set(item.reason_codes))
                            for item in self.result.final.values()))

    def test_legacy_runs_have_no_v3_fields(self):  # T13-12
        self.assertEqual(self.legacy.rules, "ev-t12")
        for outcome in self.legacy.rounds:
            self.assertEqual(outcome.labels, ())
            for record in outcome.adjudications:
                self.assertEqual((record.rules, record.gap_form, record.evidence_key), (None, None, None))

    def test_label_maps(self):  # T13-17
        with self.e5.job.jobs.connect() as db:
            calls = {(row[0], row[1]) for row in db.execute(
                "SELECT document_id, operation_id FROM engine2_strategy_calls WHERE strategy='verification'")}
        maps = [entry for outcome in self.result.rounds for entry in outcome.labels]
        self.assertEqual({(entry.call, entry.round_number, entry.stage) for entry in maps},
                         {("critic", 1, "plan"), ("critic", 1, "reassess"), ("adjudicator", 1, "reassess"),
                          ("critic", 2, "plan"), ("critic", 2, "reassess"), ("adjudicator", 2, "reassess")})
        studies = {study.study_id for study in self.e5.job.data.studies}
        for entry in maps:
            self.assertIn((entry.document, entry.operation), calls)                      # names its call record
            self.assertTrue(entry.revisions)
            for study in entry.studies.values():
                self.assertTrue(study.version_ids)
            for item in entry.items.values():
                self.assertTrue(set(item.quotes))
        stored = self.e5.ledger.get(DOCUMENT, "round:1:reassess")["labels"]
        self.assertEqual([entry["call"] for entry in stored], ["critic", "adjudicator"])
        critic = call_map(self.result, 1, "reassess", "critic")
        self.assertEqual(critic.model_dump(mode="json"), stored[0])
        self.assertEqual(list(critic.studies), [f"S{number}" for number in range(1, len(critic.studies) + 1)])
        self.assertTrue(studies <= {study.study_id for study in critic.studies.values()})
        shown = {entry.study_id for entry in critic.studies.values()}
        self.assertTrue(all(evidence.study_id in shown for evidence in critic.evidence.values()))
        every = " ".join([*critic.studies, *critic.evidence])
        self.assertEqual({reference.status for reference in resolve_critic(every, critic)}, {"resolved"})
        judge = call_map(self.result, 1, "reassess", "adjudicator")
        for number, entry in judge.items.items():
            text = " ".join([*entry.studies, *entry.quotes])
            self.assertEqual({reference.status for reference in resolve_adjudication(text, judge, int(number))},
                             {"resolved"})
        for revision in self.result.revisions:
            source = revision_source(self.result, revision.id)
            self.assertEqual(source[0], "engine4" if revision.previous_revision_id is None else "critic")
            if source[0] == "critic":
                self.assertIsNotNone(call_map(self.result, source[1], source[2], "critic"))

    def test_zero_call_replay_with_labels(self):  # T13-14, T13-17
        again = Engine5Job.reopen(self.e5)
        model, _ = adjudicating(again)
        result, _ = run_adjudicated(again, model, rules=None)
        self.assertEqual(model.log, [])
        self.assertEqual(result.model_dump(mode="json"), self.result.model_dump(mode="json"))


class Resolver(TestCase):
    def test_namespaces(self):  # T13-18
        signal = GapSignal(signal_id="S2", kind="author_reported_limitation",
                           attribution="author_reported", summary="s", field="limitations",
                           basis_study_ids=("study-A",), evidence_ids=("ev-1",), quotes=("q",), tier="abstract",
                           key="k")
        engine4 = resolve_engine4("As S2 shows, and S7.", [signal])
        self.assertEqual([(ref.label, ref.namespace, ref.status, ref.study_ids) for ref in engine4],
                         [("S2", "engine4_signal", "resolved", ("study-A",)),
                          ("S7", "engine4_signal", "unresolved", ())])
        self.assertEqual([(ref.status, ref.reason) for ref in resolve_critic("S2 and E4 say so.", None)],
                         [("unresolved", "no_label_map"), ("unresolved", "no_label_map")])
        self.assertEqual(resolve_adjudication("Q1 of S1.", None, 1)[0].reason, "no_label_map")


class ResumeTests(TestCase):
    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))

    def job(self, name):
        path = self.directory / name
        path.mkdir()
        return Engine5Job(path, fixed_ids=True)

    def test_legacy_resume_after_the_adjudication_settled(self):  # T13-12
        baseline_job = self.job("baseline")
        baseline, _ = run_adjudicated(baseline_job, adjudicating(baseline_job)[0], rules="ev-t12")
        e5 = self.job("crashed")
        original = Reconciler.apply_reassess

        def crash(self, round_number, critic):
            raise Crash("after the adjudication settled, before the round entry")
        with mock.patch.object(Reconciler, "apply_reassess", crash), self.assertRaises(Crash):
            run_adjudicated(e5, adjudicating(e5)[0], rules="ev-t12")
        self.assertIsNone(e5.ledger.get(DOCUMENT, "round:1:reassess"))
        with e5.job.jobs.write() as db:                          # a run recorded before EV-T13 has no rules entry
            db.execute("DELETE FROM engine2_strategy_plans WHERE strategy='verification' AND operation='rules'")
        resumed = Engine5Job.reopen(e5)
        model, judge = adjudicating(resumed)
        result, _ = run_adjudicated(resumed, model, rules=None)
        self.assertIs(Reconciler.apply_reassess, original)
        self.assertEqual(resumed.ledger.get(DOCUMENT, "rules"), {"version": "ev-t12"})
        self.assertEqual(result.rules, "ev-t12")
        # Round 1's settled adjudication replayed under its own (v2) key; only round 2's was dispatched.
        self.assertEqual(model.kinds().count("adjudicate"), 1)
        self.assertTrue(all("stated_absence" not in system for system in judge.systems))
        self.assertEqual(summary(result), summary(baseline))
        self.assertEqual(result.model_calls, baseline.model_calls)
        self.assertEqual([record.model_dump() for item in result.rounds for record in item.adjudications],
                         [record.model_dump() for item in baseline.rounds for record in item.adjudications])
        self.assertEqual(counts(resumed)["duplicates"], [])
        self.assertTrue(all(outcome.labels == () for outcome in result.rounds))

    def test_stored_rounds_are_not_adjudicated_again(self):  # T13-13
        e5 = self.job("stored")

        def stop_after_round_one(stage, detail):
            if stage == "reassess" and detail.get("round") == 1:
                raise Crash("after round 1's entries, before its outcome")
        from research_gap.verification.workflow import run_verification
        from verification.test_workflow import parts
        with self.assertRaises(Crash):
            run_verification(**parts(e5, adjudicating(e5)[0], adjudicate=True), progress=stop_after_round_one)
        self.assertIsNotNone(e5.ledger.get(DOCUMENT, "round:1:reassess"))
        self.assertIsNone(e5.ledger.get(DOCUMENT, "round:1:outcome"))
        changed = RuleSet("ev-t13", adj.INSTRUCTION_V3 + " (changed after round 1 was stored)",
                          RULE_SETS["ev-t13"].schema, gap_form=True, consistency=True, labels=True)
        resumed = Engine5Job.reopen(e5)
        model, judge = adjudicating(resumed)
        with mock.patch.dict(adj.RULE_SETS, {"ev-t13": changed}):
            result, _ = run_adjudicated(resumed, model, rules=None)
        self.assertEqual(model.kinds().count("adjudicate"), 1)          # round 2 only; round 1 is stored
        # D-T13-1: round 1's plan and reassessment are rebuilt with the revisions they judged, so they replay.
        self.assertEqual((model.kinds().count("plan"), model.kinds().count("reassess")), (1, 1))
        self.assertEqual(counts(resumed)["duplicates"], [])
        self.assertEqual(len(judge.payloads[0]["items"]), 1)            # round 1 had 3 items
        self.assertEqual(result.rounds[0].adjudications,
                         tuple(Adjudication.model_validate(raw) for raw in
                               e5.ledger.get(DOCUMENT, "round:1:reassess")["adjudications"]))

    def test_interrupted_ev_t13_runs_resume_without_duplicates(self):  # T13-14, T13-17
        baseline_job = self.job("baseline")
        baseline, _ = run_adjudicated(baseline_job, adjudicating(baseline_job)[0], rules=None)

        def inside(kind, sent):
            if kind == "adjudicate":
                raise Crash("inside the adjudication call")
        def settled(*_):
            raise Crash("after the adjudication settled, before the round entry")
        for name, patch, fail in (("inside", None, inside),
                                  ("settled", mock.patch.object(Reconciler, "apply_reassess", settled), None)):
            with self.subTest(name):
                e5 = self.job(name)
                with self.assertRaises(Crash):
                    if patch is not None:
                        with patch:
                            run_adjudicated(e5, adjudicating(e5)[0], rules=None)
                    else:
                        run_adjudicated(e5, adjudicating(e5, fail=fail)[0], rules=None)
                resumed = Engine5Job.reopen(e5)
                result, _ = run_adjudicated(resumed, adjudicating(resumed)[0], rules=None)
                self.assertEqual(summary(result), summary(baseline))
                self.assertLessEqual(result.model_calls, baseline.model_calls + (1 if name == "inside" else 0))
                self.assertEqual(counts(resumed)["duplicates"], [])
                self.assertEqual([outcome.labels for outcome in result.rounds],
                                 [outcome.labels for outcome in baseline.rounds])
                again = Engine5Job.reopen(resumed)
                model, _ = adjudicating(again)
                replayed, _ = run_adjudicated(again, model, rules=None)
                self.assertEqual((model.log, replayed.model_dump_json()), ([], result.model_dump_json()))


class AuditTools(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.directory = Path(cls.enterClassContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        cls.e5 = Engine5Job(cls.directory, fixed_ids=True)
        cls.result, _ = run_adjudicated(cls.e5, adjudicating(cls.e5)[0], rules=None)

    def test_replay_check(self):  # T13-15
        report = replay_check(self.directory, settings=self.e5.critic_settings, identity="critic-fixture")
        self.assertEqual((report["dispatched"], report["tables_unchanged"], report["ledger_entries_unchanged"],
                          report["result_equal_to_stored"]), (0, True, True, True))
        self.assertEqual(report["call_rows_before"], report["call_rows_after"])
        self.assertEqual(report["rules"], "ev-t13")

    def test_replay_check_of_a_result_stored_before_ev_t13(self):  # T13-15
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        e5 = Engine5Job(directory, fixed_ids=True)
        result, _ = run_adjudicated(e5, adjudicating(e5)[0], rules="ev-t12")
        key = next(key for key in e5.ledger.entries(DOCUMENT, "result:"))
        old = result.model_dump(mode="json")
        old.pop("rules")
        for outcome in old["rounds"]:
            outcome.pop("labels")
            for record in outcome["adjudications"]:
                for name in ("rules", "gap_form", "stated_absence", "evidence_key", "inconsistent_with"):
                    record.pop(name)
        with e5.job.jobs.write() as db:                     # as EV-T12 code stored it
            db.execute("UPDATE engine2_strategy_plans SET payload=? WHERE strategy='verification' AND operation=?",
                       (json.dumps(old), key))
        report = replay_check(directory, settings=e5.critic_settings, identity="critic-fixture")
        self.assertEqual((report["dispatched"], report["tables_unchanged"], report["rules"],
                          report["identical_to_stored_json_without_new_fields"]), (0, True, None, True))
        self.assertEqual(without_new_fields(VerificationResult.model_validate(old).model_dump(mode="json")), old)

    def test_refinalize(self):  # T13-22
        report = refinalize(self.directory, index_config_key=self.e5.job.index_config_key)
        self.assertTrue(report["tables_unchanged"])
        self.assertEqual(report["writes_kept_in_memory"], ["final"])
        self.assertTrue(all(gap["stored_codes"] == gap["recomputed_codes"] and gap["other_fields_identical"]
                            for gap in report["gaps"].values()))


class FrozenDataset(TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = dataset()
        cls.items = cls.data["items"]

    def test_freeze_and_provenance(self):  # T13-19
        text = DATASET.read_bytes().replace(b"\r\n", b"\n")
        self.assertEqual(hashlib.sha256(text).hexdigest(), DATASET_SHA256)
        self.assertEqual(self.data["id"], "engine5-adjudication-v2")
        self.assertEqual(len(self.items), 33)
        self.assertEqual(sum(item["provenance"]["set"] == "set-1" for item in self.items)
                         + sum(item["provenance"]["set"] == "probe" for item in self.items), 18)
        self.assertEqual(sum(item["provenance"]["set"] == "set-2" for item in self.items), 15)
        self.assertTrue(all(item["origin"] == "historical" for item in self.items))
        self.assertTrue(all(entry["origin"] == "constructed" for entry in self.data["constructed"]))
        self.assertIn("not an independent held-out evaluation", self.data["purpose"].lower())
        for item in self.items:
            self.assertIn("AI reviewer", item["manual"]["reviewer"])
            self.assertTrue(item["model_generated"])
            self.assertNotIn("manual", item["model_generated"])
        tags = [tag for item in self.items for tag in item["manual"]["tags"]]
        self.assertEqual(tags.count("reported_finding_false_accept"), 4)
        self.assertEqual(tags.count("legitimate_final_retain"), 9)
        self.assertGreaterEqual(tags.count("unsupported_reject"), 5)
        self.assertGreaterEqual(tags.count("absence_claim"), 3)
        Adjudication.model_validate(next(entry for entry in self.data["constructed"]
                                         if entry["kind"] == "legacy_record")["record"])

    @staticmethod
    def assessments(item):
        """The recorded v2 assessments of an item: in-run (set 2) or the two v2 re-adjudication passes."""
        found = [entry["record"] for entry in item["model_generated"].get("readjudication_v2", ())]
        if not found:
            found = [item["model_generated"]["in_run"]]
        return found

    @staticmethod
    def rebuild(record, proposed, form=None):
        quotes = [AdjudicatedQuote.model_validate(quote) for quote in record["quotes"]]
        common = dict(number=1, quotes=[{"id": quote.quote, "relevance": quote.relevance or "unrelated",
                                         "scope": quote.scope or "unclear"} for quote in quotes],
                      gap_status=record["gap_status"], strength=record["strength"],
                      extraction_error=record["extraction_error"], note_stance=record["note_stance"],
                      reason=record["reason"])
        reply = (AdjudicationItemReply.model_validate_json(json.dumps(common)) if form is None
                 else AdjudicationItemReplyV3.model_validate_json(json.dumps(
                     {**common, "gap_form": form[0], "stated_absence": form[1]})))
        return verdict(proposed, reply, quotes)

    def test_v2_rules_reproduce_the_recorded_decisions(self):  # T13-19 (a)
        checked = 0
        for item in self.items:
            proposed = item["proposed"]["outcome"]
            for record in self.assessments(item):
                with self.subTest(item["id"]):
                    upheld, codes = self.rebuild(record, proposed)
                    self.assertEqual(upheld, record["upheld"])
                    recorded = [code for code in record["reason_codes"] if code not in {
                        "adjudicated", "counter_search_bounded", "adjudication_failed", "brief_truncated"}]
                    self.assertEqual(list(codes), recorded)
                    checked += 1
        self.assertEqual(checked, 15 + 2 * 18)

    def test_ev_t13_rules_with_the_manual_form_give_the_expected_decisions(self):  # T13-19 (b)
        outcomes = {}
        for item in self.items:
            manual = item["manual"]
            proposed = item["proposed"]["outcome"]
            for record in self.assessments(item):
                with self.subTest(item["id"]):
                    upheld, codes = self.rebuild(record, proposed, (manual["gap_form"], manual["stated_absence"]))
                    decision = proposed if upheld else "uncertain"
                    retention = (("verified" if item["proposed"]["evidence_tier"] == "verified" else "provisional")
                                 if upheld and proposed == "retain" else None)
                    self.assertEqual({"decision": decision, "retention": retention}, manual["expected_ev_t13"])
                    if "reported_finding_false_accept" in manual["tags"]:
                        self.assertIn("not_a_gap_statement", codes)
                    outcomes.setdefault(tuple(manual["tags"]), set()).add(decision)
        self.assertEqual(outcomes[("reported_finding_false_accept",)], {"uncertain"})
        self.assertEqual(outcomes[("legitimate_final_retain",)], {"retain"})
        self.assertNotIn("reject", {decision for values in outcomes.values() for decision in values})
