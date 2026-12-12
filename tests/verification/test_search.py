"""EV-T05: critic search with write-ahead reservations, identity-based dedupe and fair slot selection."""

from pathlib import Path
from tempfile import TemporaryDirectory
from unittest import TestCase

from research_gap.discovery.contracts import Record
from research_gap.discovery.providers import SearchError
from research_gap.discovery.ranking import study_groups
from research_gap.discovery.workflow import operation
from research_gap.understanding.preliminary import job_studies
from research_gap.understanding.strategy_contracts import StrategySettings
from research_gap.verification.contracts import CriticQuery, VerificationLimits
from research_gap.verification.search import CriticSearch
from research_gap.verification.store import VerificationLedger, load_fast_path

from verification import fixtures
from verification.fakes import Clock, Crash, FakeRanker, FrozenProvider, failing

SOURCES = ("openalex", "core", "arxiv")


class Case(TestCase):
    scenario = "S1-four-outcomes"
    padding = 0

    def setUp(self):
        self.directory = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.job = fixtures.seed_job(self.directory, padding=self.padding)
        self.ledger = VerificationLedger(self.job.repo, "fixture-model", StrategySettings())
        self.request = load_fast_path(self.job.repo).request
        self.clock = Clock()
        self.ranker = FakeRanker()

    def providers(self, scenario=None, sources=SOURCES, **options):
        pages = fixtures.pool_pages(scenario or self.scenario)
        return [FrozenProvider(source, {terms: by_source.get(source, ()) for terms, by_source in pages.items()},
                               clock=self.clock, **options) for source in sources]

    def plan(self, round_index=0, gaps=None):
        items = fixtures.script(self.scenario)["rounds"][round_index]["plan"]
        return [item for item in items if gaps is None or item["gap"] in gaps]

    def queries(self, gaps=None, sides=("counter", "supporting")):
        return tuple(CriticQuery(revision_id=self.job.revisions[item["gap"]].id, side=query["side"],
                                 terms=query["terms"], facet=query["facet"])
                     for item in self.plan(gaps=gaps) for query in item["queries"] if query["side"] in sides)

    def revisions(self, queries):
        by_id = {revision.id: revision for revision in self.job.revisions.values()}
        return {query.revision_id: by_id[query.revision_id] for query in queries}

    def search(self, providers, queries, *, limits=VerificationLimits(), seconds=600.0, ranker=None, round_number=1):
        engine = CriticSearch(self.job.repo, self.ledger, self.request, providers, ranker or self.ranker, limits,
                              clock=self.clock, wait=self.clock.wait)
        return engine.run(round_number, queries, self.revisions(queries), seconds=seconds)

    def rows(self, where="1=1", values=()):
        with self.job.jobs.connect() as db:
            return db.execute(f"""SELECT * FROM discovery_attempts WHERE job_id=? AND operation LIKE '["critic",%'
                AND {where} ORDER BY started, operation, number""", (self.job.ids.job_id, *values)).fetchall()

    def label(self, study_id):
        names = {value: key for key, value in self.job.labels.items()}
        if study_id in names:
            return names[study_id]
        record_ids = {fixtures.pool_record(item["label"]).version_id: item["label"]
                      for item in fixtures.load()["pool"]["studies"]}
        study = next(item for item in job_studies(self.job.repo) if item.id == study_id)
        return record_ids.get(study.scored_version_id, study.scored_version_id)


class JournalTests(Case):
    def test_each_provider_call_has_one_critic_row_and_full_coverage(self):  # T05-1
        result = self.search(self.providers(), self.queries(["G1", "G3", "G5"], ("counter",)))
        self.assertEqual(result.provider_calls, 9)
        rows = self.rows()
        self.assertEqual(len(rows), 9)
        self.assertTrue(all(row["kind"] == "provider" and row["payload"] for row in rows))
        self.assertEqual({source: item.status for source, item in result.coverage.items()},
                         dict.fromkeys(SOURCES, "complete"))

    def test_the_row_exists_before_the_provider_answers(self):  # T05-2
        seen = []

        def before(provider, query):
            key = operation("critic", 1, provider.source, query.terms, None)
            row = self.rows("operation=? AND payload IS NULL", (key,))
            seen.append(len(row))
        self.search(self.providers(before=before), self.queries(["G1"], ("counter",)))
        self.assertEqual(seen, [1, 1, 1])

    def test_an_interrupted_attempt_counts_and_is_retried_once_within_the_cap(self):  # T05-3
        limits = VerificationLimits(max_provider_calls_per_round=2)
        queries = self.queries(["G1", "G3"], ("counter",))
        crashing = self.providers(sources=("openalex",), script=[Crash()])
        with self.assertRaises(Crash):
            self.search(crashing, queries, limits=limits)
        self.assertEqual([row["payload"] for row in self.rows()], [None])
        provider = self.providers(sources=("openalex",))
        result = self.search(provider, queries, limits=limits)
        events = [(item.query.terms == queries[0].terms, item.status, item.reason) for item in result.attempts]
        self.assertEqual(events, [(True, "error", "interrupted_attempt"), (True, "success", None),
                                  (False, "unattempted", "search_budget_exhausted")])
        self.assertEqual((len(self.rows()), result.provider_calls, len(provider[0].calls)), (2, 2, 1))

    def test_provider_spacing_is_kept_between_critic_calls(self):  # T05-4
        self.search(self.providers(sources=("arxiv", "core")), self.queries(["G1", "G3"], ("counter",)))
        self.assertEqual(self.clock.waits, [3.0, 3.0])
        for source, spacing in (("arxiv", 3.0), ("core", 6.0)):
            started = [row["started"] for row in self.rows("source=?", (source,))]
            self.assertEqual(len(started), 2)
            self.assertGreaterEqual(started[1] - started[0], spacing)

    def test_arxiv_429_without_retry_after_waits_ten_seconds_then_retries(self):  # T05-5
        query = self.queries(["G1"], ("counter",))
        result = self.search(self.providers(sources=("arxiv",), script=[SearchError("rate_limited", True), None]),
                             query)
        self.assertEqual(self.clock.waits, [10.0])
        self.assertEqual([(item.status, item.attempt) for item in result.attempts], [("error", 1), ("success", 2)])

    def test_arxiv_backoff_beyond_the_budget_is_unattempted(self):  # T05-5
        result = self.search(self.providers(sources=("arxiv",), script=[SearchError("rate_limited", True), None]),
                             self.queries(["G1"], ("counter",)), seconds=5)
        self.assertEqual((result.attempts[-1].status, result.attempts[-1].reason),
                         ("unattempted", "provider_delay_exceeds_budget"))
        self.assertIn("provider_delay_exceeds_budget", result.coverage["arxiv"].reasons)
        self.assertEqual(self.clock.waits, [])

    def test_full_outage_fails_every_source_and_selects_nothing(self):  # T05-6
        result = self.search([failing(source, clock=self.clock) for source in SOURCES], self.queries())
        self.assertEqual({item.status for item in result.coverage.values()}, {"failed"})
        self.assertEqual((result.counter_searched, result.searched, result.selected), ((), (), ()))
        self.assertTrue(all(reason == "no_provider_page" for reason in result.selection_reason.values()))
        self.assertLessEqual(result.provider_calls, VerificationLimits().max_provider_calls_per_round)

    def test_core_without_a_key_is_unattempted_and_the_others_run(self):  # T05-7
        providers = self.providers()
        providers[1].key = None
        result = self.search(providers, self.queries(["G1", "G3"], ("counter",)))
        self.assertEqual((result.coverage["core"].status, result.coverage["core"].reasons),
                         ("unattempted", ("credential_error",)))
        self.assertEqual(providers[1].calls, [])
        self.assertEqual(self.rows("source='core'"), [])
        self.assertEqual((result.coverage["openalex"].status, result.coverage["arxiv"].status),
                         ("complete", "complete"))


class SelectionTests(Case):
    def test_records_outside_the_filters_are_excluded_with_reasons(self):  # T05-8
        query = self.queries(["G1"], ("counter",))
        old = Record(source="openalex", work_id="W-e5-old", title="An old keyword spotting study",
                     abstract="Old.", authors=("Old Author",), doi="10.5555/e5.old", published="2019-05-01",
                     language="en")
        german = old.model_copy(update={"work_id": "W-e5-de", "doi": "10.5555/e5.de", "language": "de",
                                        "published": "2022-01-01", "title": "Eine Studie"})
        provider = FrozenProvider("openalex", {query[0].terms: (old, german)})
        result = self.search([provider], query)
        self.assertEqual(result.excluded, {old.version_id: "outside_date_range",
                                           german.version_id: "language_mismatch"})
        self.assertEqual(result.selected, ())
        self.assertEqual(result.selection_reason, {f"{query[0].revision_id}:counter": "no_new_hits"})

    def test_replay_makes_no_provider_or_ranker_call(self):  # T05-13
        first = self.search(self.providers(), self.queries())
        broken = [FrozenProvider(source, before=lambda *_: self.fail("provider called on replay"))
                  for source in SOURCES]
        ranker = FakeRanker()
        again = self.search(broken, self.queries(), ranker=ranker)
        self.assertEqual((again, ranker.calls), (first, []))
        self.assertEqual(len(self.rows()), first.provider_calls)

    def test_new_studies_get_group_ids_and_ranks_after_the_shortlist(self):  # T05-14
        before = {study.id for study in job_studies(self.job.repo)}
        result = self.search(self.providers(), self.queries())
        self.assertEqual([self.label(study.id) for study in result.selected], ["N1", "N2", "N3", "N6"])
        for study in result.selected:
            self.assertEqual(study_groups(list(study.versions))[0][0][0], study.id)
            self.assertNotIn(study.id, before)
        self.assertEqual([study.rank for study in result.selected], [7, 8, 9, 10])
        self.assertEqual(job_studies(self.job.repo)[-4:], result.selected)

    def test_providers_receive_only_terms_and_the_stored_filters(self):  # T05-15
        providers = self.providers()
        self.search(providers, self.queries())
        texts = [self.job.idea, *(revision.claim for revision in self.job.revisions.values()),
                 *(revision.question for revision in self.job.revisions.values())]
        terms = {query.terms for query in self.queries()}
        for provider in providers:
            self.assertEqual(len(provider.calls), 6)
            for sent_terms, _, cursor, idea, filters, page_size in provider.calls:
                self.assertIn(sent_terms, terms)
                self.assertEqual((idea, cursor, page_size), (sent_terms, None, 25))
                self.assertEqual(filters, {"from": "2020-01-01", "language": "en"})
                self.assertFalse(any(text in repr(provider.calls) for text in texts))

    def test_counter_searched_revisions_need_a_page_for_their_counter_query(self):  # coverage per revision
        queries = self.queries(["G1", "G2"])
        providers = [FrozenProvider("openalex", {q.terms: () for q in queries if q.side == "supporting"})]
        providers[0].script = [SearchError("request_rejected_400"), None, None]
        result = self.search(providers, queries)
        g1, g2 = (self.job.revisions[gap].id for gap in ("G1", "G2"))
        self.assertEqual(result.counter_searched, (g2,))
        self.assertEqual(result.searched, (g2,))
        self.assertEqual(result.selection_reason[f"{g1}:counter"], "no_provider_page")


class DedupeTests(Case):
    scenario = "S3-dedupe"

    def test_other_provider_copies_are_existing_hits_and_use_no_slot(self):  # T05-9
        result = self.search(self.providers(), self.queries())
        expected = fixtures.scenario("S3-dedupe")["expected"]["round1"]
        copies = {name: fixtures.copy_record(name).version_id for name in expected["existing"]}
        self.assertEqual({name: self.label(result.existing[version]) for name, version in copies.items()},
                         expected["existing"])
        g5 = f"{self.job.revisions['G5'].id}:counter"
        for label in ("A", "B", "D"):
            self.assertIn(g5, result.hits[self.job.labels[label]])
        self.assertEqual(sorted(self.label(study.id) for study in result.selected),
                         sorted(expected["new_studies"]))
        self.assertEqual(len(result.selected), expected["new_studies_attempted"])

    def test_a_title_only_match_is_a_new_ambiguous_study(self):  # T05-10
        result = self.search(self.providers(), self.queries())
        x = fixtures.pool_record("X").version_id
        new = next(study for study in result.selected if study.scored_version_id == x)
        self.assertEqual(result.ambiguous, ((new.id, self.job.labels["F"]),))
        self.assertNotIn(x, result.existing)


class CapTests(Case):
    scenario = "S4-caps"
    padding = 19

    def test_ten_new_studies_per_round_when_twenty_five_are_attempted(self):  # T05-11
        result = self.search(self.providers(), self.queries())
        self.assertEqual((result.attempted_before, result.slots, len(result.selected)), (25, 10, 10))
        self.assertIn("round_cap", result.selection_reason.values())


class GlobalCapTests(Case):
    scenario = "S4-caps"
    padding = 38

    def test_one_new_study_when_forty_four_are_attempted(self):  # T05-11
        result = self.search(self.providers(), self.queries())
        self.assertEqual((result.attempted_before, result.slots, len(result.selected)), (44, 1, 1))
        self.assertIn("global_cap", result.selection_reason.values())


class FairnessTests(Case):
    def test_round_robin_across_revisions_with_counter_hits_first(self):  # T05-12
        gaps = ("G1", "G3", "G5")
        queries, pages, side_of = [], {}, {}
        for gap in gaps:
            for side in ("counter", "supporting"):
                terms = f"fairness {gap} {side}"
                queries.append(CriticQuery(revision_id=self.job.revisions[gap].id, side=side, terms=terms,
                                           facet="fairness"))
                records = []
                for number in range(6):
                    title = f"Fairness {gap} {side} {number}"
                    records.append(Record(source="openalex", work_id=f"W-e5-fair-{gap}-{side}-{number}", title=title,
                                          abstract="Synthetic fairness record.", authors=(f"Fair {gap}{side}{number}",),
                                          doi=f"10.5555/e5.fair.{gap}.{side}.{number}", published="2022-01-01",
                                          language="en"))
                    side_of[title] = (gap, side)
                pages[terms] = tuple(records)
        # Supporting hits score higher: counter hits must still come first within a revision.
        ranker = FakeRanker({title: (5.0 if side == "supporting" else 1.0) for title, (_, side) in side_of.items()})
        result = self.search([FrozenProvider("openalex", pages)], tuple(queries), ranker=ranker)
        picked = [side_of[study.versions[0].title] for study in result.selected]
        self.assertEqual([gap for gap, _ in picked], ["G1", "G3", "G5"] * 3 + ["G1"])
        self.assertEqual({side for _, side in picked}, {"counter"})
        self.assertEqual([sum(gap == name for gap, _ in picked) for name in gaps], [4, 3, 3])
