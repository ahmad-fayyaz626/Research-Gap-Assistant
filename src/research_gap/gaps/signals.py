"""Deterministic grounded gap signals from one Engine 3 snapshot (GD-02).

Three kinds of signal, and nothing else:

* `author_reported_limitation`: a study's own limitation statement (a verified claim or an abstract
  statement in its `limitations` field).
* `missing_evaluation`: a study's own verified explicit-negative claim ("did not report latency on
  a Raspberry Pi 4") in `datasets`, `metrics` or `methods`, corroborated by another examined study
  that does report evidence in the same field. The absence is stated by the authors, so it is
  `author_reported`; the other studies are context only.
* `conflicting_findings`: an Engine 3 `ConflictPair`, an analyst inference across two studies.

`unreported`, `insufficient_evidence` and `unavailable` cells, and `metadata_only` studies, never
produce a signal: an empty cell is not evidence of a gap. Challenged and duplicate claims are skipped.
"""

from ..acquisition.repository import stable_key
from ..comparison.contracts import ABSTRACT_STATUS, FACTUAL_STATUSES, ComparisonInput, ComparisonSnapshot
from .contracts import GapSignal

MISSING_EVALUATION_FIELDS = ("datasets", "metrics", "methods")
MAX_SIGNALS = 30
QUOTE_CHARACTERS = 1500   # a 400-character cut dropped the supporting sentence in live run 7
_ORDER = {"conflicting_findings": 0, "missing_evaluation": 1, "author_reported_limitation": 2}


def _has_evidence(cell) -> bool:
    return (cell.status in FACTUAL_STATUSES and any(not item.challenged for item in cell.claims)) \
        or cell.status == ABSTRACT_STATUS


def extract_signals(snapshot: ComparisonSnapshot, data: ComparisonInput) -> tuple[GapSignal, ...]:
    if (data.session_id, data.job_id, data.corpus_id) != (snapshot.session_id, snapshot.job_id, snapshot.corpus_id):
        raise ValueError("the comparison input belongs to another snapshot")
    citations = {item.evidence_id: item for study in data.studies for claim in study.claims
                 for item in claim.citations if item.resolved}
    titles = {row.study_id: row.title for row in snapshot.matrix.rows}
    raw: list[dict] = []

    def quotes(evidence_ids):
        return tuple(citations[item].quote[:QUOTE_CHARACTERS] for item in evidence_ids if item in citations)

    for row in snapshot.matrix.rows:
        cell = row.cells["limitations"]
        if cell.status in FACTUAL_STATUSES:
            for claim in cell.claims:
                if claim.challenged or claim.duplicate_of or claim.polarity != "supported":
                    continue
                found = quotes(claim.evidence_ids)
                if found:
                    raw.append(dict(kind="author_reported_limitation", attribution="author_reported",
                                    summary=claim.value, field="limitations", basis_study_ids=(row.study_id,),
                                    evidence_ids=claim.evidence_ids, quotes=found, tier="verified"))
        elif cell.status == ABSTRACT_STATUS:
            for item in cell.observations:
                raw.append(dict(kind="author_reported_limitation", attribution="author_reported",
                                summary=item.value, field="limitations", basis_study_ids=(row.study_id,),
                                evidence_ids=(item.span.evidence_id,), quotes=(item.span.quote[:QUOTE_CHARACTERS],),
                                tier="abstract"))

        for field in MISSING_EVALUATION_FIELDS:
            cell = row.cells[field]
            negatives = [claim for claim in cell.claims if claim.polarity == "explicit_negative"
                         and not claim.challenged and not claim.duplicate_of]
            if not negatives:
                continue
            others = tuple(sorted(other.study_id for other in snapshot.matrix.rows
                                  if other.study_id != row.study_id and _has_evidence(other.cells[field])))
            if not others:
                continue   # GD-02: a missing evaluation must be corroborated by positive corpus evidence
            for claim in negatives:
                found = quotes(claim.evidence_ids)
                if found:
                    raw.append(dict(kind="missing_evaluation", attribution="author_reported", summary=claim.value,
                                    field=field, basis_study_ids=(row.study_id,), context_study_ids=others,
                                    evidence_ids=claim.evidence_ids, quotes=found, tier="verified"))

    claims = {claim.claim_id: (row.study_id, field) for row in snapshot.matrix.rows
              for field, cell in row.cells.items() for claim in cell.claims}
    for pair in snapshot.conflicts:
        evidence = (*pair.evidence_a, *pair.evidence_b)
        found = quotes(evidence)
        if len(found) != len(evidence) or pair.claim_a not in claims:
            continue
        a, b = titles.get(pair.study_a) or pair.study_a, titles.get(pair.study_b) or pair.study_b
        raw.append(dict(kind="conflicting_findings", attribution="analyst_inference",
                        summary=f"Comparable studies differ on {pair.dimension} ({pair.kind}): {a} and {b}.",
                        field=claims[pair.claim_a][1], basis_study_ids=tuple(sorted({pair.study_a, pair.study_b})),
                        evidence_ids=evidence, quotes=found, tier="verified"))

    for item in raw:
        item["key"] = stable_key(item["kind"], *item["evidence_ids"])
    unique = {item["key"]: item for item in raw}
    ordered = sorted(unique.values(), key=lambda item: (_ORDER[item["kind"]], -len(item["basis_study_ids"]),
                                                        item["tier"] != "verified", item["key"]))[:MAX_SIGNALS]
    return tuple(GapSignal(signal_id=f"S{number}", **item) for number, item in enumerate(ordered, 1))
