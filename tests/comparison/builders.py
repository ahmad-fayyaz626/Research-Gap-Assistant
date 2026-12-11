"""Small, valid Engine 3 contract objects for unit tests. Every value here is synthetic."""

from research_gap.comparison.contracts import (CellClaim, CitedSpan, ClaimRecord, ComparisonMatrix,
                                               ComparisonSnapshot, GraphEdge, GraphNode, MatrixCell,
                                               MatrixRow, RowVersion, UnknownSummary, snapshot_key)
from research_gap.understanding.claim_support import ClauseSpan, ClauseSupport
from research_gap.understanding.contracts import FIELDS
from research_gap.understanding.strategy_contracts import Qualifier

QUOTE = "Median latency was 12 ms on a Raspberry Pi 4."


def span(evidence_id="ev-a", *, study="study-a", version="study-a-v1", document="doc-a",
         quote=QUOTE, start=10, end=None, resolved=True, kind="index_passage", page=1):
    return CitedSpan(evidence_id=evidence_id, kind=kind, study_id=study, version_id=version,
                     document_id=None if kind == "abstract_span" else document,
                     page=None if kind == "abstract_span" else page, start=start,
                     end=start + len(quote) if end is None else end, quote=quote, resolved=resolved)


def claim(claim_id="claim-a", *, study="study-a", version="study-a-v1", document="doc-a", field="metrics",
          origin="strategy_C", polarity="supported", verdict="fully_supported", tier="verified",
          tier_reasons=(), citations=None, clause=True, possible_conflicts=(), value=QUOTE):
    citations = citations if citations is not None else (span(study=study, version=version, document=document),)
    anchor = citations[0].evidence_id if citations else "uncited"
    clauses = (ClauseSupport(claim=value, spans=(ClauseSpan(passage_id=anchor, quote=QUOTE,
                                                            qualifier=None),)),) if clause else ()
    return ClaimRecord(claim_id=claim_id, origin=origin, study_id=study, version_id=version, document_id=document,
                       field=field, value=value, subject="latency", attribute="median",
                       qualifiers=(Qualifier(name="metric", value="latency"),),
                       polarity=polarity, verdict=verdict, clause_support=clauses, citations=citations,
                       possible_conflicts=possible_conflicts, tier=tier, tier_reasons=tier_reasons)


def cell_claim(claim_id="claim-a", *, version="study-a-v1", polarity="supported", evidence=("ev-a",),
               primary=True, duplicate_of=None, value=QUOTE):
    return CellClaim(claim_id=claim_id, version_id=version, polarity=polarity, value=value,
                     evidence_ids=evidence, primary=primary, duplicate_of=duplicate_of)


def factual_cell(study="study-a", field="metrics", *, polarity="supported", version=None, claims=None):
    version = version or f"{study}-v1"
    claims = claims or (cell_claim(f"claim-{study}-{field}", version=version, polarity=polarity,
                                   evidence=(f"ev-{study}-{field}",)),)
    evidence = tuple(sorted({item for entry in claims for item in entry.evidence_ids}))
    return MatrixCell(study_id=study, field=field, status=polarity, version_id=version,
                      original_values=tuple(entry.value for entry in claims), evidence_ids=evidence, claims=claims,
                      challenged=any(entry.challenged for entry in claims))


def unknown_cell(study="study-a", field="metrics", status="insufficient_evidence"):
    if status == "unreported":
        return MatrixCell(study_id=study, field=field, status=status, examined_passage_ids=("examined",))
    return MatrixCell(study_id=study, field=field, status=status, reason="fixture_reason")


def row(study="study-a", *, cells=None, versions=None):
    cells = dict(cells or {})
    for field in FIELDS:
        cells.setdefault(field, unknown_cell(study, field))
    versions = versions or (RowVersion(version_id=f"{study}-v1", roles=("acquired", "scored")),)
    return MatrixRow(study_id=study, display_version_id=versions[0].version_id, title=f"Title {study}",
                     versions=versions, cells=cells)


def edge(study="study-a", *, corpus="corpus-1", claim_id="claim-a", evidence=("ev-a",)):
    return GraphEdge(edge_id=f"edge-{study}-{claim_id}", source_id=f"study:{study}", target_id=f"claim:{claim_id}",
                     relation="MEASURES", study_id=study, version_id=f"{study}-v1", corpus_id=corpus,
                     claim_id=claim_id, polarity="supported", evidence_ids=evidence)


def nodes_for(*edges):
    ids = sorted({item for entry in edges for item in (entry.source_id, entry.target_id)})
    return tuple(GraphNode(node_id=node, kind=node.split(":", 1)[0], canonical=node.split(":", 1)[1]) for node in ids)


def snapshot(session="session", job="job", corpus="corpus-1", *, input_digest="input-1",
             config_digest="config-1", rows=None, edges=(), conflicts=(), sequence=None, **extra):
    rows = rows if rows is not None else (row("study-a"),)
    return ComparisonSnapshot(
        snapshot_id=snapshot_key(session, job, corpus, input_digest, config_digest), sequence=sequence,
        session_id=session, job_id=job, corpus_id=corpus, input_digest=input_digest, config_digest=config_digest,
        index_config_key="index-key", matrix=ComparisonMatrix(rows=rows), nodes=nodes_for(*edges),
        edges=tuple(sorted(edges, key=lambda item: item.edge_id)), conflicts=conflicts,
        unknown_summary=UnknownSummary(), normalizer_identity="disabled", **extra)
