"""`ComparisonEngine`: read Engine 2, build and validate one snapshot, commit it once (final plan §7.7).

1. Take the worker slot, so no Engine 1/2 writer runs while Engine 3 reads.
2. Load the input (read-only) and compute `config_digest` and `snapshot_id`.
3. Replay: an existing snapshot is returned as stored, with zero writes and zero model calls.
4. Otherwise build the matrix, graph, counts and conflicts, run every invariant, and commit in one
   transaction. Any violation aborts before anything is written.
"""

from ..acquisition.repository import AcquisitionRepository, stable_key
from ..jobs.worker import worker_slot
from .aliases import ALIAS_TABLE, AliasTable
from .claim_gate import GATE_REVISION, handoff_discrepancies
from .conflicts import CONFLICT_REVISION, detect_conflicts
from .contracts import ComparisonInput, ComparisonSnapshot, snapshot_key
from .engine2_adapter import load_comparison_input
from .graph import GRAPH_REVISION, build_graph, label_claims
from .invariants import validate
from .matrix import MATRIX_REVISION, build_matrix, unknown_summary
from .normalizer import NORMALIZER_REVISION, DisabledNormalizer, LabelNormalizer
from .repository import ComparisonRepository

COMPARISON_REVISION = "comparison-v2"


def config_digest(table: AliasTable, normalizer: LabelNormalizer) -> str:
    """Every rule revision, the alias table and the normalizer: changing any gives a new snapshot."""
    return stable_key(COMPARISON_REVISION, GATE_REVISION, NORMALIZER_REVISION, MATRIX_REVISION, GRAPH_REVISION,
                      CONFLICT_REVISION, table.digest, normalizer.identity)


class ComparisonEngine:
    def __init__(self, *, table: AliasTable = ALIAS_TABLE, normalizer: LabelNormalizer | None = None):
        self.table = table
        self.normalizer = normalizer or DisabledNormalizer()
        if self.normalizer.identity != "disabled":
            raise ValueError("v1 runs only with the disabled normalizer")

    @property
    def config_digest(self) -> str:
        return config_digest(self.table, self.normalizer)

    def assemble(self, data: ComparisonInput) -> ComparisonSnapshot:
        """Build and validate a draft snapshot from an input. Pure: no reads, writes or calls."""
        labels = label_claims(data, self.table)
        matrix = build_matrix(data, labels.labels)
        graph = build_graph(data, labels.labels)
        digest = self.config_digest
        snapshot = ComparisonSnapshot(
            snapshot_id=snapshot_key(data.session_id, data.job_id, data.corpus_id, data.input_digest, digest),
            session_id=data.session_id, job_id=data.job_id, corpus_id=data.corpus_id,
            input_digest=data.input_digest, config_digest=digest, index_config_key=data.index_config_key,
            matrix=matrix, labels=labels.labels, nodes=graph.nodes, edges=graph.edges,
            support_counts=graph.support_counts, conflicts=detect_conflicts(data, matrix, labels.labels),
            unknown_summary=unknown_summary(data, matrix), normalizer_identity=self.normalizer.identity,
            diagnostics=tuple(sorted({*data.diagnostics, *labels.diagnostics, *graph.diagnostics})),
            handoff_discrepancies=tuple(item for study in data.studies for item in handoff_discrepancies(study)),
            handoffs=tuple(sorted((version.handoff for study in data.studies for version in study.versions
                                   if version.handoff is not None),
                                  key=lambda item: (item.study_id, item.version_id))))
        validate(snapshot, data, self.table)
        return snapshot

    def build(self, repo: AcquisitionRepository, corpus_id: str, index_config_key: str) -> ComparisonSnapshot:
        """Return the committed snapshot for this corpus, its Engine 2 input and this configuration."""
        return self.run(repo, corpus_id, index_config_key)[0]

    def run(self, repo: AcquisitionRepository, corpus_id: str,
            index_config_key: str) -> tuple[ComparisonSnapshot, bool]:
        """`build`, also reporting whether the snapshot was replayed (already stored, nothing written)."""
        with worker_slot(repo.jobs.path):
            data = load_comparison_input(repo, corpus_id=corpus_id, index_config_key=index_config_key)
            store = ComparisonRepository(repo)
            identity = snapshot_key(data.session_id, data.job_id, data.corpus_id, data.input_digest,
                                    self.config_digest)
            stored = store.get(identity)
            if stored is not None:
                return stored, True
            committed = store.commit(self.assemble(data))
            # A concurrent build that committed first is returned by `commit` with its own sequence.
            return committed, False
