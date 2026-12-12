"""EV-T02: the frozen `engine5-critic-v1` dataset loads, is internally consistent, and seeds a real job."""

import hashlib
import re
import unittest
from datetime import date
from pathlib import Path
from tempfile import TemporaryDirectory

from research_gap.comparison.contracts import FACTUAL_STATUSES
from research_gap.discovery.contracts import DiscoveryRequest
from research_gap.discovery.ranking import arxiv_key, author_key, doi_key, eligibility, study_groups
from research_gap.gaps.brief import build_brief
from research_gap.gaps.contracts import GapDiscoveryResult
from research_gap.contracts import ResearchSession

from verification import fixtures

# SHA-256 of the dataset with CRLF normalized to LF (also recorded in evaluation/datasets/README.md).
FROZEN_SHA256 = "8ceb721d787b9a77624836c8e9e5efd22a80e013410b90898ea0ca629d2bcd0b"
GAP_LABELS = {"G1", "G2", "G3", "G4", "G5", "G3'", "G3''"}


def title_key(text):
    return " ".join(re.findall(r"\w+", (text or "").casefold()))


def lf_sha256(path: Path) -> str:
    return hashlib.sha256(path.read_bytes().replace(b"\r\n", b"\n")).hexdigest()


class DatasetTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.data = fixtures.load()
        cls.directory = TemporaryDirectory(ignore_cleanup_errors=True)
        cls.job = fixtures.seed_job(Path(cls.directory.name))

    @classmethod
    def tearDownClass(cls):
        cls.directory.cleanup()

    def labels(self):
        studies = {item["label"] for item in self.data["starting"]["studies"]}
        studies |= {item["label"] for item in self.data["pool"]["studies"]}
        return studies | set(self.data["pool"]["copies"]) | {"BULK"}

    def test_candidates_are_valid_first_revisions_on_the_starting_corpus(self):  # T02-1
        gaps = GapDiscoveryResult.model_validate(self.job.gaps.model_dump(mode="json"))
        self.assertEqual(len(gaps.candidates), 5)
        self.assertEqual({item.revision.corpus_id for item in gaps.candidates}, {self.job.corpus_id})
        self.assertTrue(all(item.revision.previous_revision_id is None for item in gaps.candidates))
        self.assertEqual(gaps.snapshot_id, self.job.decision.final_snapshot_id)

    def test_every_quote_is_exact(self):  # T02-2
        for study in self.data["starting"]["studies"]:
            pages = study["acquired"].get("pages") or []
            for passage in study.get("passages", []):
                page = pages[passage["page"] - 1]
                self.assertEqual(page[passage["start"]:passage["start"] + len(passage["quote"])], passage["quote"])
            abstract = study["versions"][0]["abstract"]
            for item in (study.get("screening") or {"fields": {}})["fields"].values():
                if item["status"] == "stated":
                    span = item["span"]
                    self.assertEqual(abstract[span["start"]:span["start"] + len(span["quote"])], span["quote"])
        for study in self.data["pool"]["studies"]:
            parts = [piece if piece.endswith(".") else piece + "." for piece in study["record"]["abstract"].split(". ")]
            for item in study["screening"]:
                self.assertEqual(parts[item["sentence"] - 1], item["quote"])
                self.assertIn(item["quote"], study["record"]["abstract"])
        for check in self.data["checks"]:
            study = next(item for item in self.data["pool"]["studies"] if item["label"] == check["study"])
            self.assertIn(check["quote"], study["full_text"][check["page"] - 1])

    def test_seeded_snapshot_resolves_every_candidate_evidence_id(self):  # T02-3
        known = {span.evidence_id for study in self.job.data.studies for claim in study.claims
                 for span in claim.citations if span.resolved}
        known |= {item.span.evidence_id for study in self.job.data.studies for item in study.observations}
        for bundle in self.job.gaps.candidates:
            self.assertTrue(set(bundle.revision.evidence_ids) <= known, bundle.revision.id)
        brief = build_brief(self.job.snapshot, self.job.data, self.job.idea)
        tiers = {self.job.labels[label]: tier for label, tier in
                 (("A", "verified"), ("B", "verified"), ("C", "abstract"), ("D", "verified"), ("E", "abstract"),
                  ("F", "verified"))}
        for study_id, tier in tiers.items():
            entries = [item for item in brief.evidence if item.study_id == study_id and item.field == "limitations"]
            self.assertEqual([item.tier for item in entries], [tier], study_id)
        rows = {row.study_id: row for row in self.job.snapshot.matrix.rows}
        self.assertIn(rows[self.job.labels["A"]].cells["limitations"].status, FACTUAL_STATUSES)

    def test_identifiers_are_invented(self):  # T02-4
        text = fixtures._raw()
        for doi in re.findall(r"10\.\d{4,9}/[^\s\"]+", text):
            self.assertTrue(doi.startswith("10.5555/"), doi)
        for arxiv in re.findall(r"\"(?:arxiv_id|work_id)\": \"(\d{4}\.\d{4,5})", text):
            self.assertTrue(arxiv.startswith("2999."), arxiv)
        for url in re.findall(r"https?://[^\s\"]+", text):
            self.assertTrue("example.invalid" in url or "doi.org/10.5555" in url, url)

    def test_scenarios_name_only_known_items(self):  # T02-5
        labels = self.labels()
        for item in self.data["scenarios"]:
            rounds = fixtures.script(item["id"])["rounds"]
            for stage in (entry[name] for entry in rounds for name in ("plan", "reassess")):
                for reply in stage:
                    self.assertIn(reply["gap"], GAP_LABELS)
                    for ref in (*reply["supporting"], *reply["conflicting"]):
                        self.assertTrue("alias" in ref or ref["study"] in labels, ref)
            for final in item["expected"].get("final", ()):
                self.assertIn(final["gap"], GAP_LABELS)
                self.assertIn(final["revision"], GAP_LABELS)
                for label, quote in final["decisive"]:
                    self.assertIn(label, labels)
                    self.assertIn(quote, fixtures._raw())
            for terms, by_source in item.get("pool_overlay", {}).items():
                self.assertIn(terms, self.data["pool"]["pages"])
                for names in by_source.values():
                    self.assertTrue(set(names) <= labels)

    def test_copies_share_an_identity_key_and_the_ambiguous_record_only_its_title(self):  # T02-6
        starting = {item["label"]: fixtures.starting_record(item) for item in self.data["starting"]["studies"]}

        def keys(record):
            return {("doi", doi_key(record.doi)) if record.doi else None,
                    ("arxiv", arxiv_key(record.arxiv_id)) if record.arxiv_id else None,
                    ("work", title_key(record.title), author_key(record))} - {None}

        for name, item in self.data["pool"]["copies"].items():
            copy = fixtures.copy_record(name)
            self.assertTrue(keys(copy) & keys(starting[item["of"]]), name)
            others = [label for label, record in starting.items() if label != item["of"] and keys(copy) & keys(record)]
            self.assertEqual(others, [], name)
        ambiguous = fixtures.pool_record("X")
        same_title = [label for label, record in starting.items() if title_key(record.title) == title_key(ambiguous.title)]
        self.assertEqual(same_title, ["F"])
        self.assertFalse(keys(ambiguous) & keys(starting["F"]))
        groups, _ = study_groups([ambiguous, starting["F"]])
        self.assertEqual(len(groups), 2)   # never merged

    def test_caps_scenario_offers_enough_new_eligible_studies(self):  # T02-7
        session = ResearchSession(id="s", idea="x", date_from=date(2020, 1, 1), language="en")
        request = DiscoveryRequest(session=session, job_id="j")
        bulk = fixtures.bulk_records()
        self.assertEqual(len({record.version_id for record in bulk}), 30)
        self.assertTrue(all(eligibility(record, request) is None for record in bulk))
        pool = [fixtures.pool_record(item["label"]) for item in self.data["pool"]["studies"]]
        self.assertTrue(all(eligibility(record, request) is None for record in pool))
        self.assertEqual(fixtures.scenario("S4-caps")["padding_attempts"] + 6, 25)

    def test_meta_states_policy_and_review_kind(self):  # T02-8
        meta = self.data["meta"]
        self.assertEqual((meta["id"], meta["status"], meta["synthetic"]), ("engine5-critic-v1", "frozen", True))
        self.assertIn("new dataset ID", meta["change_policy"])
        self.assertIn("Not an independent human review", meta["reviewer"])

    def test_file_is_frozen(self):  # T02-9
        digest = lf_sha256(fixtures.DATASET)
        self.assertEqual(digest, FROZEN_SHA256)
        readme = (fixtures.DATASET.parent / "README.md").read_text(encoding="utf-8")
        self.assertIn(digest, readme)


if __name__ == "__main__":
    unittest.main()
