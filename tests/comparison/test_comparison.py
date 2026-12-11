"""RC-T06: build, replay, new evidence, rollback, abort-on-violation, worker lock and CLI (final plan §7.7, §7.8)."""

import contextlib
from copy import deepcopy
from hashlib import sha256
import io
import json
from pathlib import Path
import sqlite3
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

from research_gap.comparison import __main__ as cli
from research_gap.comparison.aliases import ALIAS_TABLE_V1, AliasTable
from research_gap.comparison.engine import ComparisonEngine
from research_gap.comparison.engine2_adapter import load_comparison_input
from research_gap.comparison.invariants import ComparisonInvariantError
from research_gap.comparison.repository import ComparisonRepository
from research_gap.jobs.worker import WorkerBusy, worker_slot

from .seed import add_on_demand_result, load_dataset, scenario, seed_scenario

COMPARISON_TABLES = ("comparison_snapshots", "comparison_rows", "comparison_edges", "comparison_aliases",
                     "comparison_conflicts", "comparison_attempts")


def digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


def table_counts(path: Path) -> dict:
    with contextlib.closing(sqlite3.connect(path)) as db:
        present = {row[0] for row in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
        return {table: db.execute(f"SELECT COUNT(*) FROM {table}").fetchone()[0]
                for table in COMPARISON_TABLES if table in present}


class EngineTestCase(unittest.TestCase):
    def setUp(self):
        directory = TemporaryDirectory(ignore_cleanup_errors=True)
        self.addCleanup(directory.cleanup)
        self.job = seed_scenario(Path(directory.name) / "jobs.sqlite", scenario("sc13-different-conditions"))
        self.repo = self.job.repository()


class BuildTests(EngineTestCase):
    def test_build_commits_the_assembled_snapshot(self):
        engine = ComparisonEngine()
        snapshot = engine.build(self.repo, self.job.corpus_id, self.job.index_config_key)
        data = load_comparison_input(self.repo, corpus_id=self.job.corpus_id,
                                     index_config_key=self.job.index_config_key)
        self.assertEqual(snapshot.sequence, 1)
        self.assertEqual(snapshot.model_copy(update={"sequence": None}), engine.assemble(data))
        self.assertEqual(ComparisonRepository(self.repo).latest(self.job.corpus_id), snapshot)
        counts = table_counts(self.job.database)
        self.assertEqual((counts["comparison_snapshots"], counts["comparison_rows"], counts["comparison_edges"],
                          counts["comparison_attempts"]),
                         (1, len(snapshot.matrix.rows), len(snapshot.edges), 0))

    def test_replay_returns_the_stored_snapshot_with_zero_writes(self):
        first = ComparisonEngine().build(self.repo, self.job.corpus_id, self.job.index_config_key)
        before = digest(self.job.database)
        second = ComparisonEngine().build(self.repo, self.job.corpus_id, self.job.index_config_key)
        self.assertEqual(second, first)
        self.assertEqual(digest(self.job.database), before)
        self.assertEqual(len(ComparisonRepository(self.repo).history(self.job.corpus_id)), 1)

    def test_changed_configuration_is_a_new_snapshot_and_keeps_the_old_one(self):
        first = ComparisonEngine().build(self.repo, self.job.corpus_id, self.job.index_config_key)
        changed = ComparisonEngine(table=AliasTable(ALIAS_TABLE_V1[1:]))
        self.assertNotEqual(changed.config_digest, ComparisonEngine().config_digest)
        second = changed.build(self.repo, self.job.corpus_id, self.job.index_config_key)
        self.assertNotEqual(second.snapshot_id, first.snapshot_id)
        self.assertEqual(second.sequence, 2)
        store = ComparisonRepository(self.repo)
        self.assertEqual(store.get(first.snapshot_id), first)
        self.assertEqual(store.latest(self.job.corpus_id), second)

    def test_failure_mid_commit_rolls_back_every_table(self):
        from research_gap.comparison import repository

        real = repository.canonical_json

        def fail_on_edges(value):
            if isinstance(value, list):  # edge evidence IDs: snapshot and row inserts already ran
                raise RuntimeError("injected failure mid-commit")
            return real(value)

        ComparisonRepository(self.repo)
        with patch.object(repository, "canonical_json", fail_on_edges):
            with self.assertRaisesRegex(RuntimeError, "mid-commit"):
                ComparisonEngine().build(self.repo, self.job.corpus_id, self.job.index_config_key)
        self.assertEqual(set(table_counts(self.job.database).values()), {0})
        snapshot = ComparisonEngine().build(self.repo, self.job.corpus_id, self.job.index_config_key)
        self.assertEqual(snapshot.sequence, 1)

    def test_invariant_violation_aborts_before_any_write(self):
        ComparisonRepository(self.repo)  # create the tables, so only snapshot rows could change
        before = digest(self.job.database)
        with patch("research_gap.comparison.engine.validate",
                   side_effect=ComparisonInvariantError(["INV-05:support_counts_differ"])):
            with self.assertRaises(ComparisonInvariantError):
                ComparisonEngine().build(self.repo, self.job.corpus_id, self.job.index_config_key)
        self.assertEqual(digest(self.job.database), before)
        self.assertEqual(table_counts(self.job.database)["comparison_snapshots"], 0)

    def test_real_violation_from_a_corrupted_builder_is_caught(self):
        from research_gap.comparison import graph

        def corrupt(data, labels=()):
            built = graph.build_graph(data, labels)
            return graph.GraphBuild(built.nodes, built.edges, built.support_counts[1:], built.diagnostics)

        with patch("research_gap.comparison.engine.build_graph", corrupt):
            with self.assertRaisesRegex(ComparisonInvariantError, "INV-05"):
                ComparisonEngine().build(self.repo, self.job.corpus_id, self.job.index_config_key)
        self.assertEqual(table_counts(self.job.database)["comparison_snapshots"], 0)

    def test_an_active_worker_blocks_the_build(self):
        with worker_slot(self.job.jobs.path):
            with self.assertRaises(WorkerBusy):
                ComparisonEngine().build(self.repo, self.job.corpus_id, self.job.index_config_key)
        self.assertEqual(table_counts(self.job.database).get("comparison_snapshots", 0), 0)

    def test_unknown_corpus_is_rejected(self):
        with self.assertRaises(ValueError):
            ComparisonEngine().build(self.repo, "no-such-corpus", self.job.index_config_key)

    def test_only_the_disabled_normalizer_is_accepted(self):
        class Other:
            identity = "model:x"

        with self.assertRaises(ValueError):
            ComparisonEngine(normalizer=Other())


class NewEvidenceTests(unittest.TestCase):
    def test_a_new_on_demand_result_gives_a_new_sequence_and_keeps_the_old_snapshot(self):
        spec = deepcopy(scenario("sc08-on-demand-results"))
        study = spec["studies"][0]
        later = next(item for item in study["on_demand"] if item["request_id"] == "sc08-od-verified")
        study["on_demand"] = [item for item in study["on_demand"] if item is not later]
        with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            job = seed_scenario(Path(directory) / "jobs.sqlite", spec)
            first = ComparisonEngine().build(job.repository(), job.corpus_id, job.index_config_key)
            self.assertFalse(first.matrix.rows[0].cells["findings"].claims)
            add_on_demand_result(job, study, later)
            second = ComparisonEngine().build(job.repository(), job.corpus_id, job.index_config_key)
            self.assertEqual((second.sequence, second.corpus_id), (2, first.corpus_id))
            self.assertNotEqual(second.input_digest, first.input_digest)
            self.assertEqual([item.value for item in second.matrix.rows[0].cells["findings"].claims],
                             [later["claim"]])
            store = ComparisonRepository(job.repository())
            self.assertEqual(store.get(first.snapshot_id), first)
            self.assertEqual([item.sequence for item in store.history(job.corpus_id)], [1, 2])


class SeededRoundTripTests(unittest.TestCase):
    def test_every_seeded_scenario_builds_and_replays(self):
        with TemporaryDirectory(ignore_cleanup_errors=True) as directory:
            built = 0
            for spec in load_dataset("engine3-scenarios-v1")["scenarios"]:
                if "engine2_seed" not in spec["loaders"]:
                    continue
                with self.subTest(scenario=spec["id"]):
                    job = seed_scenario(Path(directory) / f"{spec['id']}.sqlite", spec)
                    first = ComparisonEngine().build(job.repository(), job.corpus_id, job.index_config_key)
                    before = digest(job.database)
                    self.assertEqual(ComparisonEngine().build(job.repository(), job.corpus_id,
                                                              job.index_config_key), first)
                    self.assertEqual(digest(job.database), before)
                    built += 1
            self.assertEqual(built, 14)


class CliTests(EngineTestCase):
    def run_cli(self, *args):
        scope = ["--database", str(self.job.database), "--session-id", self.job.ids.session_id,
                 "--job-id", self.job.ids.job_id]
        out, err = io.StringIO(), io.StringIO()
        with patch.object(cli, "locked_index_config_key", return_value=self.job.index_config_key), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = cli.main([args[0], *scope, *args[1:]])
            except SystemExit as error:
                code = error.code
        return code, out.getvalue(), err.getvalue()

    def test_list_corpora_is_read_only(self):
        before = digest(self.job.database)
        code, out, _ = self.run_cli("list-corpora")
        self.assertEqual(code, 0)
        corpora = json.loads(out)
        self.assertIn({"corpus_id": self.job.corpus_id, "documents": 2}, corpora)
        self.assertEqual(digest(self.job.database), before)

    def test_build_then_replay_then_show(self):
        code, out, _ = self.run_cli("build", "--corpus-id", self.job.corpus_id)
        first = json.loads(out)
        self.assertEqual((code, first["replayed"], first["sequence"], first["model_calls"]), (0, False, 1, 0))
        self.assertNotIn("quote", out)
        code, out, _ = self.run_cli("build", "--corpus-id", self.job.corpus_id)
        self.assertEqual((code, json.loads(out)["replayed"], json.loads(out)["snapshot_id"]),
                         (0, True, first["snapshot_id"]))
        before = digest(self.job.database)
        code, out, _ = self.run_cli("show", "--corpus-id", self.job.corpus_id)
        self.assertEqual((code, json.loads(out)["snapshot_id"]), (0, first["snapshot_id"]))
        code, out, _ = self.run_cli("show", "--corpus-id", self.job.corpus_id, "--snapshot-id", first["snapshot_id"])
        self.assertEqual(json.loads(out)["snapshot_id"], first["snapshot_id"])
        self.assertEqual(digest(self.job.database), before)

    def test_show_before_any_build_creates_nothing(self):
        before = digest(self.job.database)
        code, _, err = self.run_cli("show", "--corpus-id", self.job.corpus_id)
        self.assertEqual((code, json.loads(err)["error"]), (1, "snapshot_not_found"))
        self.assertEqual(digest(self.job.database), before)
        self.assertNotIn("comparison_snapshots", table_counts(self.job.database))

    def test_corpus_id_is_required_and_the_database_must_exist(self):
        for command in ("build", "show"):
            with self.subTest(command=command):
                self.assertEqual(self.run_cli(command)[0], 2)
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), self.assertRaises(SystemExit):
            cli.main(["list-corpora", "--database", str(self.job.database.with_name("missing.sqlite")),
                      "--session-id", "s", "--job-id", "j"])
        self.assertFalse(self.job.database.with_name("missing.sqlite").exists())


if __name__ == "__main__":
    unittest.main()
