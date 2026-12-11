"""The evidence graph and distinct-study support counts (final plan §7.4).

Every factual edge starts at a study and comes from one `verified` claim, carrying that claim's
study, version, corpus and resolved citation IDs. Claim edges point at the claim itself. Entity
edges point at an anchored method, dataset or metric label. Unknown cells, unverified and
audit-only claims never produce an edge, so they can never produce a count either.

Decision G: each `abstract_stated` cell gives one edge per abstract statement, marked
`tier="abstract"`, from the study to that statement's own claim node. Abstract edges never point at
an entity and never enter a support count.
"""

from collections import defaultdict
from dataclasses import dataclass
from typing import Iterable

import networkx as nx
from pydantic import ValidationError

from ..acquisition.repository import stable_key
from .aliases import AliasTable
from .claim_gate import challenged_negatives
from .contracts import (ClaimRecord, ComparisonInput, GraphEdge, GraphNode, NormalizedLabel, ScreeningObservation,
                        SupportCount, abstract_claim_id)
from .matrix import abstract_observations
from .normalizer import anchored_labels, canonical_key
from ..understanding.contracts import FIELDS

GRAPH_REVISION = "graph-v2"
FIELD_RELATION = {"problem": "ADDRESSES", "methods": "USES_METHOD", "datasets": "EVALUATED_ON",
                  "metrics": "MEASURES", "findings": "REPORTS_FINDING", "limitations": "REPORTS_LIMITATION"}
DIMENSION_RELATION = {"method": "USES_METHOD", "dataset": "EVALUATED_ON", "metric": "MEASURES"}
# An explicit negative gives an entity edge only in its own field: "did not improve accuracy on
# ImageNet" (findings) must not become "not evaluated on ImageNet" (§7.4).
NEGATIVE_FIELD = {"method": "methods", "dataset": "datasets", "metric": "metrics"}
ENTITY_DIMENSIONS = tuple(DIMENSION_RELATION)


class EdgeRejected(ValueError):
    """A factual edge was requested without a verified claim or without resolved evidence."""


@dataclass(frozen=True)
class LabelResult:
    labels: tuple[NormalizedLabel, ...]
    diagnostics: tuple[str, ...]


def label_claims(data: ComparisonInput, table: AliasTable) -> LabelResult:
    """Anchored labels for every verified claim; each rejected qualifier becomes a diagnostic."""
    labels, diagnostics = [], []
    for study in data.studies:
        for claim in study.claims:
            result = anchored_labels(claim, table)
            labels.extend(result.labels)
            diagnostics.extend(result.rejected)
    return LabelResult(tuple(sorted(labels, key=lambda item: item.label_id)), tuple(sorted(diagnostics)))


@dataclass(frozen=True)
class GraphBuild:
    nodes: tuple[GraphNode, ...]
    edges: tuple[GraphEdge, ...]
    support_counts: tuple[SupportCount, ...]
    diagnostics: tuple[str, ...]


def make_edge(scope: tuple[str, str, str], claim: ClaimRecord, relation: str, target_id: str,
              polarity: str) -> GraphEdge:
    """The only way an edge is created. It raises unless the claim is verified and every citation
    resolved, so an edge can never rest on unverified or missing evidence (RC-03)."""
    if claim.tier != "verified":
        raise EdgeRejected("claim_not_verified")
    if not claim.citations:
        raise EdgeRejected("no_evidence")
    if not all(item.resolved for item in claim.citations):
        raise EdgeRejected("unresolved_evidence")
    evidence = tuple(sorted({item.evidence_id for item in claim.citations}))
    source_id = f"study:{claim.study_id}"
    try:
        return GraphEdge(
            edge_id=stable_key(*scope, relation, source_id, target_id, claim.claim_id, *evidence),
            source_id=source_id, target_id=target_id, relation=relation, study_id=claim.study_id,
            version_id=claim.version_id, corpus_id=scope[2], claim_id=claim.claim_id, polarity=polarity,
            evidence_ids=evidence)
    except ValidationError as error:
        raise EdgeRejected("invalid_edge") from error


def make_abstract_edge(scope: tuple[str, str, str], observation: ScreeningObservation) -> GraphEdge:
    """The only way an abstract edge is created: from one resolved abstract span (decision G)."""
    span = observation.span
    if span.kind != "abstract_span" or not span.resolved:
        raise EdgeRejected("abstract_span_unresolved")
    claim_id = abstract_claim_id(observation.study_id, observation.field)
    source_id, target_id = f"study:{observation.study_id}", f"claim:{claim_id}"
    relation = FIELD_RELATION[observation.field]
    try:
        return GraphEdge(
            edge_id=stable_key(*scope, "abstract", relation, source_id, target_id, span.evidence_id),
            source_id=source_id, target_id=target_id, relation=relation, study_id=observation.study_id,
            version_id=observation.version_id, corpus_id=scope[2], claim_id=claim_id, polarity="supported",
            evidence_ids=(span.evidence_id,), tier="abstract")
    except ValidationError as error:
        raise EdgeRejected("invalid_edge") from error


def _edges_for(claim: ClaimRecord, labels: list[NormalizedLabel], challenged: bool):
    """Yield (target_id, relation, polarity) for one verified claim, before validation."""
    polarity = claim.polarity or "supported"
    yield f"claim:{claim.claim_id}", FIELD_RELATION[claim.field], polarity
    if claim.origin != "strategy_C" or challenged:
        return  # on-demand results and challenged negatives give claim edges only (§7.4, R2)
    for label in labels:
        if label.dimension not in DIMENSION_RELATION:
            continue  # condition labels are context only
        if claim.polarity == "explicit_negative" and NEGATIVE_FIELD[label.dimension] != claim.field:
            continue
        yield f"{label.dimension}:{label.canonical}", DIMENSION_RELATION[label.dimension], claim.polarity


def _support_counts(data: ComparisonInput, edges: tuple[GraphEdge, ...], challenged: frozenset[str],
                    claims: dict[str, ClaimRecord]) -> tuple[SupportCount, ...]:
    supported, negative = defaultdict(set), defaultdict(set)
    edges = tuple(item for item in edges if item.tier == "verified")  # abstract edges never count
    for edge in edges:
        dimension, _, key = edge.target_id.partition(":")
        if dimension in ENTITY_DIMENSIONS:
            (supported if edge.polarity == "supported" else negative)[(dimension, key)].add(edge.study_id)
    # Problems have no entity node: they count the canonical value of verified problem claims
    # that can carry polarity (strategy C, not challenged).
    for edge in edges:
        claim = claims[edge.claim_id]
        if (edge.target_id == f"claim:{claim.claim_id}" and claim.field == "problem"
                and claim.origin == "strategy_C" and claim.claim_id not in challenged):
            target = supported if claim.polarity == "supported" else negative
            target[("problem", canonical_key(claim.value))].add(claim.study_id)
    # A combination is a study with supported problem, method and dataset keys at once.
    per_study = defaultdict(lambda: defaultdict(set))
    for (dimension, key), studies in supported.items():
        for study in studies:
            per_study[study][dimension].add(key)
    for study, keys in per_study.items():
        for problem in keys["problem"]:
            for method in keys["method"]:
                for dataset in keys["dataset"]:
                    supported[("combination", f"{problem}|{method}|{dataset}")].add(study)
    counts = []
    for dimension, key in sorted(set(supported) | set(negative)):
        positive = supported.get((dimension, key), set())
        # R13: a scoped negative never cancels positive evidence from the same study in a count.
        counts.append(SupportCount(dimension=dimension, key=key, supported_studies=tuple(sorted(positive)),
                                   explicit_negative_studies=tuple(sorted(negative.get((dimension, key), set())
                                                                          - positive))))
    return tuple(item for item in counts if item.supported_studies or item.explicit_negative_studies)


def build_graph(data: ComparisonInput, labels: Iterable[NormalizedLabel] = ()) -> GraphBuild:
    """Nodes, edges and support counts for one corpus. A rejected edge is logged as a diagnostic
    (`edge_rejected:<claim>:<target>:<reason>`) and its sibling edges are kept."""
    scope = (data.session_id, data.job_id, data.corpus_id)
    by_claim = defaultdict(list)
    for label in labels:
        by_claim[label.anchor_claim_id].append(label)
    claims = {item.claim_id: item for study in data.studies for item in study.claims}
    unknown = set(by_claim) - {key for key, item in claims.items() if item.tier == "verified"}
    if unknown:
        raise ValueError(f"labels are anchored to claims that are not verified: {sorted(unknown)}")
    challenged = frozenset().union(*(challenged_negatives(study.claims) for study in data.studies))
    edges, diagnostics = {}, []
    raw_labels = defaultdict(set)
    for study in data.studies:
        for claim in study.claims:
            if claim.tier != "verified":
                continue
            for target, relation, polarity in _edges_for(claim, by_claim[claim.claim_id],
                                                         claim.claim_id in challenged):
                try:
                    edge = make_edge(scope, claim, relation, target, polarity)
                except EdgeRejected as error:
                    diagnostics.append(f"edge_rejected:{claim.claim_id}:{target}:{error}")
                    continue
                edges[edge.edge_id] = edge
                raw_labels[target].update(item.raw for item in by_claim[claim.claim_id]
                                          if f"{item.dimension}:{item.canonical}" == target)
        for field in FIELDS:
            for observation in abstract_observations(study, field):
                try:
                    edge = make_abstract_edge(scope, observation)
                except EdgeRejected as error:
                    diagnostics.append(f"edge_rejected:{observation.study_id}:{field}:abstract:{error}")
                    continue
                edges[edge.edge_id] = edge
    ordered = tuple(edges[key] for key in sorted(edges))
    node_ids = {f"study:{study.study_id}" for study in data.studies} | {item.target_id for item in ordered}
    nodes = tuple(GraphNode(node_id=node, kind=node.partition(":")[0], canonical=node.partition(":")[2],
                            raw_labels=tuple(sorted(raw_labels.get(node, ()))))
                  for node in sorted(node_ids))
    return GraphBuild(nodes=nodes, edges=ordered, support_counts=_support_counts(data, ordered, challenged, claims),
                      diagnostics=tuple(sorted(diagnostics)))


class EvidenceGraph:
    """A NetworkX view of the node and edge tables (`MultiDiGraph`, edge key = `edge_id`)."""

    def __init__(self, nodes: Iterable[GraphNode], edges: Iterable[GraphEdge]):
        self.graph = nx.MultiDiGraph()
        for node in nodes:
            self.graph.add_node(node.node_id, **node.model_dump(mode="json"))
        for edge in edges:
            if edge.source_id not in self.graph or edge.target_id not in self.graph:
                raise ValueError(f"edge {edge.edge_id} refers to a missing node")
            self.graph.add_edge(edge.source_id, edge.target_id, key=edge.edge_id, **edge.model_dump(mode="json"))

    def edges(self) -> list[dict]:
        return [data for _, _, data in self.graph.edges(data=True)]

    def studies_with(self, dimension: str, canonical: str, polarity: str = "supported") -> tuple[str, ...]:
        node = f"{dimension}:{canonical}"
        if node not in self.graph:
            return ()
        return tuple(sorted({data["study_id"] for _, _, data in self.graph.in_edges(node, data=True)
                             if data["polarity"] == polarity}))

    def neighbors_of(self, node_id: str) -> tuple[str, ...]:
        if node_id not in self.graph:
            return ()
        return tuple(sorted(set(self.graph.successors(node_id)) | set(self.graph.predecessors(node_id))))

    def co_occurrence(self, dimension_a: str, dimension_b: str) -> dict[tuple[str, str], int]:
        """Distinct studies with supported edges to both an `a` and a `b` entity."""
        keys = defaultdict(lambda: defaultdict(set))
        for _, target, data in self.graph.edges(data=True):
            dimension, _, canonical = target.partition(":")
            if data["polarity"] == "supported" and dimension in (dimension_a, dimension_b):
                keys[data["study_id"]][dimension].add(canonical)
        studies = defaultdict(set)
        for study, found in keys.items():
            for a in found[dimension_a]:
                for b in found[dimension_b]:
                    if (dimension_a, a) != (dimension_b, b):
                        studies[(a, b)].add(study)
        return {pair: len(items) for pair, items in sorted(studies.items())}

    def subgraph_for(self, study_ids: Iterable[str]) -> nx.MultiDiGraph:
        """The given studies, their edges and the nodes those edges reach (a copy)."""
        sources = {f"study:{item}" for item in study_ids} & set(self.graph)
        keep = sources | {target for source in sources for target in self.graph.successors(source)}
        view = self.graph.edge_subgraph([(u, v, k) for u, v, k in self.graph.edges(keys=True) if u in sources])
        result = nx.MultiDiGraph(view)
        result.add_nodes_from((node, self.graph.nodes[node]) for node in keep)
        return result
