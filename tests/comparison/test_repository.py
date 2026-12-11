"""Engine 3 snapshot storage: additive migration, immutability, replay and scope."""

from hashlib import sha256
import json
from pathlib import Path
import re
import shutil
import sqlite3
from tempfile import TemporaryDirectory
from unittest import TestCase

from research_gap.acquisition.repository import AcquisitionRepository
from research_gap.comparison import repository as comparison_repository
from research_gap.comparison.repository import (SCHEMA, ComparisonIntegrityError, ComparisonRepository,
                                                snapshot_payload)
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository
from research_gap.rag.store import SCHEMA as RAG_SCHEMA
from research_gap.understanding.strategy_store import SCHEMA as STRATEGY_SCHEMA
from test_rag import stored_document

from .builders import edge, factual_cell, row, snapshot

COMPARISON_TABLES = {"comparison_snapshots", "comparison_rows", "comparison_edges", "comparison_aliases",
                     "comparison_conflicts", "comparison_attempts"}


def tables(path: Path) -> dict[str, list[tuple]]:
    """Every table's full contents, in a stable order, for before/after comparison."""
    with sqlite3.connect(path) as db:
        names = [r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table' ORDER BY name")]
        return {name: sorted(map(tuple, db.execute(f'SELECT * FROM "{name}"').fetchall()), key=repr)
                for name in names}


def file_hash(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


class RepositoryTests(TestCase):
    def setUp(self):
        self.folder = Path(self.enterContext(TemporaryDirectory(ignore_cleanup_errors=True)))
        self.jobs = JobRepository(self.folder / "jobs.sqlite")
        self.jobs.initialize()
        self.ids = self.jobs.submit(SubmitResearch(idea="edge latency"))
        self.acquisition = AcquisitionRepository(self.jobs, self.ids)
        stored_document(self.acquisition, "study-a", version="study-a-v1", pages=("Latency was 12 ms.",))
        self.corpus_id = self.corpus()
        self.repo = ComparisonRepository(self.acquisition)

    def corpus(self) -> str:
        with self.jobs.connect() as db:
            return db.execute("""SELECT corpus_id FROM corpus_snapshots WHERE session_id=? AND job_id=?
                                 ORDER BY rowid DESC LIMIT 1""", (self.ids.session_id, self.ids.job_id)).fetchone()[0]

    def draft(self, **overrides):
        values = dict(session=self.ids.session_id, job=self.ids.job_id, corpus=self.corpus_id)
        return snapshot(**(values | overrides))

    def test_fresh_database_gets_all_tables_and_immutability_triggers(self):
        with self.jobs.connect() as db:
            names = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            triggers = {r[0] for r in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'")}
        self.assertLessEqual(COMPARISON_TABLES, names)
        self.assertEqual(len([name for name in triggers if name.startswith("comparison_")]), 10)
        before = tables(self.jobs.path)
        ComparisonRepository(self.acquisition)
        self.assertEqual(tables(self.jobs.path), before, "re-running the migration must change nothing")

    def test_migration_on_existing_engine2_schema_copy_preserves_existing_data(self):
        with self.jobs.connect() as db:
            db.executescript(STRATEGY_SCHEMA + RAG_SCHEMA)
            for table in COMPARISON_TABLES:
                db.execute(f"DROP TABLE IF EXISTS {table}")
            for name, in db.execute("SELECT name FROM sqlite_master WHERE type='trigger'").fetchall():
                db.execute(f"DROP TRIGGER {name}")
        stored_document(self.acquisition, "study-b", version="study-b-v1", abstract="Throughput was measured.")
        original = self.folder / "existing.sqlite"
        shutil.copy2(self.jobs.path, original)
        copy = self.folder / "existing-copy.sqlite"
        shutil.copy2(original, copy)
        original_hash, before = file_hash(original), tables(copy)
        self.assertTrue({"engine2_strategy_profiles", "passages", "source_documents"} <= set(before))
        self.assertFalse(COMPARISON_TABLES & set(before))

        jobs = JobRepository(copy)
        migrated = ComparisonRepository(AcquisitionRepository(jobs, self.ids))
        after = tables(copy)
        self.assertEqual({name: after[name] for name in before}, before, "existing rows must be untouched")
        self.assertEqual(set(after) - set(before), COMPARISON_TABLES)
        self.assertEqual(file_hash(original), original_hash)
        with jobs.connect() as db:
            corpus = db.execute("SELECT corpus_id FROM corpus_snapshots ORDER BY rowid DESC LIMIT 1").fetchone()[0]
        stored = migrated.commit(self.draft(corpus=corpus))
        self.assertEqual(stored.sequence, 1)

    def test_commit_stores_canonical_payload_and_projections(self):
        target = self.draft(rows=(row("study-a", cells={"metrics": factual_cell("study-a")}),),
                            edges=(edge("study-a", corpus=self.corpus_id),))
        stored = self.repo.commit(target)
        self.assertEqual(stored.sequence, 1)
        self.assertEqual(stored.model_copy(update={"sequence": None}), target)
        with self.jobs.connect() as db:
            record = db.execute("SELECT * FROM comparison_snapshots").fetchone()
            self.assertEqual(record["payload"], snapshot_payload(stored))
            self.assertEqual(record["payload_sha256"], sha256(record["payload"].encode()).hexdigest())
            self.assertNotIn("created_at", json.loads(record["payload"]))
            self.assertEqual(db.execute("SELECT count(*) FROM comparison_rows").fetchone()[0], 1)
            evidence = db.execute("SELECT evidence_ids FROM comparison_edges").fetchone()[0]
            self.assertEqual(json.loads(evidence), ["ev-a"])
        self.assertEqual(self.repo.get(stored.snapshot_id), stored)

    def test_duplicate_snapshot_is_a_no_op_returning_the_stored_copy(self):
        first = self.repo.commit(self.draft())
        before, before_hash = tables(self.jobs.path), file_hash(self.jobs.path)
        again = self.repo.commit(self.draft())
        self.assertEqual(again, first)
        self.assertEqual(tables(self.jobs.path), before)
        self.assertEqual(file_hash(self.jobs.path), before_hash)

    def test_sequence_increments_per_corpus_and_history_is_ordered(self):
        first = self.repo.commit(self.draft(input_digest="input-1"))
        second = self.repo.commit(self.draft(input_digest="input-2"))
        third = self.repo.commit(self.draft(config_digest="config-2"))
        self.assertEqual([first.sequence, second.sequence, third.sequence], [1, 2, 3])
        self.assertEqual([item.snapshot_id for item in self.repo.history(self.corpus_id)],
                         [first.snapshot_id, second.snapshot_id, third.snapshot_id])
        self.assertEqual(self.repo.latest(self.corpus_id), third)
        self.assertEqual(self.repo.get(first.snapshot_id), first, "earlier snapshots stay readable and unchanged")

    def test_unknown_corpus_is_rejected_by_foreign_key(self):
        with self.assertRaises(sqlite3.IntegrityError):
            self.repo.commit(self.draft(corpus="not-a-corpus"))
        self.assertEqual(self.repo.history("not-a-corpus"), ())

    def test_committed_rows_cannot_be_updated_or_deleted(self):
        stored = self.repo.commit(self.draft(rows=(row("study-a"),), edges=(edge("study-a", corpus=self.corpus_id),)))
        statements = ("UPDATE comparison_snapshots SET payload='{}'",
                      "DELETE FROM comparison_snapshots",
                      "UPDATE comparison_rows SET payload='{}'",
                      "DELETE FROM comparison_edges",
                      "UPDATE comparison_edges SET polarity='supported'")
        for statement in statements:
            with self.subTest(statement=statement), self.assertRaisesRegex(sqlite3.IntegrityError, "immutable"):
                with self.jobs.write() as db:
                    db.execute(statement)
        self.assertEqual(self.repo.get(stored.snapshot_id), stored)

    def test_repository_source_never_issues_update_delete_or_replace(self):
        # The schema's triggers mention UPDATE and DELETE only to forbid them; check the code after it.
        source = Path(comparison_repository.__file__).read_text(encoding="utf-8")
        code = source.split("class ComparisonIntegrityError", 1)[1]
        # SQL in this code base is upper case; Python's model_copy(update=...) is not SQL.
        self.assertEqual(re.findall(r"\b(?:UPDATE|DELETE|REPLACE|INSERT\s+OR|UPSERT|ON\s+CONFLICT)\b", code), [])

    def test_edge_evidence_and_polarity_are_checked_by_the_database(self):
        stored = self.repo.commit(self.draft())
        for evidence, polarity in (("[]", "supported"), ('["e"]', "unreported"), ("not json", "supported")):
            with self.subTest(evidence=evidence, polarity=polarity), self.assertRaises(sqlite3.IntegrityError):
                with self.jobs.write() as db:
                    db.execute("INSERT INTO comparison_edges VALUES (?, 'x', 'MEASURES', 's', 't', 's', 'v', 'c', ?, ?)",
                               (stored.snapshot_id, polarity, evidence))

    def test_reads_and_writes_are_scoped_to_session_and_job(self):
        stored = self.repo.commit(self.draft())
        other_ids = self.jobs.submit(SubmitResearch(idea="another session"))
        other = ComparisonRepository(AcquisitionRepository(self.jobs, other_ids))
        self.assertIsNone(other.get(stored.snapshot_id))
        self.assertIsNone(other.latest(self.corpus_id))
        self.assertEqual(other.history(self.corpus_id), ())
        with self.assertRaisesRegex(ValueError, "scope"):
            other.commit(self.draft())

    def test_commit_requires_a_draft(self):
        with self.assertRaisesRegex(ValueError, "draft"):
            self.repo.commit(self.draft(sequence=4))

    def test_tampered_payload_is_detected_on_read(self):
        stored = self.repo.commit(self.draft())
        with self.jobs.connect() as db:
            db.execute("DROP TRIGGER comparison_snapshots_no_update")
            db.execute("UPDATE comparison_snapshots SET payload = replace(payload, 'Title', 'Tampered')")
        with self.assertRaises(ComparisonIntegrityError):
            self.repo.get(stored.snapshot_id)

    def test_schema_is_additive_only(self):
        self.assertNotRegex(SCHEMA.upper(), r"\b(DROP|ALTER)\b")
        self.assertEqual(SCHEMA.upper().count("CREATE TABLE IF NOT EXISTS"), len(COMPARISON_TABLES))
        self.assertEqual(SCHEMA.upper().count("CREATE TABLE"), len(COMPARISON_TABLES))
