"""EV-T07: the two critic calls and the decision validator (EV-05, EV-G, EV-H)."""

import json
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from research_gap.comparison.engine import ComparisonEngine
from research_gap.gaps.brief import build_brief
from research_gap.gaps.contracts import EvidenceRef
from research_gap.understanding.field_profiles import field_settings
from research_gap.understanding.strategy_model import build_payload
from research_gap.verification.contracts import CriticItemReply
from research_gap.verification.critic import (INSTRUCTIONS, SCHEMAS, critic_payload, run_critic, scoped_brief,
                                              validate_items)

from comparison.direct import edge_latency_input
from verification import fixtures
from verification.fakes import CriticModel
from verification.harness import Engine5Job


def item(number, outcome, supporting=(), conflicting=(), reason="Judged on the cited evidence.", queries=(),
         refined=None):
    refined = refined or {}
    return CriticItemReply(revision=number, outcome=outcome, supporting=tuple(supporting),
                           conflicting=tuple(conflicting), reason=reason, refined_claim=refined.get("claim"),
                           refined_rationale=refined.get("rationale"), refined_question=refined.get("question"),
                           queries=tuple(queries))


def reply(*items):
    return {"items": [entry.model_dump(mode="json") for entry in items]}


class Case(TestCase):
    critic_settings = None

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.e5 = Engine5Job(self.directory, critic_settings=self.critic_settings)
        self.job = self.e5.job
        self.revisions = [self.job.revisions[gap] for gap in ("G1", "G2", "G3", "G4", "G5")]
        self.brief = scoped_brief(self.job.snapshot, self.job.data, self.job.idea, self.revisions)

    def alias(self, study, field, quote, tier=None):
        ref = {"study": study, "field": field, "quote_contains": quote, **({"tier": tier} if tier else {})}
        return fixtures.resolve_ref(self.brief, self.job.labels, ref).alias

    def gap(self, label):
        return [revision.gap_id for revision in self.revisions].index(self.job.revisions[label].gap_id) + 1

    def validate(self, items, stage="reassess", searched=None):
        searched = {revision.id for revision in self.revisions} if searched is None else searched
        return validate_items(items, stage=stage, round_number=1, revisions=self.revisions, brief=self.brief,
                              data=self.job.data, counter_searched=searched)

    def decided(self, judgements, label):
        return next(entry for entry in judgements if entry.revision.id == self.job.revisions[label].id)

    def call(self, model, stage="plan", max_calls=8, **options):
        return run_critic(self.e5.repo, model, self.e5.critic_settings, stage=stage, round_number=1,
                          revisions=self.revisions, snapshot=self.job.snapshot, data=self.job.data, brief=self.brief,
                          max_calls=max_calls, **options)

    def plan_reply(self):
        items = []
        for number, entry in enumerate(fixtures.script("S1-four-outcomes")["rounds"][0]["plan"], 1):
            queries = [{"side": query["side"], "terms": query["terms"], "facet": query["facet"]}
                       for query in entry["queries"]]
            supporting = [self.alias(ref["study"], ref["field"], ref["quote_contains"]) for ref in entry["supporting"]]
            items.append(item(number, "search", supporting, queries=queries, reason=entry["reason"]))
        return reply(*items)

    def calls(self):
        return self.e5.count("SELECT count(*) FROM engine2_strategy_calls WHERE strategy='verification'")


class CallTests(Case):
    def test_plan_reserves_one_call_and_returns_validated_queries(self):  # T07-1
        result = self.call(CriticModel(self.e5.critic_settings, [self.plan_reply()]))
        self.assertEqual((result.calls, self.calls(), result.error), (1, 1, None))
        for judgement in result.judgements:
            self.assertEqual(judgement.decision.decision.outcome, "uncertain")
            self.assertEqual(judgement.decision.reason_codes, ("needs_search",))
            self.assertEqual(sum(query.side == "counter" for query in judgement.queries), 1)
            self.assertTrue(all(query.revision_id == judgement.revision.id for query in judgement.queries))
        g2 = self.decided(result.judgements, "G2")
        self.assertEqual([query.side for query in g2.queries], ["counter", "supporting"])
        self.assertEqual(len(g2.decision.decision.supporting_ids), 2)      # its cited support is kept (rule 10)

    def test_plan_retain_is_refused(self):  # T07-2
        model = CriticModel(self.e5.critic_settings, [reply(item(1, "retain", [self.alias("A", "limitations",
                                                                                          "energy")]))])
        result = self.call(model)
        g1 = self.decided(result.judgements, "G1")
        self.assertEqual((g1.decision.decision.outcome, g1.decision.reason_codes, g1.queries),
                         ("uncertain", ("retain_before_search",), ()))
        self.assertEqual(result.rejected, ((1, "retain_before_search"),))

    def test_plan_reject_from_existing_verified_evidence(self):  # T07-3
        conflicting = self.alias("D", "limitations", "background noise")
        result = self.call(CriticModel(self.e5.critic_settings, [reply(item(1, "reject", conflicting=[conflicting]))]))
        g1 = self.decided(result.judgements, "G1").decision
        self.assertEqual((g1.decision.outcome, g1.evidence_tier, g1.stops_search, g1.stage, g1.decision.corpus_id),
                         ("reject", "verified", True, "plan", self.job.corpus_id))

    def test_invalid_json_is_retried_within_the_attempts(self):  # T07-14
        settings = self.e5.critic_settings
        self.assertGreaterEqual(settings.retries, 1)
        model = CriticModel(settings, ["not json", self.plan_reply()])
        result = self.call(model)
        self.assertEqual((result.calls, result.error, len(model.payloads)), (2, None, 2))
        self.assertTrue(all(entry.queries for entry in result.judgements))

    def test_invalid_json_until_the_cap_leaves_every_revision_uncertain(self):  # T07-15
        model = CriticModel(self.e5.critic_settings, ["not json", "still not json", "never sent"])
        result = self.call(model, max_calls=1)
        self.assertEqual((len(model.payloads), result.calls), (1, 1))
        self.assertTrue(all(entry.decision.reason_codes[0] == "critic_unavailable" for entry in result.judgements))
        self.assertTrue(all(entry.queries == () for entry in result.judgements))
        none = self.call(CriticModel(self.e5.critic_settings), stage="reassess", max_calls=0)
        self.assertEqual((none.calls, none.error), (0, "reassess_budget_or_retry_limit"))

    def test_a_settled_reply_replays_with_zero_calls_even_without_budget(self):  # T07-16
        first = self.call(CriticModel(self.e5.critic_settings, [self.plan_reply()]))
        again = self.call(CriticModel(self.e5.critic_settings), max_calls=0)
        self.assertEqual([entry.decision for entry in again.judgements], [entry.decision for entry in first.judgements])
        self.assertEqual([entry.queries for entry in again.judgements], [entry.queries for entry in first.judgements])
        self.assertEqual(self.calls(), 1)

    def test_the_model_receives_no_raw_identifier(self):  # T07-20
        model = CriticModel(self.e5.critic_settings, [self.plan_reply()])
        self.call(model)
        sent = json.dumps(model.payloads[0])
        identifiers = {self.job.corpus_id, self.job.snapshot.snapshot_id, *self.job.labels.values(),
                       *(revision.id for revision in self.revisions), *(revision.gap_id for revision in self.revisions),
                       *(e for ref in self.brief.evidence for e in ref.evidence_ids),
                       *(document for document in self.job.data.document_ids)}
        self.assertEqual([value for value in identifiers if value in sent], [])
        payload = model.sent()
        self.assertEqual(set(payload), {"idea", "revisions", "studies"})
        self.assertEqual(set(payload["studies"][0]), {"study", "title", "evidence", "unknown_fields"})


class ContextTests(Case):
    def setUp(self):
        super().setUp()
        # Long quotes, so that each cut of the ladder changes the request size.
        self.brief = self.brief.model_copy(update={"evidence": tuple(
            ref.model_copy(update={"quotes": (" ".join([ref.quotes[0]] * 8),)}) for ref in self.brief.evidence)})

    def sizes(self):
        model = CriticModel(self.e5.critic_settings)
        return {limit: model.input_size(build_payload(self.e5.critic_settings, INSTRUCTIONS["plan"],
                                                      critic_payload(self.brief, self.revisions, limit),
                                                      SCHEMAS["plan"]))
                for limit in (400, 250, 150)}

    def test_quotes_are_shortened_then_refused(self):  # T07-17
        sizes = self.sizes()
        self.assertTrue(sizes[400] > sizes[250] > sizes[150])
        settings = self.e5.critic_settings
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        fits = settings.model_copy(update={"context_tokens": sizes[250] + settings.output_tokens})
        small = Engine5Job(directory, critic_settings=fits)
        model = CriticModel(fits, [self.plan_reply()])
        result = run_critic(small.repo, model, fits, stage="plan", round_number=1, revisions=self.revisions,
                            snapshot=self.job.snapshot.model_copy(update={"session_id": small.repo.scope[0],
                                                                          "job_id": small.repo.scope[1]}),
                            data=self.job.data, brief=self.brief, max_calls=8)
        self.assertEqual(result.quote_characters, 250)
        aliases = {entry["id"] for study in model.sent()["studies"] for entry in study["evidence"]}
        self.assertEqual(aliases, {ref.alias for ref in self.brief.evidence})
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        tiny = settings.model_copy(update={"context_tokens": sizes[150] + settings.output_tokens - 1})
        refused = Engine5Job(directory, critic_settings=tiny)
        model = CriticModel(tiny)
        result = run_critic(refused.repo, model, tiny, stage="plan", round_number=1, revisions=self.revisions,
                            snapshot=self.job.snapshot.model_copy(update={"session_id": refused.repo.scope[0],
                                                                          "job_id": refused.repo.scope[1]}),
                            data=self.job.data, brief=self.brief, max_calls=8)
        self.assertEqual((result.error, result.calls, model.payloads), ("context_limit", 0, []))
        self.assertTrue(all(entry.decision.decision.outcome == "uncertain" for entry in result.judgements))


    def wide_brief(self):
        """G1 alone over every study of the snapshot, so some studies are not cited (long quotes, as above)."""
        brief = scoped_brief(self.job.snapshot, self.job.data, self.job.idea, self.revisions[:1],
                             examined=[row.study_id for row in self.job.snapshot.matrix.rows])
        return brief.model_copy(update={"evidence": tuple(
            ref.model_copy(update={"quotes": (" ".join([ref.quotes[0]] * 8),)}) for ref in brief.evidence)})

    def uncited(self, brief):
        cited = set(self.revisions[0].evidence_ids)
        studies = {ref.study_id for ref in brief.evidence if cited & set(ref.evidence_ids)}
        return [study for study in brief.titles if study not in studies]

    def g1_plan(self, brief):
        """G1's scripted plan item, its aliases resolved against `brief`."""
        entry = fixtures.script("S1-four-outcomes")["rounds"][0]["plan"][0]
        queries = [{key: query[key] for key in ("side", "terms", "facet")} for query in entry["queries"]]
        supporting = [fixtures.resolve_ref(brief, self.job.labels, ref).alias for ref in entry["supporting"]]
        return reply(item(1, "search", supporting, queries=queries, reason=entry["reason"]))

    def run_on(self, settings, brief, replies, stage="plan", **options):
        directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        job = Engine5Job(directory, critic_settings=settings)
        model = CriticModel(settings, replies)
        result = run_critic(job.repo, model, settings, stage=stage, round_number=1, revisions=self.revisions[:1],
                            snapshot=self.job.snapshot.model_copy(update={"session_id": job.repo.scope[0],
                                                                          "job_id": job.repo.scope[1]}),
                            data=self.job.data, brief=brief, max_calls=8,
                            counter_searched=[self.revisions[0].id] if stage == "reassess" else (),
                            **options)
        return result, model

    def test_studies_are_left_out_lowest_priority_first(self):  # T07-21
        brief = self.wide_brief()
        priority = tuple(self.uncited(brief))
        self.assertGreaterEqual(len(priority), 2)
        settings = self.e5.critic_settings

        def tight(stage):          # one byte short of the whole brief at the shortest cut
            full = CriticModel(settings).input_size(build_payload(settings, INSTRUCTIONS[stage],
                                                                  critic_payload(brief, self.revisions[:1], 150),
                                                                  SCHEMAS[stage]))
            return settings.model_copy(update={"context_tokens": full + settings.output_tokens - 1})
        result, model = self.run_on(tight("plan"), brief, [self.g1_plan(brief)], priority=priority)
        self.assertEqual(result.quote_characters, 150)
        self.assertTrue(result.omitted)
        self.assertEqual(result.omitted, priority[len(priority) - len(result.omitted):])
        sent = model.sent()
        self.assertEqual(sent["omitted_studies"]["count"], len(result.omitted))
        self.assertEqual({study["title"] for study in sent["studies"]},
                         {title for study, title in brief.titles.items() if study not in result.omitted})
        self.assertLessEqual(model.input_size(model.payloads[0]) + settings.output_tokens,
                             tight("plan").context_tokens)
        self.assertTrue(all(entry.decision.reason_codes == ("needs_search", "brief_truncated")
                            for entry in result.judgements))
        # The model never saw a left-out study's evidence, so a (guessed) alias of it is unknown.
        hidden = next(ref.alias for ref in brief.evidence if ref.study_id == result.omitted[-1])
        result, _ = self.run_on(tight("reassess"), brief, [reply(item(1, "reject", conflicting=[hidden]))],
                                stage="reassess", priority=priority)
        self.assertEqual(result.omitted[-1], priority[-1])
        self.assertIn((1, "unknown_alias"), result.rejected)

    def test_a_brief_that_fits_is_unchanged_by_a_priority_order(self):  # T07-22
        brief = self.wide_brief()
        settings = self.e5.critic_settings
        plain, plain_model = self.run_on(settings, brief, [self.g1_plan(brief)])
        ordered, ordered_model = self.run_on(settings, brief, [self.g1_plan(brief)],
                                             priority=tuple(self.uncited(brief)))
        self.assertEqual(ordered_model.payloads, plain_model.payloads)
        self.assertEqual((ordered.omitted, ordered.quote_characters), ((), plain.quote_characters))
        self.assertNotIn("omitted_studies", ordered_model.sent())
        self.assertEqual([entry.decision for entry in ordered.judgements],
                         [entry.decision for entry in plain.judgements])

class ValidatorTests(Case):
    def test_unknown_alias_rejects_only_that_item(self):  # T07-4
        b_lim = self.alias("B", "limitations", "only English")
        judgements, rejected = self.validate([item(1, "reject", conflicting=["E999"]),
                                              item(2, "uncertain", [b_lim])])
        self.assertEqual(self.decided(judgements, "G1").decision.reason_codes, ("unknown_alias",))
        self.assertEqual(self.decided(judgements, "G2").decision.reason_codes, ())
        self.assertEqual(rejected, [(1, "unknown_alias")])

    def test_an_alias_on_both_sides_is_rejected(self):  # T07-5
        b_lim = self.alias("B", "limitations", "only English")
        judgements, rejected = self.validate([item(2, "retain", [b_lim], [b_lim])])
        self.assertEqual(self.decided(judgements, "G2").decision.reason_codes, ("both_sides",))
        self.assertEqual(rejected, [(2, "both_sides")])

    def test_the_tier_is_computed_not_taken_from_the_reason(self):  # T07-6
        c_lim = self.alias("C", "limitations", "English keywords only")
        judgements, _ = self.validate([item(1, "reject", conflicting=[c_lim], reason="Verified in the full text.")])
        decision = self.decided(judgements, "G1").decision
        self.assertEqual((decision.decision.outcome, decision.evidence_tier), ("reject", "abstract"))

    def test_retain_without_a_counter_search_is_downgraded(self):  # T07-7
        b_lim = self.alias("B", "limitations", "only English")
        judgements, _ = self.validate([item(2, "retain", [b_lim])], searched=set())
        decision = self.decided(judgements, "G2").decision
        self.assertEqual((decision.decision.outcome, decision.reason_codes, decision.evidence_tier),
                         ("uncertain", ("retain_without_counter_search",), None))

    def test_retain_on_one_abstract_study_does_not_stop(self):  # T07-8
        c_lim = self.alias("C", "limitations", "English keywords only")
        decision = self.decided(self.validate([item(2, "retain", [c_lim])])[0], "G2").decision
        self.assertEqual((decision.decision.outcome, decision.evidence_tier, decision.stops_search),
                         ("retain", "abstract", False))

    def test_retain_on_two_studies_or_verified_stops(self):  # T07-9
        b_lim = self.alias("B", "limitations", "only English")
        c_lim = self.alias("C", "limitations", "English keywords only")
        two = self.decided(self.validate([item(2, "retain", [b_lim, c_lim])])[0], "G2").decision
        self.assertEqual((two.evidence_tier, two.stops_search), ("abstract", True))
        verified = self.decided(self.validate([item(2, "retain", [b_lim])])[0], "G2").decision
        self.assertEqual((verified.evidence_tier, verified.stops_search), ("verified", True))

    def test_visible_reason_cutoff_is_disclosed(self):
        entry = item(3, "uncertain", reason="The supplied text does not establish whether,")
        rows, _ = self.validate([entry])
        result = self.decided(rows, "G3").decision.decision
        self.assertEqual(result.outcome, "uncertain")
        self.assertIn("incomplete", result.reason)

    def test_cutoff_and_final_round_cannot_create_an_unchecked_revision(self):
        alias = self.alias("D", "limitations", "background noise")
        for final, claim, code in [
            (False, "The evidence does not establish whether,", "incomplete_statement"),
            (True, "Performance under loud noise remains unclear.", "refinement_requires_recheck"),
        ]:
            entry = item(3, "refine", [alias], refined=dict(claim=claim, rationale="Noise is relevant.",
                                                          question="Does noise affect accuracy?"))
            rows, _ = validate_items([entry], stage="reassess", round_number=2, revisions=self.revisions,
                                     brief=self.brief, data=self.job.data, final_review=final)
            result = self.decided(rows, "G3")
            self.assertIsNone(result.refined)
            self.assertEqual(result.decision.reason_codes, (code,))

    def test_universal_wording_in_a_refinement_is_refused(self):  # T07-10
        d_lim = self.alias("D", "limitations", "background noise")
        refined = {"claim": "No prior work has studied noise below 10 dB.", "rationale": "Scoped.",
                   "question": "Is noise below 10 dB studied?"}
        decision = self.decided(self.validate([item(3, "refine", [d_lim], refined=refined)])[0], "G3").decision
        self.assertEqual((decision.decision.outcome, decision.reason_codes), ("uncertain", ("invalid_refinement",)))

    def test_an_unchanged_or_unsupported_refinement_is_refused(self):  # T07-11
        d_lim = self.alias("D", "limitations", "background noise")
        revision = self.job.revisions["G3"]
        same = {"claim": revision.claim.upper() + "  ", "rationale": "Same.", "question": "Same?"}
        narrower = {"claim": "Within the examined studies, noise below 10 dB SNR is not evaluated.",
                    "rationale": "Narrower.", "question": "Below 10 dB?"}
        for entry in (item(3, "refine", [d_lim], refined=same), item(3, "refine", [], refined=narrower)):
            decision = self.decided(self.validate([entry])[0], "G3").decision
            self.assertEqual(decision.reason_codes, ("invalid_refinement",))
        valid = self.decided(self.validate([item(3, "refine", [d_lim], refined=narrower)])[0], "G3")
        self.assertEqual((valid.decision.decision.outcome, valid.refined["claim"]), ("refine", narrower["claim"]))

    def test_a_forged_evidence_id_raises(self):  # T07-12
        forged = EvidenceRef(alias="E99", study_id=self.job.labels["A"], version_id="v", field="findings",
                             tier="verified", value="Forged.", evidence_ids=("forged-passage",), quotes=("Forged.",),
                             location="p. 1")
        self.brief = self.brief.model_copy(update={"evidence": (*self.brief.evidence, forged)})
        with self.assertRaisesRegex(ValueError, "not in the decision corpus"):
            self.validate([item(1, "reject", conflicting=["E99"])])

    def test_the_decision_corpus_must_contain_the_revision_corpus(self):  # T07-13
        with self.assertRaisesRegex(ValueError, "does not contain the revision corpus"):
            validate_items([], stage="reassess", round_number=1, revisions=self.revisions, brief=self.brief,
                           data=self.job.data, documents=lambda corpus: {"unknown-document"})
        judgements, _ = validate_items([], stage="reassess", round_number=1, revisions=self.revisions,
                                       brief=self.brief, data=self.job.data,
                                       documents=lambda corpus: set(self.job.data.document_ids))
        self.assertTrue(all(entry.decision.reason_codes == ("no_reply_item",) for entry in judgements))


class EdgeLatencyTests(TestCase):
    """`edge-latency-comparison-v1`: gap-v1 on starting-v1, then the follow-up study on expanded-v2."""

    def setUp(self):
        data = json.loads((fixtures.DATASET.parent / "edge-latency-v1.json").read_text(encoding="utf-8"))
        raw = data["revisions"][0]
        from research_gap.contracts import CandidateRevision
        self.revision = CandidateRevision(**raw)

    def brief(self, corpus):
        data = edge_latency_input(corpus)
        snapshot = ComparisonEngine().assemble(data)
        return build_brief(snapshot, data, "latency of the benchmark on a Raspberry Pi 4"), data

    def test_a_scripted_retain_on_one_study_does_not_stop(self):  # T07-18
        brief, data = self.brief("starting-v1")
        support = next(ref.alias for ref in brief.evidence if "reported-limitation" in ref.evidence_ids)
        for outcome, expected in (("uncertain", ("uncertain", None, False)), ("retain", ("retain", "verified", True))):
            judgements, _ = validate_items([item(1, outcome, [support])], stage="reassess", round_number=1,
                                           revisions=[self.revision], brief=brief, data=data,
                                           counter_searched={self.revision.id})
            decision = judgements[0].decision
            self.assertEqual((decision.decision.outcome, decision.evidence_tier, decision.stops_search), expected)
        abstract = brief.model_copy(update={"evidence": tuple(
            ref.model_copy(update={"tier": "abstract"}) if ref.alias == support else ref for ref in brief.evidence)})
        judgements, _ = validate_items([item(1, "retain", [support])], stage="reassess", round_number=1,
                                       revisions=[self.revision], brief=abstract, data=data,
                                       counter_searched={self.revision.id})
        self.assertEqual((judgements[0].decision.evidence_tier, judgements[0].decision.stops_search),
                         ("abstract", False))

    def test_the_follow_up_study_rejects_the_gap_on_the_expanded_corpus(self):  # T07-19
        brief, data = self.brief("expanded-v2")
        conflict = next(ref for ref in brief.evidence if "known-counterexample" in ref.evidence_ids)
        starting = set(edge_latency_input("starting-v1").document_ids)
        judgements, _ = validate_items([item(1, "reject", conflicting=[conflict.alias])], stage="reassess",
                                       round_number=1, revisions=[self.revision], brief=brief, data=data,
                                       documents=lambda corpus: starting)
        decision = judgements[0].decision
        self.assertEqual((decision.decision.outcome, decision.evidence_tier, decision.stops_search),
                         ("reject", "verified", True))
        self.assertEqual(decision.decision.conflicting_ids, conflict.evidence_ids)
        self.assertEqual(conflict.study_id, "counterexample")
        passage = next(item for item in json.loads((fixtures.DATASET.parent / "edge-latency-v1.json").read_text(
            encoding="utf-8"))["passages"] if item["id"] == "known-counterexample")
        self.assertIn(passage["quote"], conflict.quotes)
