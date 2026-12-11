"""Pre-commit invariants (final plan §9.1). Run on every snapshot before it is committed.

Each check is a deliberately simple re-derivation from the input, written independently of the
builders it guards, so a builder defect cannot hide itself. Any violation aborts the commit.
"""

from collections import defaultdict

from ..understanding.contracts import FIELDS
from .aliases import AliasTable
from .contracts import ABSTRACT_STATUS, FACTUAL_STATUSES, ComparisonInput, ComparisonSnapshot, abstract_claim_id
from .normalizer import anchored_labels, canonical_key, number_tokens


class ComparisonInvariantError(RuntimeError):
    def __init__(self, violations: list[str]):
        super().__init__("; ".join(violations))
        self.violations = tuple(violations)


def violations(snapshot: ComparisonSnapshot, data: ComparisonInput, table: AliasTable) -> list[str]:
    found = []
    claims = {item.claim_id: item for study in data.studies for item in study.claims}
    verified = {key for key, item in claims.items() if item.tier == "verified"}
    corpus = set(data.document_ids)
    factual = {(row.study_id, item.claim_id): cell for row in snapshot.matrix.rows for cell in row.cells.values()
               for item in cell.claims}
    challenged = {item.claim_id for cell in factual.values() for item in cell.claims if item.challenged}
    duplicates = {item.claim_id for cell in factual.values() for item in cell.claims if item.duplicate_of}

    # INV-11 (decision G): an abstract edge is the one edge of one abstract statement in an
    # abstract_stated cell, re-derived here from the input: a resolved span of the scored version in a
    # field without any verified claim.
    eligible = {}
    for study in data.studies:
        scored = {item.version_id for item in study.versions if "scored" in item.roles}
        verified_fields = {item.field for item in study.claims if item.tier == "verified"}
        for item in study.observations:
            if (item.version_id in scored and item.field not in verified_fields and item.span.resolved
                    and item.span.kind == "abstract_span"):
                eligible.setdefault((study.study_id, item.field), []).append(item)
    cells = {(row.study_id, name): cell for row in snapshot.matrix.rows for name, cell in row.cells.items()}
    abstract_edges = [edge for edge in snapshot.edges if edge.tier == "abstract"]
    for (study_id, field), items in eligible.items():
        cell = cells.get((study_id, field))
        if cell is None or cell.status != ABSTRACT_STATUS:
            found.append(f"INV-11:abstract_statement_not_shown:{study_id}:{field}")
        for item in items:
            match = [edge for edge in abstract_edges if edge.claim_id == abstract_claim_id(study_id, field)
                     and edge.evidence_ids == (item.span.evidence_id,) and edge.version_id == item.version_id]
            if len(match) != 1:
                found.append(f"INV-11:abstract_edge_count:{study_id}:{field}:{len(match)}")
    for edge in abstract_edges:
        study_id, field = edge.study_id, edge.claim_id.rpartition(":")[2]
        if (study_id, field) not in eligible or edge.corpus_id != data.corpus_id:
            found.append(f"INV-11:abstract_edge_without_statement:{edge.edge_id}")
    for (study_id, field), cell in cells.items():
        if cell.status == ABSTRACT_STATUS and (study_id, field) not in eligible:
            found.append(f"INV-11:abstract_cell_without_statement:{study_id}:{field}")
        if cell.status == ABSTRACT_STATUS and (cell.claims or cell.normalized_labels):
            found.append(f"INV-11:abstract_cell_carries_claims:{study_id}:{field}")

    # INV-01, INV-02, INV-03 (edges)
    for edge in snapshot.edges:
        if edge.tier == "abstract":
            continue
        claim = claims.get(edge.claim_id)
        if claim is None or edge.claim_id not in verified:
            found.append(f"INV-01:edge_claim_not_verified:{edge.edge_id}")
            continue
        resolved = sorted({item.evidence_id for item in claim.citations if item.resolved})
        if list(edge.evidence_ids) != resolved or len(resolved) != len(claim.citations):
            found.append(f"INV-01:edge_evidence_mismatch:{edge.edge_id}")
        for item in claim.citations:
            if item.document_id not in corpus or item.version_id != edge.version_id:
                found.append(f"INV-02:evidence_outside_corpus_or_version:{edge.edge_id}:{item.evidence_id}")
        if (edge.study_id, edge.claim_id) not in factual or edge.version_id != claim.version_id:
            found.append(f"INV-03:edge_not_from_a_factual_cell:{edge.edge_id}")
        if edge.corpus_id != data.corpus_id:
            found.append(f"INV-02:edge_corpus:{edge.edge_id}")
    # INV-03 (conflict sides)
    for pair in snapshot.conflicts:
        for study, claim_id in ((pair.study_a, pair.claim_a), (pair.study_b, pair.claim_b)):
            if (claim_id not in verified or (study, claim_id) not in factual or claim_id in challenged
                    or claim_id in duplicates):
                found.append(f"INV-03:ineligible_conflict_side:{pair.conflict_id}:{claim_id}")

    # INV-04
    rows = [row.study_id for row in snapshot.matrix.rows]
    if sorted(rows) != sorted(study.study_id for study in data.studies) or len(rows) != len(set(rows)):
        found.append("INV-04:rows_do_not_match_studies")
    for row in snapshot.matrix.rows:
        if set(row.cells) != set(FIELDS):
            found.append(f"INV-04:missing_fields:{row.study_id}")

    # INV-05: recompute every count from scratch.
    expected = defaultdict(lambda: (set(), set()))
    for edge in snapshot.edges:
        kind, _, key = edge.target_id.partition(":")
        if kind in ("method", "dataset", "metric") and edge.tier == "verified":
            expected[(kind, key)][0 if edge.polarity == "supported" else 1].add(edge.study_id)
    problems = defaultdict(set)
    for claim_id in verified:
        claim = claims[claim_id]
        if claim.field == "problem" and claim.origin == "strategy_C" and claim_id not in challenged:
            key = canonical_key(claim.value)
            expected[("problem", key)][0 if claim.polarity == "supported" else 1].add(claim.study_id)
            if claim.polarity == "supported":
                problems[claim.study_id].add(key)
    for study, keys in problems.items():
        methods = {key for (kind, key), sides in expected.items() if kind == "method" and study in sides[0]}
        datasets = {key for (kind, key), sides in expected.items() if kind == "dataset" and study in sides[0]}
        for problem in keys:
            for method in methods:
                for dataset in datasets:
                    expected[("combination", f"{problem}|{method}|{dataset}")][0].add(study)
    recomputed = {(kind, key): (tuple(sorted(sides[0])), tuple(sorted(sides[1] - sides[0])))
                  for (kind, key), sides in expected.items()}
    stored = {(item.dimension, item.key): (item.supported_studies, item.explicit_negative_studies)
              for item in snapshot.support_counts}
    if recomputed != stored:
        found.append("INV-05:support_counts_differ")

    # INV-06: original values and raw labels are byte-equal to their source.
    for cell in factual.values():
        if list(cell.original_values) != [claims[item.claim_id].value for item in cell.claims]:
            found.append(f"INV-06:original_values:{cell.study_id}:{cell.field}")
    for label in snapshot.labels:
        claim = claims.get(label.anchor_claim_id)
        if claim is None or label.raw not in [item.value for item in claim.qualifiers if item.name == label.dimension]:
            found.append(f"INV-06:raw_label:{label.label_id}")

    # INV-07: every label is anchored (recomputed) and respects the numeric guard.
    for label in snapshot.labels:
        claim = claims.get(label.anchor_claim_id)
        if claim is None or label not in anchored_labels(claim, table).labels:
            found.append(f"INV-07:label_not_anchored:{label.label_id}")
        if number_tokens(label.raw) != number_tokens(label.canonical):
            found.append(f"INV-07:numeric_guard:{label.label_id}")

    # INV-08
    for pair in snapshot.conflicts:
        if pair.study_a == pair.study_b or pair.contradiction_asserted is not False:
            found.append(f"INV-08:{pair.conflict_id}")

    # INV-09
    for row in snapshot.matrix.rows:
        for cell in row.cells.values():
            if cell.status not in FACTUAL_STATUSES and cell.status != ABSTRACT_STATUS and (
                    cell.claims or cell.evidence_ids or cell.original_values or cell.normalized_labels):
                found.append(f"INV-09:{row.study_id}:{cell.field}")

    # INV-10
    if snapshot.normalizer_identity == "disabled" and snapshot.usage.model_calls != 0:
        found.append("INV-10:model_calls_with_disabled_normalizer")
    return found


def validate(snapshot: ComparisonSnapshot, data: ComparisonInput, table: AliasTable) -> None:
    found = violations(snapshot, data, table)
    if found:
        raise ComparisonInvariantError(found)
