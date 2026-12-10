"""A rebuildable SQLite FTS5 index with paper-local BM25 statistics."""

import json
import re
from sqlite3 import OperationalError
from time import monotonic
from unicodedata import normalize

from ..acquisition.repository import stable_key
from .contracts import IndexStatus
from .field_queries import terms
from .store import PassageIndex


def _table(status: IndexStatus) -> str:
    key = stable_key("fts5-porter-v1", status.session_id, status.job_id, status.study_id,
                     status.document_id, status.version_id, status.config_key)
    return f"passage_fts_{key}"


def _searchable(quote: str) -> str:
    return re.sub(r"(?<=\w)-\s*\n\s*(?=\w)", "", normalize("NFKC", quote))


class PaperLexicalIndex:
    def __init__(self, index: PassageIndex):
        self.index = index

    def prepare(self, status: IndexStatus, deadline: float) -> bool:
        """Publish all searchable text in one transaction, including on legacy databases."""
        if (monotonic() >= deadline or status.status != "indexed"
                or (status.session_id, status.job_id) != self.index.repository.scope
                or status != self.index.status(status.document_id)):
            return False
        table = _table(status)
        with self.index.repository.jobs.connect() as db:
            if db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone():
                return True
        passages = self.index.passages(status.document_id)
        if len(passages) != status.passage_count or monotonic() >= deadline:
            return False
        try:
            with self.index.repository.jobs.connect() as db, db:
                db.execute(f"PRAGMA busy_timeout = {max(0, int((deadline - monotonic()) * 1000))}")
                db.set_progress_handler(lambda: monotonic() >= deadline, 1000)
                db.execute("BEGIN IMMEDIATE")
                # The identifier contains only a fixed prefix and a hexadecimal digest.
                # Recheck under the write lock so a retry cannot create duplicate rows.
                if not db.execute("SELECT 1 FROM sqlite_schema WHERE type='table' AND name=?", (table,)).fetchone():
                    db.execute(f"CREATE VIRTUAL TABLE {table} USING fts5("
                               "passage_id UNINDEXED, text, tokenize='porter unicode61')")
                    db.executemany(f"INSERT INTO {table} VALUES (?, ?)",
                                   ((p.id, _searchable(p.quote)) for p in passages))
                    if monotonic() >= deadline:
                        raise OperationalError("lexical build deadline")
        except OperationalError:
            return False
        return True

    def rank(self, status: IndexStatus, query: str, limit: int, excluded: tuple[str, ...],
             deadline: float) -> tuple[str, ...]:
        words = tuple(dict.fromkeys(terms(query)))[:24]
        if (not words or monotonic() >= deadline or status.config_key != self.index.config.key
                or (status.session_id, status.job_id) != self.index.repository.scope
                or status != self.index.status(status.document_id)):
            return ()
        match = " OR ".join(f'"{word}"' for word in words)
        table = _table(status)
        # JSON avoids variable-count limits when a long bibliography is excluded.
        with self.index.repository.jobs.connect() as db:
            db.set_progress_handler(lambda: monotonic() >= deadline, 1000)
            rows = db.execute(f"""SELECT passage_id FROM {table}
                WHERE {table} MATCH ? AND passage_id NOT IN (SELECT value FROM json_each(?))
                ORDER BY bm25({table}), passage_id LIMIT ?""", (match, json.dumps(excluded), limit))
            return tuple(row[0] for row in rows)
