"""Immutable SQLite storage for Engine 3 comparison snapshots (decision D).

Tables are additive and created with CREATE TABLE IF NOT EXISTS. Rows are only ever inserted:
triggers abort any UPDATE or DELETE, so a committed snapshot cannot change after the fact.
"""

from hashlib import sha256
import json
import sqlite3
from time import time

from ..acquisition.repository import AcquisitionRepository
from ..contracts import Contract, Text
from .contracts import ComparisonSnapshot, snapshot_key

_TABLES = ("comparison_snapshots", "comparison_rows", "comparison_edges",
           "comparison_aliases", "comparison_conflicts")

SCHEMA = """
CREATE TABLE IF NOT EXISTS comparison_snapshots (
    snapshot_id TEXT PRIMARY KEY,
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    corpus_id TEXT NOT NULL,
    input_digest TEXT NOT NULL,
    config_digest TEXT NOT NULL,
    sequence INTEGER NOT NULL CHECK (sequence >= 1),
    payload TEXT NOT NULL,
    payload_sha256 TEXT NOT NULL,
    created_at REAL NOT NULL,
    UNIQUE (session_id, job_id, corpus_id, input_digest, config_digest),
    UNIQUE (session_id, job_id, corpus_id, sequence),
    FOREIGN KEY (session_id, job_id, corpus_id) REFERENCES corpus_snapshots(session_id, job_id, corpus_id)
);
CREATE TABLE IF NOT EXISTS comparison_rows (
    snapshot_id TEXT NOT NULL REFERENCES comparison_snapshots(snapshot_id),
    study_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, study_id)
);
CREATE TABLE IF NOT EXISTS comparison_edges (
    snapshot_id TEXT NOT NULL REFERENCES comparison_snapshots(snapshot_id),
    edge_id TEXT NOT NULL,
    relation TEXT NOT NULL,
    source_id TEXT NOT NULL,
    target_id TEXT NOT NULL,
    study_id TEXT NOT NULL,
    version_id TEXT NOT NULL,
    claim_id TEXT NOT NULL,
    polarity TEXT NOT NULL CHECK (polarity IN ('supported', 'explicit_negative')),
    evidence_ids TEXT NOT NULL CHECK (
        CASE WHEN json_valid(evidence_ids) THEN json_array_length(evidence_ids) > 0 ELSE 0 END),
    PRIMARY KEY (snapshot_id, edge_id)
);
CREATE TABLE IF NOT EXISTS comparison_aliases (
    snapshot_id TEXT NOT NULL REFERENCES comparison_snapshots(snapshot_id),
    label_id TEXT NOT NULL,
    payload TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, label_id)
);
CREATE TABLE IF NOT EXISTS comparison_conflicts (
    snapshot_id TEXT NOT NULL REFERENCES comparison_snapshots(snapshot_id),
    conflict_id TEXT NOT NULL,
    kind TEXT NOT NULL CHECK (kind IN ('coverage_contrast', 'finding_polarity_opposition')),
    payload TEXT NOT NULL,
    PRIMARY KEY (snapshot_id, conflict_id)
);
-- Reserved for a future, separately approved model normalizer. Unused in v1.
CREATE TABLE IF NOT EXISTS comparison_attempts (
    id INTEGER PRIMARY KEY,
    session_id TEXT NOT NULL,
    job_id TEXT NOT NULL,
    snapshot_key TEXT NOT NULL,
    operation_id TEXT NOT NULL,
    input_reserved INTEGER NOT NULL,
    output_reserved INTEGER NOT NULL,
    status TEXT NOT NULL CHECK (status IN ('pending', 'unresolved', 'settled', 'failed')),
    reply TEXT,
    elapsed REAL
);
""" + "".join(f"""
CREATE TRIGGER IF NOT EXISTS {table}_no_update BEFORE UPDATE ON {table}
BEGIN SELECT RAISE(ABORT, 'comparison snapshots are immutable'); END;
CREATE TRIGGER IF NOT EXISTS {table}_no_delete BEFORE DELETE ON {table}
BEGIN SELECT RAISE(ABORT, 'comparison snapshots are immutable'); END;
""" for table in _TABLES)


class ComparisonIntegrityError(RuntimeError):
    """A stored snapshot no longer matches its recorded hash or identity."""


class SnapshotRecord(Contract):
    snapshot_id: Text
    sequence: int
    input_digest: Text
    config_digest: Text
    payload_sha256: Text
    created_at: float


def canonical_json(value) -> str:
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=False)


def snapshot_payload(snapshot: ComparisonSnapshot) -> str:
    return canonical_json(snapshot.model_dump(mode="json"))


class ComparisonRepository:
    """Snapshot storage scoped to one session and job.

    Built from an AcquisitionRepository so that `corpus_snapshots` exists before the comparison
    tables reference it.
    """

    def __init__(self, repo: AcquisitionRepository):
        self.jobs = repo.jobs
        self.ids = repo.ids
        with self.jobs.connect() as db:
            db.executescript(SCHEMA)

    @property
    def scope(self) -> tuple[str, str]:
        return self.ids.session_id, self.ids.job_id

    def commit(self, snapshot: ComparisonSnapshot) -> ComparisonSnapshot:
        """Insert a draft snapshot and return it as stored.

        An existing snapshot with the same identifier is returned unchanged, with no writes.
        """
        if (snapshot.session_id, snapshot.job_id) != self.scope:
            raise ValueError("snapshot scope does not match the repository")
        if snapshot.sequence is not None:
            raise ValueError("the repository assigns the sequence; commit a draft snapshot")
        try:
            with self.jobs.write() as db:
                stored = self._get(db, snapshot.snapshot_id)
                if stored is not None:
                    return stored
                sequence = db.execute("""SELECT COALESCE(MAX(sequence), 0) + 1 FROM comparison_snapshots
                                         WHERE session_id=? AND job_id=? AND corpus_id=?""",
                                      (*self.scope, snapshot.corpus_id)).fetchone()[0]
                final = snapshot.model_copy(update={"sequence": sequence})
                payload = snapshot_payload(final)
                db.execute("INSERT INTO comparison_snapshots VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                           (final.snapshot_id, *self.scope, final.corpus_id, final.input_digest,
                            final.config_digest, sequence, payload, sha256(payload.encode()).hexdigest(), time()))
                db.executemany("INSERT INTO comparison_rows VALUES (?, ?, ?)",
                               [(final.snapshot_id, row.study_id, canonical_json(row.model_dump(mode="json")))
                                for row in final.matrix.rows])
                db.executemany("INSERT INTO comparison_edges VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?)",
                               [(final.snapshot_id, edge.edge_id, edge.relation, edge.source_id, edge.target_id,
                                 edge.study_id, edge.version_id, edge.claim_id, edge.polarity,
                                 canonical_json(list(edge.evidence_ids))) for edge in final.edges])
                db.executemany("INSERT INTO comparison_aliases VALUES (?, ?, ?)",
                               [(final.snapshot_id, label.label_id, canonical_json(label.model_dump(mode="json")))
                                for label in final.labels])
                db.executemany("INSERT INTO comparison_conflicts VALUES (?, ?, ?, ?)",
                               [(final.snapshot_id, pair.conflict_id, pair.kind,
                                 canonical_json(pair.model_dump(mode="json"))) for pair in final.conflicts])
                return final
        except sqlite3.IntegrityError:
            # Another build committed the same snapshot first; return its stored copy.
            stored = self.get(snapshot.snapshot_id)
            if stored is None:
                raise
            return stored

    def get(self, snapshot_id: str) -> ComparisonSnapshot | None:
        with self.jobs.connect() as db:
            return self._get(db, snapshot_id)

    def latest(self, corpus_id: str) -> ComparisonSnapshot | None:
        with self.jobs.connect() as db:
            row = db.execute("""SELECT snapshot_id FROM comparison_snapshots
                                WHERE session_id=? AND job_id=? AND corpus_id=?
                                ORDER BY sequence DESC LIMIT 1""", (*self.scope, corpus_id)).fetchone()
            return self._get(db, row["snapshot_id"]) if row else None

    def history(self, corpus_id: str) -> tuple[SnapshotRecord, ...]:
        with self.jobs.connect() as db:
            rows = db.execute("""SELECT snapshot_id, sequence, input_digest, config_digest, payload_sha256, created_at
                                 FROM comparison_snapshots WHERE session_id=? AND job_id=? AND corpus_id=?
                                 ORDER BY sequence""", (*self.scope, corpus_id)).fetchall()
        return tuple(SnapshotRecord(**dict(row)) for row in rows)

    def _get(self, db: sqlite3.Connection, snapshot_id: str) -> ComparisonSnapshot | None:
        row = db.execute("""SELECT * FROM comparison_snapshots
                            WHERE snapshot_id=? AND session_id=? AND job_id=?""",
                         (snapshot_id, *self.scope)).fetchone()
        if row is None:
            return None
        if sha256(row["payload"].encode()).hexdigest() != row["payload_sha256"]:
            raise ComparisonIntegrityError(f"snapshot payload hash mismatch: {snapshot_id}")
        snapshot = ComparisonSnapshot.model_validate_json(row["payload"])
        if (snapshot.snapshot_id, snapshot.corpus_id, snapshot.sequence) != (
                row["snapshot_id"], row["corpus_id"], row["sequence"]):
            raise ComparisonIntegrityError(f"snapshot payload does not match its row: {snapshot_id}")
        if snapshot.snapshot_id != snapshot_key(*self.scope, row["corpus_id"], row["input_digest"],
                                                row["config_digest"]):
            raise ComparisonIntegrityError(f"snapshot identity mismatch: {snapshot_id}")
        return snapshot
