"""RC-T03: the study matrix (final plan §7.3).

Golden tests compare every cell of every row against the hand-written, frozen expectations of
`edge-latency-comparison-v1` (both corpora) and `engine3-scenarios-v1` (all 23 scenarios, through
every loader each scenario lists). Unit tests pin each row of the status mapping, version folding,
and the unknown summary on small synthetic inputs.
"""

import json
import random
import unittest

from research_gap.comparison.contracts import ComparisonInput, NormalizedLabel, StudyInput, VersionInput
from research_gap.comparison.engine2_adapter import version_kind
from research_gap.comparison.matrix import build_matrix, display_version, unknown_summary
from research_gap.comparison.normalizer import anchored_labels
from research_gap.comparison.aliases import ALIAS_TABLE
from research_gap.contracts import Extraction
from research_gap.discovery.contracts import Record
from research_gap.understanding.contracts import FIELDS, FieldEvidence

from research_gap.comparison_evaluation import resolve_abstract_tokens

from .builders import claim, span
from .direct import edge_latency_input
from .direct import direct_input
from .seed import engine2_version, load_dataset, seeded_inputs

FACTUAL = {"supported", "explicit_negative"}


# --- comparing a built matrix with the frozen expectations -------------------------------------

def actual_cell(cell) -> dict:
    return dict(status=cell.status, version_id=cell.version_id,
                claims=[(item.claim_id, item.version_id, item.polarity, item.primary, item.duplicate_of)
                        for item in cell.claims],
                original_values=list(cell.original_values), evidence_ids=list(cell.evidence_ids),
                challenged=cell.challenged, cross_version_tension=cell.cross_version_tension, reason=cell.reason,
                audit_claim_ids=list(cell.audit_claim_ids), examined_passage_ids=list(cell.examined_passage_ids),
                observations=[(item.version_id, item.span.start, item.span.quote) for item in cell.observations],
                field_state=cell.field_state.status if cell.field_state else None,
                evidence_level=cell.evidence_level, version_states=dict(cell.version_states))


def actual_row(row) -> dict:
    return dict(display_version_id=row.display_version_id, title=row.title,
                versions=[(item.version_id, tuple(item.roles)) for item in row.versions],
                ambiguous_with=list(row.ambiguous_with),
                cells={name: actual_cell(cell) for name, cell in row.cells.items()})


def expected_cell(raw: dict, *, map_version, values: dict, version_ids: list[str]) -> dict:
    """Apply the dataset conventions: an omitted key takes its default; a factual cell's
    original_values are its claims' values in claim order; an unknown cell of a row with several
    versions maps every version to the cell's own status unless version_states is listed."""
    claims = []
    for item in raw.get("claims", []):
        if isinstance(item, dict):
            item = [item["claim_id"], item["version_id"], item["polarity"], item["primary"], item["duplicate_of"]]
        claim_id, version, polarity, primary, duplicate = item
        claims.append((claim_id, map_version(version), polarity, primary, duplicate))
    status = raw["status"]
    if "version_states" in raw:
        states = {map_version(key): value for key, value in raw["version_states"].items()}
    elif status not in FACTUAL and len(version_ids) > 1:
        states = dict.fromkeys(version_ids, status)
    else:
        states = {}
    original = raw.get("original_values")
    if original is None:
        original = [values[item[0]] for item in claims] if status in FACTUAL else []
    return dict(status=status, version_id=map_version(raw["version_id"]) if raw.get("version_id") else None,
                claims=claims, original_values=original, evidence_ids=raw.get("evidence_ids", []),
                challenged=raw.get("challenged", False), cross_version_tension=raw.get("cross_version_tension", False),
                reason=raw.get("reason"), audit_claim_ids=raw.get("audit_claim_ids", []),
                examined_passage_ids=raw.get("examined_passage_ids", []),
                observations=[(map_version(v), start, quote) for v, start, quote in raw.get("observations", [])],
                field_state=raw.get("field_state"), evidence_level=raw.get("evidence_level"), version_states=states)


def expected_row(raw: dict, *, map_version, values: dict, default_cell) -> dict:
    versions = []
    for item in raw["versions"]:
        version, roles = (item["version_id"], item["roles"]) if isinstance(item, dict) else item
        versions.append((map_version(version), tuple(roles)))
    version_ids = [item[0] for item in versions]
    cells = {}
    for name in FIELDS:
        cell = raw.get("all_cells") or raw.get("cells", {}).get(name) or default_cell(raw["study_id"], name)
        cells[name] = expected_cell(cell, map_version=map_version, values=values, version_ids=version_ids)
    row = dict(display_version_id=map_version(raw["display_version_id"]), versions=versions,
               ambiguous_with=raw.get("ambiguous_with", []), cells=cells)
    if "title" in raw:
        row["title"] = raw["title"]
    return row


def scenario_expectations(spec: dict, map_version) -> dict:
    spec = resolve_abstract_tokens(spec, map_version)
    tiers = spec["expected"]["tiers"]
    fields, values, profiled = {}, {}, set()
    for study in spec["studies"]:
        for item in study.get("claims", []):
            fields[item["claim_id"]], values[item["claim_id"]] = item["field"], item["value"]
        for item in study.get("on_demand", []):
            fields[item["request_id"]], values[item["request_id"]] = item["field"], item.get("claim")
        if study.get("profile") or study.get("profiles"):
            profiled.add(study["study_id"])

    def default_cell(study_id: str, field: str) -> dict:
        # dataset convention `default_expected_cell`; it applies only to studies with a profile.
        if study_id not in profiled:
            raise AssertionError(f"{spec['id']}: {study_id}.{field} has no expectation")
        study = next(item for item in spec["studies"] if item["study_id"] == study_id)
        ids = [item["claim_id"] for item in study.get("claims", [])] + [
            item["request_id"] for item in study.get("on_demand", [])]
        return {"status": "insufficient_evidence", "reason": "outside_scenario_scope",
                "audit_claim_ids": sorted(item for item in ids
                                          if fields[item] == field and tiers[item][0] != "verified")}

    return {item["study_id"]: expected_row(item, map_version=map_version, values=values, default_cell=default_cell)
            for item in spec["expected"]["rows"]}


def labels_for(data: ComparisonInput) -> tuple[NormalizedLabel, ...]:
    return tuple(label for study in data.studies for item in study.claims
                 for label in anchored_labels(item, ALIAS_TABLE).labels)


class GoldenMatrixTests(unittest.TestCase):
    maxDiff = None

    def assert_rows(self, matrix, expected: dict, *, context: str):
        actual = {row.study_id: actual_row(row) for row in matrix.rows}
        self.assertEqual(sorted(actual), sorted(expected), context)
        for study_id, row in expected.items():
            got = actual[study_id]
            if "title" not in row:
                got = {key: value for key, value in got.items() if key != "title"}
            for name in FIELDS:
                self.assertEqual(got["cells"][name], row["cells"][name], f"{context}: {study_id}.{name}")
            self.assertEqual(got, row, f"{context}: {study_id}")

    def test_edge_latency_rows_and_statuses_for_both_corpora(self):
        data = load_dataset("edge-latency-comparison-v1")
        values = {item["claim_id"]: item["value"] for item in data["claims"]}
        same = lambda version: version  # noqa: E731 - the direct loader keeps dataset version IDs
        start = {row["study_id"]: expected_row(row, map_version=same, values=values, default_cell=None)
                 for row in data["expected"]["starting-v1"]["rows"]}
        expanded = dict(start)
        expanded.update({row["study_id"]: expected_row(row, map_version=same, values=values, default_cell=None)
                         for row in data["expected"]["expanded-v2"]["additional_rows"]})
        self.assertEqual(sorted(data["expected"]["expanded-v2"]["rows_same_as_starting_v1"]), sorted(start))
        for corpus, expected in (("starting-v1", start), ("expanded-v2", expanded)):
            with self.subTest(corpus=corpus):
                built = edge_latency_input(corpus)
                matrix = build_matrix(built, labels_for(built))
                self.assert_rows(matrix, expected, context=corpus)
                self.assertEqual(unknown_summary(built, matrix).model_dump(),
                                 data["expected"][corpus]["unknown_summary"])

    def test_benchmark_v1_v2_primary_and_duplicate_keep_their_own_evidence(self):
        built = edge_latency_input("starting-v1")
        cell = next(row for row in build_matrix(built).rows if row.study_id == "benchmark").cells["metrics"]
        primary, duplicate = cell.claims
        self.assertEqual((primary.claim_id, primary.version_id, primary.primary, primary.evidence_ids),
                         ("benchmark-v2-metrics-latency", "benchmark-v2", True, ("reported-limitation",)))
        self.assertEqual((duplicate.claim_id, duplicate.version_id, duplicate.primary, duplicate.duplicate_of,
                          duplicate.evidence_ids),
                         ("benchmark-v1-metrics-latency", "benchmark-v1", False, "benchmark-v2-metrics-latency",
                          ("reported-limitation-preprint",)))
        self.assertFalse(cell.cross_version_tension)

    def test_every_scenario_through_every_listed_loader(self):
        seeded = seeded_inputs()
        scenarios = load_dataset("engine3-scenarios-v2")["scenarios"]
        checked = set()
        for spec in scenarios:
            for loader in spec["loaders"]:
                with self.subTest(scenario=spec["id"], loader=loader):
                    if loader == "engine2_seed":
                        built, mapping = seeded[spec["id"]][1], engine2_version
                    else:
                        built, mapping = direct_input(spec), (lambda version: version)
                    matrix = build_matrix(built, labels_for(built))
                    self.assert_rows(matrix, scenario_expectations(spec, mapping), context=f"{spec['id']}/{loader}")
                    self.assertEqual(unknown_summary(built, matrix).model_dump(), spec["expected"]["unknown_summary"])
                    checked.add((spec["id"], loader))
        self.assertEqual(len({item[0] for item in checked}), 24)
        self.assertEqual(len(checked), sum(len(spec["loaders"]) for spec in scenarios))

    def test_both_loaders_agree_on_shared_scenarios(self):
        """A scenario both loaders can hold gives the same matrix apart from Engine 2's version IDs."""
        seeded = seeded_inputs()
        shared = [spec for spec in load_dataset("engine3-scenarios-v2")["scenarios"] if len(spec["loaders"]) > 1]
        self.assertGreaterEqual(len(shared), 5)
        for spec in shared:
            with self.subTest(scenario=spec["id"]):
                via_engine2 = seeded[spec["id"]][1]
                direct = direct_input(spec)
                text = build_matrix(via_engine2, labels_for(via_engine2)).model_dump_json()
                for study in direct.studies:
                    for version in study.versions:
                        text = text.replace(f'"{engine2_version(version.version_id)}"', f'"{version.version_id}"')
                self.assertEqual(json.loads(text),
                                 json.loads(build_matrix(direct, labels_for(direct)).model_dump_json()))

    def test_labels_on_cells_are_the_anchored_labels_of_their_claims(self):
        built = edge_latency_input("expanded-v2")
        labels = labels_for(built)
        matrix = build_matrix(built, labels)
        on_cells = sorted(label.label_id for row in matrix.rows for cell in row.cells.values()
                          for label in cell.normalized_labels)
        self.assertEqual(on_cells, sorted(label.label_id for label in labels))
        cell = next(row for row in matrix.rows if row.study_id == "counterexample").cells["metrics"]
        self.assertEqual(sorted((label.dimension, label.canonical) for label in cell.normalized_labels),
                         [("condition", "raspberry pi 4"), ("metric", "latency")])


# --- small synthetic inputs ----------------------------------------------------------------------

STUDY = "s"


def extraction(field, status, *, value=None, evidence=(), examined=()):
    return Extraction(study_id=STUDY, field=field, status=status, value=value, evidence_ids=evidence,
                      examined_passage_ids=examined or evidence)


def evidence(status, level="none", reason=None):
    return FieldEvidence(status=status, evidence_level=level, reason=reason)


def profile(**fields):
    """`field=(Extraction, FieldEvidence)`; other fields are source_limited with reason 'unset'."""
    states, extractions = {}, {}
    for name in FIELDS:
        item = fields.get(name, (extraction(name, "insufficient_evidence"), evidence("source_limited", reason="unset")))
        extractions[name], states[name] = item
    return dict(profile_status="partial", evidence_source="full_text", field_states=states, extractions=extractions)


def version(version_id="s-v1", roles=("acquired", "scored"), *, kind="published", peer_reviewed=True,
            document=None, availability="full_text", parsing="parsed", source_reason=None, **extra):
    values = dict(kind=kind, peer_reviewed=peer_reviewed, title="Study S")
    if "acquired" in roles:
        values |= dict(document_id=document or f"doc-{version_id}", availability=availability, parsing=parsing,
                       source_reason=source_reason)
    return VersionInput(version_id=version_id, roles=roles, **values, **extra)


def verified(claim_id, field="metrics", *, version_id="s-v1", polarity="supported", value=None, origin="strategy_C",
             tier="verified", tier_reasons=()):
    value = value or f"value of {claim_id}"
    cited = (span(f"ev-{claim_id}", study=STUDY, version=version_id, document=f"doc-{version_id}"),)
    return claim(claim_id, study=STUDY, version=version_id, document=f"doc-{version_id}", field=field, origin=origin,
                 polarity=None if origin == "on_demand" else polarity, tier=tier, tier_reasons=tier_reasons,
                 citations=cited, value=value)


def matrix_input(*versions, claims=(), observations=(), studies=None) -> ComparisonInput:
    studies = studies or (StudyInput(study_id=STUDY, versions=versions, claims=tuple(claims),
                                     observations=tuple(observations)),)
    documents = sorted({item.document_id for study in studies for item in study.versions if item.document_id})
    return ComparisonInput(session_id="session", job_id="job", corpus_id="corpus", document_ids=tuple(documents),
                           index_config_key="key", studies=tuple(studies), input_digest="digest")


def cell(data: ComparisonInput, field="metrics", study=STUDY):
    return next(row for row in build_matrix(data).rows if row.study_id == study).cells[field]


class StatusMappingTests(unittest.TestCase):
    """One test per row of the §7.3 status mapping, in table order."""

    def test_row1_verified_claim_gives_its_polarity_with_verbatim_values(self):
        item = verified("c1", polarity="explicit_negative", value="Latency was not reported on a  Pi 4 .")
        result = cell(matrix_input(version(**profile()), claims=(item,)))
        self.assertEqual((result.status, result.version_id, result.original_values, result.evidence_ids),
                         ("explicit_negative", "s-v1", ("Latency was not reported on a  Pi 4 .",), ("ev-c1",)))
        self.assertIsNone(result.reason)
        self.assertEqual(result.examined_passage_ids, ())

    def test_row2_profile_value_without_a_verified_claim(self):
        weak = verified("c1", tier="unverified", tier_reasons=("verdict_partially_supported",))
        state = (extraction("metrics", "supported", value=weak.value, evidence=("ev-c1",)),
                 evidence("stated", "verified"))
        result = cell(matrix_input(version(**profile(metrics=state)), claims=(weak,)))
        self.assertEqual((result.status, result.reason, result.audit_claim_ids),
                         ("insufficient_evidence", "claim_not_fully_verified", ("c1",)))
        self.assertIsNone(result.field_state)

    def test_row3_unreported_full_text_and_abstract(self):
        for label, level in (("not_found_in_full_text", "full_text"), ("not_stated_in_abstract", "abstract")):
            with self.subTest(label=label):
                state = (extraction("datasets", "unreported", examined=("p2", "p1", "p2")),
                         evidence(label, level, "no_observation_in_examined_source"))
                result = cell(matrix_input(version(**profile(datasets=state))), "datasets")
                self.assertEqual((result.status, result.examined_passage_ids, result.field_state.status,
                                  result.evidence_level, result.reason), ("unreported", ("p2", "p1"), label, level, None))

    def test_row4_rejected_by_verifier(self):
        weak = verified("c1", tier="unverified", tier_reasons=("verdict_contradicted",))
        state = (extraction("metrics", "insufficient_evidence"),
                 evidence("rejected_by_verifier", reason="no_candidate_passed_support"))
        result = cell(matrix_input(version(**profile(metrics=state)), claims=(weak,)))
        self.assertEqual((result.status, result.reason, result.field_state.status, result.evidence_level,
                          result.audit_claim_ids),
                         ("insufficient_evidence", "no_candidate_passed_support", "rejected_by_verifier", "none", ("c1",)))

    def test_row2_matches_before_row4(self):
        weak = verified("c1", tier="unverified", tier_reasons=("verdict_contradicted",))
        state = (extraction("metrics", "supported", value=weak.value, evidence=("ev-c1",)),
                 evidence("rejected_by_verifier", reason="no_candidate_passed_support"))
        result = cell(matrix_input(version(**profile(metrics=state)), claims=(weak,)))
        self.assertEqual(result.reason, "claim_not_fully_verified")

    def test_row5_source_limited_passes_engine2_reason(self):
        result = cell(matrix_input(version(**profile())), "problem")
        self.assertEqual((result.status, result.reason, result.field_state),
                         ("insufficient_evidence", "unset", None))

    def screened(self, state, **extra):
        states = dict.fromkeys(FIELDS, evidence("not_stated_in_abstract", "abstract"))
        states["problem"] = state
        return version(availability="abstract_only", parsing="not_attempted", screening_status="screened",
                       screening_states=states, **extra)

    def test_rows6_to_8_screening_without_a_profile(self):
        cases = ((evidence("stated", "abstract"), "screening_observation_unverified"),
                 (evidence("not_stated_in_abstract", "abstract"), "not_captured_in_abstract_screening"),
                 (evidence("source_limited", reason="invalid_abstract_quote"), "invalid_abstract_quote"))
        for state, reason in cases:
            with self.subTest(reason=reason):
                result = cell(matrix_input(self.screened(state)), "problem")
                self.assertEqual((result.status, result.reason, result.examined_passage_ids),
                                 ("insufficient_evidence", reason, ()))

    def test_row8_text_that_was_never_screened(self):
        result = cell(matrix_input(version()), "methods")
        self.assertEqual((result.status, result.reason), ("insufficient_evidence", "screening_not_run"))

    def test_row9_no_usable_source(self):
        cases = ((dict(availability="metadata_only", parsing="not_attempted"), "metadata_only"),
                 (dict(parsing="failed"), "parsing_failed"),
                 (dict(parsing="not_attempted", source_reason="download_blocked"), "download_blocked"))
        for values, reason in cases:
            with self.subTest(reason=reason):
                data = matrix_input(version(**values))
                for name in FIELDS:
                    result = cell(data, name)
                    self.assertEqual((result.status, result.reason), ("unavailable", reason))

    def test_profile_outranks_screening_and_versions_keep_their_states(self):
        scored = version("s-pre", ("scored",), kind="preprint", peer_reviewed=None, screening_status="screened",
                         screening_states=dict.fromkeys(FIELDS, evidence("not_stated_in_abstract", "abstract")))
        unreported = (extraction("datasets", "unreported", examined=("p1",)),
                      evidence("not_found_in_full_text", "full_text"))
        acquired = version("s-pub", ("acquired",), **profile(datasets=unreported))
        result = cell(matrix_input(scored, acquired), "datasets")
        self.assertEqual((result.status, result.examined_passage_ids), ("unreported", ("p1",)))
        self.assertEqual(result.version_states, {"s-pre": "insufficient_evidence", "s-pub": "unreported"})

    def test_screening_outranks_an_unscreened_or_missing_source(self):
        scored = version("s-pre", ("scored",), kind="preprint", peer_reviewed=None, screening_status="screened",
                         screening_states=dict.fromkeys(FIELDS, evidence("stated", "abstract")))
        acquired = version("s-pub", ("acquired",), availability="metadata_only", parsing="not_attempted")
        result = cell(matrix_input(scored, acquired), "methods")
        self.assertEqual((result.reason, result.version_states),
                         ("screening_observation_unverified", {"s-pre": "insufficient_evidence", "s-pub": "unavailable"}))

    def test_a_scored_version_without_source_or_screening_is_unavailable_on_its_own(self):
        scored = version("s-pre", ("scored",), kind="preprint", peer_reviewed=None)
        acquired = version("s-pub", ("acquired",), **profile())
        result = cell(matrix_input(scored, acquired), "methods")
        self.assertEqual((result.status, result.reason), ("insufficient_evidence", "unset"))
        self.assertEqual(result.version_states, {"s-pre": "unavailable", "s-pub": "insufficient_evidence"})

    def test_one_version_rows_have_no_version_states(self):
        self.assertEqual(cell(matrix_input(version(**profile())), "problem").version_states, {})

    def test_unknown_cells_never_carry_facts(self):
        weak = verified("c1", tier="audit_only", tier_reasons=("citation_unresolved",))
        result = cell(matrix_input(version(**profile()), claims=(weak,)))
        self.assertEqual((result.claims, result.evidence_ids, result.original_values, result.normalized_labels,
                          result.version_id), ((), (), (), (), None))
        self.assertEqual(result.audit_claim_ids, ("c1",))


class FoldingTests(unittest.TestCase):
    def two_versions(self, **extra):
        return (version("s-v1", ("acquired",), kind="preprint", peer_reviewed=None, **extra.get("v1", {})),
                version("s-v2", ("acquired", "scored"), **extra.get("v2", {})))

    def test_published_claim_is_primary_even_with_a_higher_claim_id(self):
        pre = verified("a-pre", version_id="s-v1", value="Top-1 accuracy is reported.")
        pub = verified("z-pub", version_id="s-v2", value="top-1 accuracy is reported")
        result = cell(matrix_input(*self.two_versions(), claims=(pre, pub)))
        self.assertEqual([(item.claim_id, item.primary, item.duplicate_of) for item in result.claims],
                         [("z-pub", True, None), ("a-pre", False, "z-pub")])
        self.assertEqual(result.version_id, "s-v2")

    def test_values_that_differ_in_a_number_are_not_duplicates(self):
        pre = verified("c1", version_id="s-v1", value="Top-1 accuracy is reported.")
        pub = verified("c2", version_id="s-v2", value="Top-5 accuracy is reported.")
        result = cell(matrix_input(*self.two_versions(), claims=(pre, pub)))
        self.assertEqual([item.duplicate_of for item in result.claims], [None, None])

    def test_same_value_within_one_version_is_not_a_duplicate(self):
        first = verified("c1", value="Latency is reported.")
        second = verified("c2", value="Latency is reported.")
        result = cell(matrix_input(version(), claims=(first, second)))
        self.assertEqual([(item.claim_id, item.primary, item.duplicate_of) for item in result.claims],
                         [("c1", True, None), ("c2", False, None)])

    def test_engine2_chosen_claim_then_lowest_id(self):
        first = verified("c1", value="Accuracy is reported.")
        second = verified("c2", value="Latency is reported.")
        chosen = (extraction("metrics", "supported", value=second.value, evidence=("ev-c2",)),
                  evidence("stated", "verified"))
        self.assertEqual(cell(matrix_input(version(**profile(metrics=chosen)), claims=(first, second))).claims[0].claim_id,
                         "c2")
        self.assertEqual(cell(matrix_input(version(), claims=(second, first))).claims[0].claim_id, "c1")

    def test_opposite_polarity_across_versions_is_tension_not_a_conflict(self):
        pre = verified("c1", version_id="s-v1", value="Pruning improves latency.")
        pub = verified("c2", version_id="s-v2", polarity="explicit_negative", value="Pruning does not improve latency.")
        result = cell(matrix_input(*self.two_versions(), claims=(pre, pub)), "metrics")
        self.assertTrue(result.cross_version_tension)
        self.assertEqual((result.status, result.claims[0].claim_id), ("explicit_negative", "c2"))
        self.assertFalse(hasattr(build_matrix(matrix_input(*self.two_versions(), claims=(pre, pub))), "conflicts"))

    def test_opposite_polarity_within_one_version_is_not_tension(self):
        positive = verified("c1", value="Latency was measured on a Raspberry Pi 4.")
        negative = verified("c2", polarity="explicit_negative", value="Latency was not reported on a Jetson Nano.")
        result = cell(matrix_input(version(), claims=(positive, negative)))
        self.assertFalse(result.cross_version_tension)
        self.assertEqual([item.primary for item in result.claims], [True, False])

    def test_challenged_negative_is_never_primary(self):
        negative = verified("a-neg", polarity="explicit_negative", value="Energy was not reported.")
        answer = verified("z-od", origin="on_demand", value="Energy was 4 J per inference.")
        result = cell(matrix_input(version(), claims=(negative, answer)))
        self.assertEqual((result.status, result.challenged), ("supported", True))
        self.assertEqual([(item.claim_id, item.primary, item.polarity) for item in result.claims],
                         [("z-od", True, "supported"), ("a-neg", False, "explicit_negative")])

    def test_challenger_leads_even_against_a_preferred_version(self):
        """R2 wins over 'published first': the challenging result is primary, and the disagreement
        across versions stays visible as tension."""
        published = verified("a-pub", version_id="s-v2", polarity="explicit_negative", value="Energy was not reported.")
        negative = verified("b-pre", version_id="s-v1", polarity="explicit_negative", value="Energy is not reported.")
        answer = verified("c-od", version_id="s-v1", origin="on_demand", value="Energy was 4 J per inference.")
        result = cell(matrix_input(*self.two_versions(), claims=(published, negative, answer)))
        self.assertEqual((result.status, result.version_id, result.challenged, result.cross_version_tension),
                         ("supported", "s-v1", True, True))
        self.assertEqual(result.claims[0].claim_id, "c-od")

    def test_unverified_claims_are_listed_for_audit_on_factual_cells(self):
        good = verified("c1")
        weak = verified("c2", tier="unverified", tier_reasons=("possible_conflicts",))
        result = cell(matrix_input(version(), claims=(good, weak)))
        self.assertEqual(([item.claim_id for item in result.claims], result.audit_claim_ids), (["c1"], ("c2",)))

    def test_claim_order_in_the_input_does_not_change_the_matrix(self):
        claims = [verified(f"c{index}", field=field, version_id=vid, value=f"{field} value {index % 3}")
                  for index, (field, vid) in enumerate(
                      [(f, v) for f in ("metrics", "methods", "findings") for v in ("s-v1", "s-v2")] * 2)]
        baseline = build_matrix(matrix_input(*self.two_versions(), claims=claims)).model_dump_json()
        for seed in range(5):
            shuffled = list(claims)
            random.Random(seed).shuffle(shuffled)
            self.assertEqual(build_matrix(matrix_input(*self.two_versions(), claims=shuffled)).model_dump_json(),
                             baseline)


class RowTests(unittest.TestCase):
    def test_display_version_preference(self):
        def study(*versions):
            return StudyInput(study_id=STUDY, versions=versions)

        pre = version("s-pre", ("scored",), kind="preprint", peer_reviewed=None)
        pub = version("s-pub", ("acquired",), kind="published", peer_reviewed=None)
        reviewed = version("s-rev", ("acquired",), kind="unknown", peer_reviewed=True)
        self.assertEqual(display_version(study(pre, pub)).version_id, "s-pub")
        self.assertEqual(display_version(study(pre, pub.model_copy(update={"roles": ("acquired",)}),
                                               reviewed)).version_id, "s-rev")
        unknown = version("s-unk", ("acquired",), kind="unknown", peer_reviewed=None)
        self.assertEqual(display_version(study(pre, unknown)).version_id, "s-pre")

    def test_version_kind_mapping_matches_engine2_acquisition(self):
        """Pinned copy of `acquisition/service.py:203-204`."""
        expected = {"preprint": "preprint", "posted-content": "preprint", "published": "published",
                    "journal-article": "published", "proceedings-article": "published", "book-chapter": "unknown",
                    None: "unknown"}
        for kind, mapped in expected.items():
            self.assertEqual(version_kind(Record(source="openalex", work_id="w", title="t", kind=kind)), mapped)

    def test_labels_must_come_from_verified_claims(self):
        weak = verified("c1", tier="unverified", tier_reasons=("verdict_insufficient",))
        label = NormalizedLabel(label_id="l1", raw="latency", canonical="latency", dimension="metric",
                                rule="deterministic", anchor_claim_id="c1", anchor_evidence_id="ev-c1")
        with self.assertRaises(ValueError):
            build_matrix(matrix_input(version(), claims=(weak,)), (label,))

    def test_a_study_without_a_corpus_document_is_rejected(self):
        inside = StudyInput(study_id="a", versions=(version("a-v1"),))
        outside = StudyInput(study_id="b", versions=(version("b-v1", ("scored",)),))
        with self.assertRaises(ValueError):
            build_matrix(matrix_input(studies=(inside, outside)))

    def test_ambiguous_studies_stay_separate_rows(self):
        a = StudyInput(study_id="a", versions=(version("a-v1"),), ambiguous_with=("b",))
        b = StudyInput(study_id="b", versions=(version("b-v1"),), ambiguous_with=("a",))
        rows = build_matrix(matrix_input(studies=(b, a))).rows
        self.assertEqual([(row.study_id, row.ambiguous_with) for row in rows], [("a", ("b",)), ("b", ("a",))])


class UnknownSummaryTests(unittest.TestCase):
    def test_counts_cells_sources_and_unvalidated_versions(self):
        studies = (
            StudyInput(study_id="meta", versions=(version("meta-v1", availability="metadata_only",
                                                          parsing="not_attempted"),)),
            StudyInput(study_id="fail", versions=(version("fail-v1", parsing="failed"),)),
            StudyInput(study_id="dual", versions=(
                version("dual-v1", ("acquired",), kind="preprint", peer_reviewed=None, **profile()),
                version("dual-v2", ("acquired", "scored"), **profile())),
                claims=(claim("dual-c1", study="dual", version="dual-v1", document="doc-dual-v1",
                              citations=(span("ev-d1", study="dual", version="dual-v1", document="doc-dual-v1"),)),)),
        )
        data = matrix_input(studies=studies)
        summary = unknown_summary(data, build_matrix(data))
        self.assertEqual(summary.model_dump(), dict(unreported=0, insufficient_evidence=5, unavailable=12,
                                                    metadata_only_studies=1, failed_studies=1,
                                                    not_handoff_validated_versions=1))

    def test_a_study_with_one_usable_version_is_not_failed(self):
        study = StudyInput(study_id=STUDY, versions=(
            version("s-v1", ("acquired",), kind="preprint", peer_reviewed=None, parsing="failed"),
            version("s-v2", ("acquired", "scored"))))
        data = matrix_input(studies=(study,))
        summary = unknown_summary(data, build_matrix(data))
        self.assertEqual((summary.failed_studies, summary.metadata_only_studies), (0, 0))


if __name__ == "__main__":
    unittest.main()
