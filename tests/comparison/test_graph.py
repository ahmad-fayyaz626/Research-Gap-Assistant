"""RC-T04: the evidence graph and distinct-study support counts (final plan §7.4).

Golden tests compare edges, nodes, support counts and listed diagnostics against the frozen
expectations of `edge-latency-comparison-v1` (both corpora) and all 23 scenarios through every
loader each lists. Unit tests pin the edge gate, the field-match rule for explicit negatives,
on-demand and challenged claims, R13 and the NetworkX query helpers.
"""

import unittest

from research_gap.comparison.aliases import ALIAS_TABLE
from research_gap.comparison.contracts import ComparisonInput, NormalizedLabel, StudyInput, VersionInput
from research_gap.comparison.graph import (EdgeRejected, EvidenceGraph, build_graph, label_claims,
                                           make_edge)

from research_gap.comparison_evaluation import resolve_abstract_tokens

from .builders import claim, span
from .direct import direct_input, edge_latency_input
from .seed import engine2_version, load_dataset, seeded_inputs


def edge_tuple(edge) -> tuple:
    return (edge.relation, edge.source_id, edge.target_id, edge.claim_id, edge.polarity, edge.version_id,
            tuple(edge.evidence_ids), edge.tier)


def expected_edge(raw, map_version) -> tuple:
    if isinstance(raw, dict):
        raw = [raw["relation"], raw["source"], raw["target"], raw["claim_id"], raw["polarity"], raw["version_id"],
               raw["evidence_ids"], raw.get("tier", "verified")]
    relation, source, target, claim_id, polarity, version, evidence, *tier = raw
    return (relation, source, target, claim_id, polarity, map_version(version), tuple(evidence),
            tier[0] if tier else "verified")


def count_tuple(item) -> tuple:
    return (item.dimension, item.key, tuple(item.supported_studies), tuple(item.explicit_negative_studies))


def expected_count(raw) -> tuple:
    if isinstance(raw, dict):
        raw = [raw["dimension"], raw["key"], raw["supported_studies"], raw["explicit_negative_studies"]]
    dimension, key, supported, negative = raw
    return (dimension, key, tuple(supported), tuple(negative))


def included(entry: str, diagnostics) -> bool:
    """A `diagnostics_include` entry matches exactly or as a `:`-delimited prefix (final plan §7.2)."""
    return any(item == entry or item.startswith(entry + ":") for item in diagnostics)


def build(data: ComparisonInput):
    labels = label_claims(data, ALIAS_TABLE)
    return labels, build_graph(data, labels.labels)


def same(version: str) -> str:
    return version


class GoldenGraphTests(unittest.TestCase):
    maxDiff = None

    def test_edge_latency_edges_nodes_and_counts_for_both_corpora(self):
        expected = load_dataset("edge-latency-comparison-v1")["expected"]
        start = expected["starting-v1"]
        expanded = expected["expanded-v2"]
        cases = (("starting-v1", start["edges"], start),
                 ("expanded-v2", start["edges"] + expanded["edges_in_addition_to_starting_v1"], expanded))
        for corpus, edges, block in cases:
            with self.subTest(corpus=corpus):
                _, graph = build(edge_latency_input(corpus))
                self.assertEqual(sorted(edge_tuple(item) for item in graph.edges),
                                 sorted(expected_edge(item, same) for item in edges))
                self.assertEqual([item.node_id for item in graph.nodes], block["nodes"])
                self.assertEqual([count_tuple(item) for item in graph.support_counts],
                                 sorted(expected_count(item) for item in block["support_counts"]))
                self.assertEqual(graph.diagnostics, ())

    def test_latency_counts_the_benchmark_once_across_two_versions(self):
        _, graph = build(edge_latency_input("expanded-v2"))
        latency = [item for item in graph.edges if item.target_id == "metric:latency"]
        self.assertEqual(sorted((item.study_id, item.version_id) for item in latency),
                         [("benchmark", "benchmark-v1"), ("benchmark", "benchmark-v2"),
                          ("counterexample", "followup-v1")])
        count = next(item for item in graph.support_counts if item.key == "latency")
        self.assertEqual((count.supported_studies, count.explicit_negative_studies), (("counterexample",), ("benchmark",)))

    def test_every_scenario_through_every_listed_loader(self):
        seeded = seeded_inputs()
        scenarios = load_dataset("engine3-scenarios-v2")["scenarios"]
        runs = 0
        for spec in scenarios:
            for loader in spec["loaders"]:
                with self.subTest(scenario=spec["id"], loader=loader):
                    if loader == "engine2_seed":
                        data, mapping = seeded[spec["id"]][1], engine2_version
                    else:
                        data, mapping = direct_input(spec), same
                    labels, graph = build(data)
                    expected = resolve_abstract_tokens(spec, mapping)["expected"]
                    self.assertEqual(sorted(edge_tuple(item) for item in graph.edges),
                                     sorted(expected_edge(item, mapping) for item in expected["edges"]))
                    self.assertEqual([count_tuple(item) for item in graph.support_counts],
                                     sorted(expected_count(item) for item in expected["support_counts"]))
                    diagnostics = (*data.diagnostics, *labels.diagnostics, *graph.diagnostics)
                    for entry in expected.get("diagnostics_include", ()):
                        self.assertTrue(included(entry, diagnostics), entry)
                    self.assertEqual(graph.diagnostics, ())
                    runs += 1
        self.assertEqual(runs, sum(len(spec["loaders"]) for spec in scenarios))

    def test_expected_labels_are_exact_where_listed(self):
        for spec in load_dataset("engine3-scenarios-v2")["scenarios"]:
            if "labels" not in spec["expected"] or "direct" not in spec["loaders"]:
                continue
            with self.subTest(scenario=spec["id"]):
                labels, _ = build(direct_input(spec))
                got = sorted((item.anchor_claim_id, item.dimension, item.raw, item.canonical, item.rule,
                              item.alias_entry_id) for item in labels.labels)
                want = sorted((item["anchor_claim_id"], item["dimension"], item["raw"], item["canonical"],
                               item["rule"], item.get("alias_entry_id")) for item in spec["expected"]["labels"])
                self.assertEqual(got, want)

    def test_known_recall_misses_stay_missed(self):
        _, graph = build(direct_input(next(spec for spec in load_dataset("engine3-scenarios-v2")["scenarios"]
                                           if spec["id"].startswith("sc23"))))
        self.assertNotIn("method:mobilenetv 2", {item.target_id for item in graph.edges})

    def test_networkx_graph_equals_the_edge_table(self):
        for corpus in ("starting-v1", "expanded-v2"):
            _, graph = build(edge_latency_input(corpus))
            view = EvidenceGraph(graph.nodes, graph.edges)
            self.assertEqual(sorted(view.graph.nodes), [item.node_id for item in graph.nodes])
            self.assertEqual(sorted((u, v, k) for u, v, k in view.graph.edges(keys=True)),
                             sorted((item.source_id, item.target_id, item.edge_id) for item in graph.edges))
            self.assertEqual(sorted(view.edges(), key=lambda item: item["edge_id"]),
                             [item.model_dump(mode="json") for item in graph.edges])


# --- small synthetic inputs ----------------------------------------------------------------------

def version(study: str, version_id: str | None = None, roles=("acquired", "scored")) -> VersionInput:
    version_id = version_id or f"{study}-v1"
    return VersionInput(version_id=version_id, roles=roles, kind="published", peer_reviewed=True,
                        document_id=f"doc-{version_id}", availability="full_text", parsing="parsed")


def verified(claim_id, study="s", *, version_id=None, field="metrics", polarity="supported", origin="strategy_C",
             value=None, tier="verified", tier_reasons=()):
    version_id = version_id or f"{study}-v1"
    cited = (span(f"ev-{claim_id}", study=study, version=version_id, document=f"doc-{version_id}"),)
    return claim(claim_id, study=study, version=version_id, document=f"doc-{version_id}", field=field, origin=origin,
                 polarity=None if origin == "on_demand" else polarity, citations=cited, tier=tier,
                 tier_reasons=tier_reasons, value=value or f"value of {claim_id}")


def label(item, dimension="metric", raw="latency", canonical=None) -> NormalizedLabel:
    return NormalizedLabel(label_id=f"label-{item.claim_id}-{dimension}-{raw}", raw=raw, canonical=canonical or raw.lower(),
                           dimension=dimension, rule="deterministic", anchor_claim_id=item.claim_id,
                           anchor_evidence_id=item.citations[0].evidence_id)


def graph_input(*studies) -> ComparisonInput:
    documents = sorted({item.document_id for study in studies for item in study.versions})
    return ComparisonInput(session_id="session", job_id="job", corpus_id="corpus", document_ids=tuple(documents),
                           index_config_key="key", studies=studies, input_digest="digest")


def study(study_id, *claims, versions=None) -> StudyInput:
    return StudyInput(study_id=study_id, versions=versions or (version(study_id),), claims=claims)


def targets(graph) -> list[tuple[str, str, str]]:
    return sorted((item.claim_id, item.target_id, item.polarity) for item in graph.edges)


class EdgeRuleTests(unittest.TestCase):
    def test_only_verified_claims_give_edges(self):
        weak = verified("c1", tier="unverified", tier_reasons=("verdict_partially_supported",))
        audit = verified("c2", tier="audit_only", tier_reasons=("citation_unresolved",))
        graph = build_graph(graph_input(study("s", weak, audit)))
        self.assertEqual(graph.edges, ())
        self.assertEqual([item.node_id for item in graph.nodes], ["study:s"])
        with self.assertRaises(EdgeRejected):
            make_edge(("session", "job", "corpus"), weak, "MEASURES", "claim:c1", "supported")

    def test_labels_of_unverified_claims_are_refused(self):
        weak = verified("c1", tier="unverified", tier_reasons=("verdict_insufficient",))
        with self.assertRaises(ValueError):
            build_graph(graph_input(study("s", weak)), (label(weak),))

    def corrupted(self, *claims) -> ComparisonInput:
        """Bypass every contract check, to simulate a corrupted verified record reaching the builder.
        The contracts reject such a claim on their own; this tests the builder's own gate."""
        studies = (StudyInput.model_construct(study_id="s", versions=(version("s"),), claims=claims,
                                              observations=(), ambiguous_with=()),)
        return ComparisonInput.model_construct(session_id="session", job_id="job", corpus_id="corpus",
                                               document_ids=("doc-s-v1",), index_config_key="key", studies=studies,
                                               input_digest="digest", diagnostics=())

    def test_a_rejected_edge_is_logged_and_its_siblings_survive(self):
        good = verified("c1")
        broken = verified("c2").model_copy(update={"citations": ()})
        with self.assertRaises(ValueError):
            study("s", good, broken)  # the contracts refuse it first
        graph = build_graph(self.corrupted(good, broken), (label(good), label(good, "metric", "throughput")))
        self.assertEqual(targets(graph), [("c1", "claim:c1", "supported"), ("c1", "metric:latency", "supported"),
                                          ("c1", "metric:throughput", "supported")])
        self.assertEqual(graph.diagnostics, ("edge_rejected:c2:claim:c2:no_evidence",))
        unresolved = verified("c3").model_copy(update={"citations": (span("ev-c3", study="s", version="s-v1",
                                                                          document="doc-s-v1", resolved=False),)})
        graph = build_graph(self.corrupted(good, unresolved))
        self.assertEqual(graph.diagnostics, ("edge_rejected:c3:claim:c3:unresolved_evidence",))
        self.assertEqual(len(graph.edges), 1)

    def test_every_edge_carries_its_claims_provenance(self):
        item = verified("c1", version_id="s-v2")
        graph = build_graph(graph_input(study("s", item, versions=(version("s", "s-v2"),))), (label(item),))
        for edge in graph.edges:
            self.assertEqual((edge.study_id, edge.version_id, edge.corpus_id, edge.claim_id, edge.evidence_ids),
                             ("s", "s-v2", "corpus", "c1", ("ev-c1",)))

    def test_edge_evidence_is_every_resolved_citation_of_the_claim(self):
        cited = (span("ev-b", study="s", version="s-v1", document="doc-s-v1"),
                 span("ev-a", study="s", version="s-v1", document="doc-s-v1", start=80))
        item = claim("c1", study="s", version="s-v1", document="doc-s-v1", citations=cited)
        graph = build_graph(graph_input(study("s", item)), (label(item),))
        self.assertEqual({edge.evidence_ids for edge in graph.edges}, {("ev-a", "ev-b")})

    def test_explicit_negative_gives_an_entity_edge_only_in_its_own_field(self):
        cases = {"metrics": ["metric:latency"], "findings": [], "limitations": [], "datasets": ["dataset:imagenet"]}
        for field, entities in cases.items():
            with self.subTest(field=field):
                item = verified("c1", field=field, polarity="explicit_negative")
                labels = (label(item), label(item, "dataset", "ImageNet"), label(item, "condition", "Jetson Nano"))
                graph = build_graph(graph_input(study("s", item)), labels)
                got = sorted(edge.target_id for edge in graph.edges if not edge.target_id.startswith("claim:"))
                self.assertEqual(got, entities)
                self.assertTrue(all(edge.polarity == "explicit_negative" for edge in graph.edges))

    def test_positive_claims_give_supported_edges_in_every_dimension_but_condition(self):
        item = verified("c1", field="findings")
        labels = (label(item), label(item, "dataset", "ImageNet"), label(item, "method", "ResNet-50", "resnet 50"),
                  label(item, "condition", "Jetson Nano"))
        graph = build_graph(graph_input(study("s", item)), labels)
        self.assertEqual(sorted((edge.relation, edge.target_id) for edge in graph.edges),
                         [("EVALUATED_ON", "dataset:imagenet"), ("MEASURES", "metric:latency"),
                          ("REPORTS_FINDING", "claim:c1"), ("USES_METHOD", "method:resnet 50")])
        node = next(item for item in graph.nodes if item.node_id == "method:resnet 50")
        self.assertEqual(node.raw_labels, ("ResNet-50",))

    def test_on_demand_and_challenged_claims_give_claim_edges_only(self):
        negative = verified("c1", polarity="explicit_negative", value="Energy was not reported.")
        answer = verified("c2", origin="on_demand", value="Energy was 4 J per inference.")
        # Even if an on-demand result were given an anchored label, it would give no entity edge.
        graph = build_graph(graph_input(study("s", negative, answer)),
                            (label(negative, raw="energy"), label(answer, raw="energy")))
        self.assertEqual(targets(graph), [("c1", "claim:c1", "explicit_negative"), ("c2", "claim:c2", "supported")])
        self.assertEqual((graph.support_counts, graph.diagnostics), ((), ()))

    def test_relation_follows_the_field(self):
        relations = {"problem": "ADDRESSES", "methods": "USES_METHOD", "datasets": "EVALUATED_ON",
                     "metrics": "MEASURES", "findings": "REPORTS_FINDING", "limitations": "REPORTS_LIMITATION"}
        claims = tuple(verified(f"c-{field}", field=field) for field in relations)
        graph = build_graph(graph_input(study("s", *claims)))
        self.assertEqual({edge.claim_id: edge.relation for edge in graph.edges},
                         {f"c-{field}": relation for field, relation in relations.items()})


class SupportCountTests(unittest.TestCase):
    def test_two_versions_count_as_one_study(self):
        first = verified("c1", version_id="s-v1")
        second = verified("c2", version_id="s-v2")
        graph = build_graph(graph_input(study("s", first, second,
                                              versions=(version("s", "s-v1", ("acquired",)), version("s", "s-v2")))),
                            (label(first), label(second)))
        self.assertEqual([count_tuple(item) for item in graph.support_counts], [("metric", "latency", ("s",), ())])
        self.assertEqual(len([edge for edge in graph.edges if edge.target_id == "metric:latency"]), 2)

    def test_r13_scoped_negative_does_not_cancel_a_positive(self):
        positive = verified("c1")
        negative = verified("c2", polarity="explicit_negative")
        other = verified("c3", "t", polarity="explicit_negative")
        graph = build_graph(graph_input(study("s", positive, negative), study("t", other)),
                            (label(positive), label(negative), label(other)))
        self.assertEqual([count_tuple(item) for item in graph.support_counts], [("metric", "latency", ("s",), ("t",))])
        self.assertEqual(len([edge for edge in graph.edges if edge.target_id == "metric:latency"]), 3)

    def test_problem_and_combination_counts(self):
        problem = verified("c1", field="problem", value="Reduce  inference latency on edge devices.")
        method = verified("c2", field="methods")
        dataset = verified("c3", field="datasets")
        graph = build_graph(graph_input(study("s", problem, method, dataset)),
                            (label(method, "method", "pruning"), label(dataset, "dataset", "ImageNet")))
        self.assertEqual([count_tuple(item) for item in graph.support_counts],
                         [("combination", "reduce inference latency on edge devices|pruning|imagenet", ("s",), ()),
                          ("dataset", "imagenet", ("s",), ()), ("method", "pruning", ("s",), ()),
                          ("problem", "reduce inference latency on edge devices", ("s",), ())])

    def test_on_demand_problem_answers_are_not_counted(self):
        answer = verified("c1", field="problem", origin="on_demand")
        graph = build_graph(graph_input(study("s", answer)))
        self.assertEqual((len(graph.edges), graph.support_counts), (1, ()))

    def test_ambiguous_studies_are_counted_separately(self):
        a, b = verified("a1", "a"), verified("b1", "b")
        graph = build_graph(graph_input(study("a", a), study("b", b)), (label(a), label(b)))
        self.assertEqual(graph.support_counts[0].supported_studies, ("a", "b"))


class QueryHelperTests(unittest.TestCase):
    def setUp(self):
        a1 = verified("a1", "a", field="methods")
        a2 = verified("a2", "a", field="datasets")
        b1 = verified("b1", "b", field="methods")
        b2 = verified("b2", "b", field="methods", polarity="explicit_negative")
        labels = (label(a1, "method", "pruning"), label(a2, "dataset", "ImageNet"), label(b1, "method", "pruning"),
                  label(b2, "method", "distillation"))
        self.built = build_graph(graph_input(study("a", a1, a2), study("b", b1, b2)), labels)
        self.view = EvidenceGraph(self.built.nodes, self.built.edges)

    def test_studies_with(self):
        self.assertEqual(self.view.studies_with("method", "pruning"), ("a", "b"))
        self.assertEqual(self.view.studies_with("method", "distillation"), ())
        self.assertEqual(self.view.studies_with("method", "distillation", "explicit_negative"), ("b",))
        self.assertEqual(self.view.studies_with("method", "absent"), ())

    def test_neighbors_of(self):
        self.assertEqual(self.view.neighbors_of("method:pruning"), ("study:a", "study:b"))
        self.assertEqual(self.view.neighbors_of("study:a"),
                         ("claim:a1", "claim:a2", "dataset:imagenet", "method:pruning"))
        self.assertEqual(self.view.neighbors_of("missing"), ())

    def test_co_occurrence_counts_distinct_studies(self):
        self.assertEqual(self.view.co_occurrence("method", "dataset"), {("pruning", "imagenet"): 1})
        versions = (version("s", "s-v1", ("acquired",)), version("s", "s-v2"))
        claims = [verified(f"{field}-{vid}", version_id=vid, field=field)
                  for vid in ("s-v1", "s-v2") for field in ("methods", "datasets")]
        labels = [label(item, "method", "pruning") if item.field == "methods" else label(item, "dataset", "ImageNet")
                  for item in claims]
        built = build_graph(graph_input(study("s", *claims, versions=versions)), labels)
        self.assertEqual(EvidenceGraph(built.nodes, built.edges).co_occurrence("method", "dataset"),
                         {("pruning", "imagenet"): 1})

    def test_subgraph_for(self):
        sub = self.view.subgraph_for(["b"])
        self.assertEqual(sorted(sub.nodes), ["claim:b1", "claim:b2", "method:distillation", "method:pruning", "study:b"])
        self.assertTrue(all(data["study_id"] == "b" for _, _, data in sub.edges(data=True)))
        self.assertEqual(self.view.graph.number_of_edges(), len(self.built.edges))

    def test_an_edge_to_a_missing_node_is_refused(self):
        with self.assertRaises(ValueError):
            EvidenceGraph(self.built.nodes[:1], self.built.edges)


if __name__ == "__main__":
    unittest.main()
