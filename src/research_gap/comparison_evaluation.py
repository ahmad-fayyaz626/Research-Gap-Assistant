"""Engine 3 evaluation harness (final plan §9.2).

    python -m research_gap.comparison_evaluation --suite fixtures --output evaluation/results/engine3-fixture-evaluation.json
    python -m research_gap.comparison_evaluation --suite real-audit --database <JOBS_DB> --session-id <S> \
        --job-id <J> --corpus-id <C> --output .local/engine3-real-audit.json

`fixtures` scores layers 1-3 against the three frozen datasets and exits 1 unless every merge gate
passes. Expected outputs are expanded from the datasets by this module's own code (it does not
reuse the unit tests' comparators), so the harness is a second, independent reading of the same
frozen expectations. Its inputs come from the fixture loaders kept with the tests:
`tests/comparison/seed.py` writes Engine 2-shaped records through Engine 2's own write paths and the
real adapter reads them back; `tests/comparison/direct.py` loads the scenarios Engine 2 cannot hold.
The suite therefore needs a source checkout.

`real-audit` (layer 4) never touches the database it is given: it copies it with the SQLite backup
API, builds on the copy, and checks that the original file is byte-identical afterwards. Its output
holds quotes for the reviewers, so it is written only under `.local/`, never into the repository.
"""

import argparse
import contextlib
from collections import Counter
from copy import deepcopy
import json
import os
from pathlib import Path
import random
import re
import sqlite3
import subprocess
import sys
from hashlib import sha256
from tempfile import TemporaryDirectory
from time import perf_counter
import unicodedata
from unittest.mock import patch

from .acquisition.repository import AcquisitionRepository, stable_key
from .comparison import engine as engine_module
from .comparison.aliases import ALIAS_TABLE, ALIAS_TABLE_V1, AliasEntry, AliasTable, AliasTableError, load_alias_table
from .comparison.engine import ComparisonEngine
from .comparison.engine2_adapter import load_comparison_input
from .comparison.contracts import GapCheck
from .comparison.gaps import aggregate_gap_support, gap_check
from .comparison.invariants import violations
from .comparison.normalizer import normalize
from .comparison.repository import ComparisonRepository, snapshot_payload
from .jobs.contracts import JobIds, SubmitResearch
from .jobs.repository import JobRepository
from .understanding.contracts import FIELDS

HARNESS_REVISION = "engine3-evaluation-v2"
ROOT = Path(__file__).resolve().parents[2]
DATASETS = ROOT / "evaluation" / "datasets"
SCENARIOS = "engine3-scenarios-v2"
DATASET_IDS = ("edge-latency-comparison-v1", SCENARIOS, "engine3-normalization-labels-v1")
EDGE_LATENCY_CORPORA = ("starting-v1", "expanded-v2")
FACTUAL = frozenset(("supported", "explicit_negative"))
ABSTRACT = "abstract_stated"
CONFLICT_FIELDS = ("kind", "dimension", "normalized_context", "study_a", "version_a", "claim_a", "evidence_a",
                   "study_b", "version_b", "claim_b", "evidence_b", "contradiction_asserted", "requires_review",
                   "context_complete")
CONFLICT_KINDS = frozenset(("coverage_contrast", "finding_polarity_opposition"))
SUBPROCESS_HASH_SEEDS = ("1", "2")
REVIEW_SAMPLE = 50
REVIEW_SEED = 20261211
_DASHES = str.maketrans({char: "-" for char in "‐‑‒–—−"})


# --- fixture inputs ------------------------------------------------------------------------------

def fixture_loaders():
    """`(seed, direct)` from `tests/comparison`, imported under the name unittest discovery uses."""
    tests = str(ROOT / "tests")
    if tests not in sys.path:
        sys.path.append(tests)
    from comparison import direct, seed

    for module in (seed, direct):
        if Path(module.__file__).resolve().parent != ROOT / "tests" / "comparison":
            raise RuntimeError(f"fixture loader imported from an unexpected location: {module.__file__}")
    return seed, direct


def load_dataset(name: str) -> tuple[dict, str]:
    raw = (DATASETS / f"{name}.json").read_bytes()
    return json.loads(raw), sha256(raw).hexdigest()


def same(version: str) -> str:
    return version


def backup(source: Path, target: Path) -> None:
    """A consistent copy of a SQLite database, read-only on the source."""
    with contextlib.closing(sqlite3.connect(f"{source.resolve().as_uri()}?mode=ro", uri=True)) as src, \
            contextlib.closing(sqlite3.connect(target)) as dst:
        src.backup(dst)


def file_digest(path: Path) -> str:
    return sha256(path.read_bytes()).hexdigest()


class Case:
    """One input to score: an edge-latency corpus, or one scenario through one loader."""

    def __init__(self, case_id, loader, data, expected, map_version, job=None):
        self.case_id, self.loader, self.data, self.expected = case_id, loader, data, expected
        self.map_version, self.job = map_version, job


def edge_latency_expected(dataset: dict, corpus: str, data) -> dict:
    block = dataset["expected"]
    start, expanded = block["starting-v1"], block["expanded-v2"]
    values = {item["claim_id"]: item["value"] for item in dataset["claims"]}
    rows = {row["study_id"]: expected_row(row, same, values, None) for row in start["rows"]}
    edges = list(start["edges"])
    if corpus == "expanded-v2":
        if sorted(expanded["rows_same_as_starting_v1"]) != sorted(rows):
            raise ValueError("edge-latency expanded-v2 must keep every starting-v1 row")
        rows.update({row["study_id"]: expected_row(row, same, values, None) for row in expanded["additional_rows"]})
        edges += expanded["edges_in_addition_to_starting_v1"]
    own = block[corpus]
    present = {item.claim_id for study in data.studies for item in study.claims}
    return {
        "rows": rows, "edges": [expected_edge(item, same) for item in edges],
        "nodes": list(own["nodes"]),
        "support_counts": sorted(expected_count(item) for item in own["support_counts"]),
        "conflicts": [expected_conflict(item, same) for item in own["conflicts"]],
        "unknown_summary": own["unknown_summary"],
        "tiers": {key: [value["tier"], value.get("tier_reasons", [])]
                  for key, value in block["claim_tiers"].items() if key in present},
        "labels": sorted(expected_label(item) for item in block["labels"] if item["anchor_claim_id"] in present),
        "gap_checks": [], "known_recall_misses": [], "diagnostics_include": [],
    }


def scenario_expected(spec: dict, map_version) -> dict:
    spec = resolve_abstract_tokens(spec, map_version)
    expected = spec["expected"]
    result = {
        "rows": scenario_rows(spec, map_version),
        "edges": [expected_edge(item, map_version) for item in expected["edges"]],
        "support_counts": sorted(expected_count(item) for item in expected["support_counts"]),
        "conflicts": [expected_conflict(item, map_version) for item in expected["conflicts"]],
        "unknown_summary": expected["unknown_summary"],
        "tiers": expected.get("tiers", {}),
        "gap_checks": expected.get("gap_checks", []),
        "known_recall_misses": expected.get("known_recall_misses", []),
        "diagnostics_include": expected.get("diagnostics_include", []),
    }
    if "labels" in expected:
        result["labels"] = sorted(expected_label(item) for item in expected["labels"])
    if "handoff_discrepancies" in expected:
        result["handoff_discrepancies"] = [[study, map_version(version), field, list(reasons)]
                                           for study, version, field, reasons in expected["handoff_discrepancies"]]
    return result


def direct_cases(seed, direct) -> list[Case]:
    """Every case that needs no database: both edge-latency corpora and each direct scenario."""
    dataset, _ = load_dataset("edge-latency-comparison-v1")
    cases = []
    for corpus in EDGE_LATENCY_CORPORA:
        data = direct.edge_latency_input(corpus)
        cases.append(Case(f"edge-latency-comparison-v1:{corpus}/direct", "direct", data,
                          edge_latency_expected(dataset, corpus, data), same))
    for spec in seed.load_dataset(SCENARIOS)["scenarios"]:
        if "direct" in spec["loaders"]:
            cases.append(Case(f"{spec['id']}/direct", "direct", direct.direct_input(spec),
                              scenario_expected(spec, same), same))
    return cases


def seeded_cases(seed, directory: Path) -> list[Case]:
    """Each Engine 2-shaped scenario seeded into its own pristine database and read by the adapter."""
    cases = []
    for spec in seed.load_dataset(SCENARIOS)["scenarios"]:
        if "engine2_seed" not in spec["loaders"]:
            continue
        job = seed.seed_scenario(directory / f"{spec['id']}.sqlite", spec)
        data = load_comparison_input(job.repository(), corpus_id=job.corpus_id, index_config_key=job.index_config_key)
        cases.append(Case(f"{spec['id']}/engine2_seed", "engine2_seed", data,
                          scenario_expected(spec, seed.engine2_version), seed.engine2_version, job))
    return cases


# --- expected outputs, expanded from the dataset conventions -------------------------------------

_ABSTRACT_TOKEN = re.compile(r"abstract@(?P<study>[^/]+)/(?P<version>[^:]+):(?P<start>\d+):(?P<end>\d+)")


def resolve_abstract_tokens(spec: dict, map_version) -> dict:
    """Dataset convention `abstract_evidence` (engine3-scenarios-v2): an evidence entry
    `abstract@<study>/<version>:<start>:<end>` stands for the adapter's identity of that span of the
    version's abstract. Returns a copy of the scenario with every token replaced."""
    abstracts = {(study["study_id"], version["version_id"]): version.get("abstract")
                 for study in spec["studies"] for version in study["versions"]}

    def resolve(value):
        if isinstance(value, str):
            match = _ABSTRACT_TOKEN.fullmatch(value)
            if match is None:
                return value
            abstract = abstracts[(match["study"], match["version"])]
            return stable_key("abstract-span", match["study"], map_version(match["version"]),
                              sha256(abstract.encode()).hexdigest(), int(match["start"]), int(match["end"]))
        if isinstance(value, list):
            return [resolve(item) for item in value]
        if isinstance(value, dict):
            return {key: resolve(item) for key, item in value.items()}
        return value

    return {**spec, "expected": resolve(spec["expected"])}


def expected_edge(raw, map_version) -> tuple:
    """An edge is [relation, source, target, claim_id, polarity, version, evidence] with an optional
    eighth element, its tier (default `verified`)."""
    if isinstance(raw, dict):
        raw = [raw["relation"], raw["source"], raw["target"], raw["claim_id"], raw["polarity"], raw["version_id"],
               raw["evidence_ids"], raw.get("tier", "verified")]
    relation, source, target, claim_id, polarity, version, evidence, *tier = raw
    return (relation, source, target, claim_id, polarity, map_version(version), tuple(evidence),
            tier[0] if tier else "verified")


def expected_count(raw) -> tuple:
    if isinstance(raw, dict):
        raw = [raw["dimension"], raw["key"], raw["supported_studies"], raw["explicit_negative_studies"]]
    dimension, key, supported, negative = raw
    return (dimension, key, tuple(supported), tuple(negative))


def expected_conflict(raw: dict, map_version) -> dict:
    values = {key: raw[key] for key in CONFLICT_FIELDS}
    values["version_a"], values["version_b"] = map_version(raw["version_a"]), map_version(raw["version_b"])
    return values


def expected_label(raw: dict) -> tuple:
    return (raw["anchor_claim_id"], raw["dimension"], raw["raw"], raw["canonical"], raw["rule"],
            raw.get("alias_entry_id"))


def expected_cell(raw: dict, map_version, values: dict, version_ids: list[str]) -> dict:
    """Dataset conventions `expected_cells`, `original_values` and `version_states`."""
    claims = []
    for item in raw.get("claims", []):
        if isinstance(item, dict):
            item = [item["claim_id"], item["version_id"], item["polarity"], item["primary"], item["duplicate_of"]]
        claim_id, version, polarity, primary, duplicate = item
        claims.append([claim_id, map_version(version), polarity, primary, duplicate])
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
    return {"status": status, "version_id": map_version(raw["version_id"]) if raw.get("version_id") else None,
            "claims": claims, "original_values": list(original), "evidence_ids": list(raw.get("evidence_ids", [])),
            "challenged": raw.get("challenged", False), "cross_version_tension": raw.get("cross_version_tension", False),
            "reason": raw.get("reason"), "audit_claim_ids": list(raw.get("audit_claim_ids", [])),
            "examined_passage_ids": list(raw.get("examined_passage_ids", [])),
            "observations": [[map_version(version), start, quote] for version, start, quote in raw.get("observations", [])],
            "field_state": raw.get("field_state"), "evidence_level": raw.get("evidence_level"), "version_states": states}


def expected_row(raw: dict, map_version, values: dict, default_cell) -> dict:
    versions = []
    for item in raw["versions"]:
        version, roles = (item["version_id"], item["roles"]) if isinstance(item, dict) else item
        versions.append([map_version(version), list(roles)])
    version_ids = [item[0] for item in versions]
    cells = {}
    for name in FIELDS:
        cell = raw.get("all_cells") or raw.get("cells", {}).get(name)
        if cell is None:
            if default_cell is None:
                raise ValueError(f"{raw['study_id']}.{name} has no expectation")
            cell = default_cell(raw["study_id"], name)
        cells[name] = expected_cell(cell, map_version, values, version_ids)
    row = {"display_version_id": map_version(raw["display_version_id"]), "versions": versions,
           "ambiguous_with": list(raw.get("ambiguous_with", [])), "cells": cells}
    if "title" in raw:
        row["title"] = raw["title"]
    return row


def scenario_rows(spec: dict, map_version) -> dict:
    tiers = spec["expected"]["tiers"]
    fields, values, profiled, ids = {}, {}, set(), {}
    for study in spec["studies"]:
        own = []
        for item in study.get("claims", []):
            fields[item["claim_id"]], values[item["claim_id"]] = item["field"], item["value"]
            own.append(item["claim_id"])
        for item in study.get("on_demand", []):
            fields[item["request_id"]], values[item["request_id"]] = item["field"], item.get("claim")
            own.append(item["request_id"])
        ids[study["study_id"]] = own
        if study.get("profile") or study.get("profiles"):
            profiled.add(study["study_id"])

    def default_cell(study_id: str, field: str) -> dict:
        # Dataset convention `default_expected_cell`: only studies with a profile have defaults.
        if study_id not in profiled:
            raise ValueError(f"{spec['id']}: {study_id}.{field} has no expectation")
        return {"status": "insufficient_evidence", "reason": "outside_scenario_scope",
                "audit_claim_ids": sorted(item for item in ids[study_id]
                                          if fields[item] == field and tiers[item][0] != "verified")}

    return {row["study_id"]: expected_row(row, map_version, values, default_cell) for row in spec["expected"]["rows"]}


# --- emitted outputs in the same shape -----------------------------------------------------------

def actual_cell(cell) -> dict:
    return {"status": cell.status, "version_id": cell.version_id,
            "claims": [[item.claim_id, item.version_id, item.polarity, item.primary, item.duplicate_of]
                       for item in cell.claims],
            "original_values": list(cell.original_values), "evidence_ids": list(cell.evidence_ids),
            "challenged": cell.challenged, "cross_version_tension": cell.cross_version_tension, "reason": cell.reason,
            "audit_claim_ids": list(cell.audit_claim_ids), "examined_passage_ids": list(cell.examined_passage_ids),
            "observations": [[item.version_id, item.span.start, item.span.quote] for item in cell.observations],
            "field_state": cell.field_state.status if cell.field_state else None,
            "evidence_level": cell.evidence_level, "version_states": dict(cell.version_states)}


def actual_row(row) -> dict:
    return {"display_version_id": row.display_version_id, "title": row.title,
            "versions": [[item.version_id, list(item.roles)] for item in row.versions],
            "ambiguous_with": list(row.ambiguous_with),
            "cells": {name: actual_cell(cell) for name, cell in row.cells.items()}}


def edge_tuple(edge) -> tuple:
    return (edge.relation, edge.source_id, edge.target_id, edge.claim_id, edge.polarity, edge.version_id,
            tuple(edge.evidence_ids), edge.tier)


def actual_conflict(pair) -> dict:
    values = pair.model_dump(mode="json")
    return {key: values[key] for key in CONFLICT_FIELDS}


def included(entry: str, diagnostics) -> bool:
    """A `diagnostics_include` entry matches exactly or as a `:`-delimited prefix."""
    return any(item == entry or item.startswith(entry + ":") for item in diagnostics)


def literally_anchored(raw: str, quote: str) -> bool:
    """Independent check that a label's raw text occurs as a whole phrase in its anchor quote."""
    def fold(text):
        return unicodedata.normalize("NFKC", text).translate(_DASHES).casefold()

    needle = fold(raw).strip()
    return bool(needle) and re.search(r"(?<!\w)" + re.escape(needle) + r"(?!\w)", fold(quote)) is not None


def engine2_state(data, study_id: str, field: str) -> str:
    """The Engine 2 state a cell is mapped from (§7.3): a gate-verified claim, else each version's
    availability / profile extraction / profile label / screening label."""
    study = next(item for item in data.studies if item.study_id == study_id)
    if any(item.tier == "verified" and item.field == field for item in study.claims):
        return "verified_claim"
    states = []
    for version in study.versions:
        extraction = version.extractions.get(field)
        label = version.field_states.get(field)
        screening = version.screening_states.get(field)
        states.append("/".join((version.availability or "no_source",
                                f"extraction={extraction.status if extraction else '-'}",
                                f"label={label.status if label else '-'}",
                                f"screening={screening.status if screening else '-'}")))
    return " + ".join(sorted(states))


# --- scoring -------------------------------------------------------------------------------------

def precision_recall(emitted: set, expected: set) -> dict:
    hit = len(emitted & expected)
    return {"emitted": len(emitted), "expected": len(expected), "true_positives": hit,
            "precision": hit / len(emitted) if emitted else 1.0,
            "recall": hit / len(expected) if expected else 1.0}


def assemble_unvalidated(engine: ComparisonEngine, data):
    """`assemble` without its built-in invariant gate, so violations are counted rather than raised."""
    with patch.object(engine_module, "validate", lambda *_: None):
        return engine.assemble(data)


def score_case(case: Case, snapshot, table: AliasTable) -> dict:
    expected, data = case.expected, case.data
    result = {"case": case.case_id, "invariant_violations": violations(snapshot, data, table)}

    # Matrix: one entry per (study, field) in either the expected or the emitted rows.
    actual = {row.study_id: actual_row(row) for row in snapshot.matrix.rows}
    cells = status_ok = exact = 0
    misses, confusion, mapping = [], Counter(), Counter()
    for study_id in sorted(set(actual) | set(expected["rows"])):
        want, got = expected["rows"].get(study_id), actual.get(study_id)
        for name in FIELDS:
            cells += 1
            want_cell = want["cells"][name] if want else None
            got_cell = got["cells"][name] if got else None
            want_status = want_cell["status"] if want_cell else "<no row>"
            got_status = got_cell["status"] if got_cell else "<no row>"
            confusion[(want_status, got_status)] += 1
            if got_cell is not None:
                mapping[(engine2_state(data, study_id, name), got_status)] += 1
            status_ok += want_status == got_status
            if want_cell is not None and want_cell == got_cell:
                exact += 1
            else:
                misses.append(f"{study_id}.{name}")
        if want and got:
            row_got = {key: value for key, value in got.items() if key != "cells" and (key != "title" or "title" in want)}
            row_want = {key: value for key, value in want.items() if key != "cells"}
            if row_got != row_want:
                misses.append(f"{study_id}.<row>")
    result["matrix"] = {"cells": cells, "status_correct": status_ok, "cells_exact": exact,
                        "rows_match": sorted(actual) == sorted(expected["rows"]), "misses": sorted(set(misses))}
    result["confusion"] = confusion
    result["status_mapping"] = mapping

    emitted_edges = {edge_tuple(item) for item in snapshot.edges}
    expected_edges = set(expected["edges"])
    if len(expected_edges) != len(expected["edges"]):
        raise ValueError(f"{case.case_id}: duplicate expected edge")
    result["edges"] = {**precision_recall(emitted_edges, expected_edges),
                       "missed": sorted(map(list, expected_edges - emitted_edges)),
                       "unexpected": sorted(map(list, emitted_edges - expected_edges))}
    if "nodes" in expected:
        result["nodes_exact"] = [item.node_id for item in snapshot.nodes] == expected["nodes"]

    counts = [(item.dimension, item.key, tuple(item.supported_studies), tuple(item.explicit_negative_studies))
              for item in snapshot.support_counts]
    result["support_counts_exact"] = counts == expected["support_counts"]

    def order(items):
        return sorted(items, key=lambda item: (item["claim_a"], item["claim_b"]))

    got_pairs = [actual_conflict(item) for item in snapshot.conflicts]
    result["conflicts_exact"] = order(got_pairs) == order(expected["conflicts"])
    emitted = {(item["kind"], frozenset((item["claim_a"], item["claim_b"]))) for item in got_pairs}
    wanted = {(item["kind"], frozenset((item["claim_a"], item["claim_b"]))) for item in expected["conflicts"]}
    truth = wanted | {(item["kind"], frozenset((item["claim_a"], item["claim_b"])))
                      for item in expected["known_recall_misses"] if item["kind"] in CONFLICT_KINDS}
    result["conflict_pairs"] = {"emitted": emitted, "expected": wanted, "ground_truth": truth}

    result["unknown_summary_exact"] = snapshot.unknown_summary.model_dump() == expected["unknown_summary"]
    tiers = {item.claim_id: [item.tier, list(item.tier_reasons)] for study in data.studies for item in study.claims}
    result["tiers_exact"] = tiers == expected["tiers"]
    result["tier_counts"] = Counter(item[0] for item in tiers.values())
    if "handoff_discrepancies" in expected:
        found = [[item.study_id, item.version_id, item.field, list(item.reasons)]
                 for item in snapshot.handoff_discrepancies]
        result["handoff_discrepancies_exact"] = found == expected["handoff_discrepancies"]
    result["diagnostics_missing"] = [entry for entry in expected["diagnostics_include"]
                                     if not included(entry, snapshot.diagnostics)]

    gaps = []
    for item in expected["gap_checks"]:
        check = gap_check(snapshot, item["study_id"], case.map_version(item["version_id"]), tuple(item["fields"]),
                          item["kind"])
        reason_ok = (item["reason_contains"] in (check.reason or "") if "reason_contains" in item
                     else check.reason == item.get("reason"))
        gaps.append({"study_id": item["study_id"], "kind": item["kind"], "expected": item["strength"],
                     "emitted": check.strength,
                     "exact": check.strength == item["strength"] and check.validator == item["validator"] and reason_ok})
    result["gap_checks"] = gaps

    claims = {item.claim_id: item for study in data.studies for item in study.claims}
    label_rows = []
    for label in snapshot.labels:
        claim = claims.get(label.anchor_claim_id)
        quote = next((item.quote for item in (claim.citations if claim else ())
                      if item.evidence_id == label.anchor_evidence_id and item.resolved), None)
        label_rows.append({"key": (label.anchor_claim_id, label.dimension, label.raw, label.canonical, label.rule,
                                   label.alias_entry_id),
                           "anchored": quote is not None and literally_anchored(label.raw, quote)})
    result["labels_unanchored"] = sorted(row["key"][0] + ":" + row["key"][1] for row in label_rows if not row["anchored"])
    if "labels" in expected:
        emitted_labels = {row["key"] for row in label_rows}
        anchored = {row["key"] for row in label_rows if row["anchored"]}
        wanted_labels = set(expected["labels"])
        result["labels_exact"] = sorted(emitted_labels) == expected["labels"]
        result["entity_labels"] = {
            "emitted": len(emitted_labels), "expected": len(wanted_labels),
            "anchored_and_expected": len(anchored & wanted_labels),
            "missed": sorted(map(list, wanted_labels - emitted_labels)),
            "known_misses": [item for item in expected["known_recall_misses"] if item["kind"] == "entity_label"]}
    return result


def aggregation_metrics(scenarios: dict) -> dict:
    """The frozen R9 cases: distinct-study aggregation of gap checks."""
    wrong = []
    for case in scenarios["gap_aggregation_cases"]:
        checks = [GapCheck(study_id=study, version_id=version, fields=("findings",), kind="hypothesis",
                           strength=strength,
                           validator="paper_handoff" if strength in {"verified_basis", "tentative"} else None,
                           reason=None if strength in {"verified_basis", "tentative"} else "fixture")
                  for study, version, strength in case["checks"]]
        if aggregate_gap_support(checks) != case["expected"]:
            wrong.append(case["id"])
    return {"checked": len(scenarios["gap_aggregation_cases"]), "wrong": wrong}


def normalization_metrics(dataset: dict) -> dict:
    def merged(pair):
        return (normalize(pair["a"], pair["dimension"], ALIAS_TABLE).canonical
                == normalize(pair["b"], pair["dimension"], ALIAS_TABLE).canonical)

    pairs = dataset["pairs"]
    merges = [pair for pair in pairs if merged(pair)]
    positives = [pair for pair in pairs if pair["same"]]
    covered = [pair for pair in positives if pair["covered_by"] == "alias_table"]
    guards = []
    for case in dataset["guard_cases"]:
        if "dimension_scoping" in case:
            scoped = case["dimension_scoping"]
            ok = normalize(scoped["raw"], scoped["dimension"], ALIAS_TABLE).canonical == case["expected_canonical"]
        else:
            entries = [AliasEntry(item["entry_id"], item["dimension"], item["canonical"], tuple(item["aliases"]),
                                  item.get("rationale", "")) for item in case.get("entries", [case.get("entry")])]
            try:
                load_alias_table(entries)
                ok = case["expected"] != "rejected"
            except AliasTableError:
                ok = case["expected"] == "rejected"
        guards.append({"id": case["id"], "ok": ok})
    return {
        "pairs": len(pairs), "same_true": len(positives), "same_false": len(pairs) - len(positives),
        "merges": len(merges), "false_merges": sorted(pair["id"] for pair in merges if not pair["same"]),
        "merge_precision": sum(pair["same"] for pair in merges) / len(merges) if merges else 1.0,
        "merge_recall": sum(merged(pair) for pair in positives) / len(positives) if positives else 1.0,
        "alias_covered_pairs": len(covered),
        "merge_recall_alias_covered": (sum(merged(pair) for pair in covered) / len(covered)) if covered else 1.0,
        "known_under_merges": sorted(pair["id"] for pair in positives if not merged(pair)),
        "v1_expectation_disagreements": sorted(pair["id"] for pair in pairs
                                               if merged(pair) != (pair["v1_expected"] == "merge")),
        "guard_cases": len(guards), "guard_case_failures": [item["id"] for item in guards if not item["ok"]],
    }


# --- layer 1: determinism and immutability -------------------------------------------------------

def payload_digest(snapshot) -> str:
    return sha256(snapshot_payload(snapshot).encode()).hexdigest()


def seeded_build_digest(database: Path, ids: dict, corpus_id: str, index_config_key: str) -> str:
    repo = AcquisitionRepository(JobRepository(database), JobIds(**ids))
    return payload_digest(ComparisonEngine().build(repo, corpus_id, index_config_key))


def digests_for_manifest(manifest: dict) -> dict:
    """The `digests` suite, run in a subprocess under another PYTHONHASHSEED."""
    seed, direct = fixture_loaders()
    found = {case.case_id: payload_digest(ComparisonEngine().assemble(case.data)) for case in direct_cases(seed, direct)}
    for case_id, item in manifest["seeded"].items():
        found[case_id] = seeded_build_digest(Path(item["database"]), item["ids"], item["corpus_id"],
                                             item["index_config_key"])
    return found


def determinism(cases: list[Case], directory: Path) -> dict:
    """Two builds in this process and one in each subprocess must give the same payload digest."""
    in_process, manifests = {}, {seed: {"seeded": {}} for seed in SUBPROCESS_HASH_SEEDS}
    replay_writes = []
    for case in cases:
        if case.job is None:
            first = payload_digest(ComparisonEngine().assemble(case.data))
            second = payload_digest(ComparisonEngine().assemble(case.data))
            in_process[case.case_id] = [first, second]
            continue
        ids = case.job.ids.model_dump()
        args = (case.job.corpus_id, case.job.index_config_key)
        copies = []
        for name in ("a", "b", *SUBPROCESS_HASH_SEEDS):
            target = directory / f"{case.case_id.replace('/', '_')}.{name}.sqlite"
            backup(case.job.database, target)
            copies.append(target)
        first = seeded_build_digest(copies[0], ids, *args)
        before = file_digest(copies[0])
        replay = seeded_build_digest(copies[0], ids, *args)
        replay_writes.append(file_digest(copies[0]) != before)
        in_process[case.case_id] = [first, replay, seeded_build_digest(copies[1], ids, *args)]
        for seed, target in zip(SUBPROCESS_HASH_SEEDS, copies[2:]):
            manifests[seed]["seeded"][case.case_id] = {"database": str(target), "ids": ids, "corpus_id": args[0],
                                                       "index_config_key": args[1]}
    subprocesses = {}
    for seed, manifest in manifests.items():
        path = directory / f"manifest-{seed}.json"
        path.write_text(json.dumps(manifest), encoding="utf-8")
        env = {**os.environ, "PYTHONHASHSEED": seed, "PYTHONPATH": str(ROOT / "src")}
        done = subprocess.run([sys.executable, "-m", "research_gap.comparison_evaluation", "--suite", "digests",
                               "--manifest", str(path)], capture_output=True, text=True, env=env, cwd=ROOT,
                              timeout=1800)
        if done.returncode != 0:
            raise RuntimeError(f"digest subprocess failed: {done.stderr[-2000:]}")
        subprocesses[seed] = json.loads(done.stdout)
    differing = sorted(case_id for case_id, digests in in_process.items()
                       if len({*digests, *(found.get(case_id) for found in subprocesses.values())}) != 1)
    return {"cases": len(in_process), "builds_per_case": "2 in process (seeded: build, replay, build on a copy) "
                                                         f"+ 1 per subprocess, PYTHONHASHSEED in {list(SUBPROCESS_HASH_SEEDS)}",
            "parent_pythonhashseed": os.environ.get("PYTHONHASHSEED", "random"),
            "differing_cases": differing, "replays_that_wrote": sum(replay_writes), "identical": not differing}


def scratch_job(directory: Path, corpora: dict[str, list[str]]) -> AcquisitionRepository:
    """A scratch Engine 2 job whose corpus_snapshots hold the given corpora, for direct inputs."""
    jobs = JobRepository(directory / "direct-scope.sqlite")
    jobs.initialize()
    ids = jobs.submit(SubmitResearch(idea="engine3 evaluation scratch scope"))
    repo = AcquisitionRepository(jobs, ids)  # creates corpus_snapshots
    with jobs.write() as db:
        for corpus_id, documents in corpora.items():
            db.execute("INSERT INTO corpus_snapshots VALUES (?, ?, ?, ?)",
                       (ids.session_id, ids.job_id, corpus_id, json.dumps(sorted(documents))))
    return repo


def stored_row(path: Path, snapshot_id: str) -> tuple:
    with contextlib.closing(sqlite3.connect(path)) as db:
        return db.execute("SELECT sequence, payload_sha256, payload FROM comparison_snapshots WHERE snapshot_id=?",
                          (snapshot_id,)).fetchone()


def immutability(seed, direct, directory: Path) -> dict:
    checks = {}
    # 1. edge-latency (dataset `replay_and_evolution`), committed through the real repository.
    inputs = {corpus: direct.edge_latency_input(corpus) for corpus in EDGE_LATENCY_CORPORA}
    repo = scratch_job(directory, {corpus: list(data.document_ids) for corpus, data in inputs.items()})
    scoped = {corpus: data.model_copy(update={"session_id": repo.ids.session_id, "job_id": repo.ids.job_id})
              for corpus, data in inputs.items()}
    store, path = ComparisonRepository(repo), repo.jobs.path
    start = store.commit(ComparisonEngine().assemble(scoped["starting-v1"]))
    original = stored_row(path, start.snapshot_id)
    expanded = store.commit(ComparisonEngine().assemble(scoped["expanded-v2"]))
    checks["edge_latency_each_corpus_has_sequence_1"] = (start.sequence, expanded.sequence) == (1, 1)
    checks["edge_latency_starting_unchanged_after_expanded"] = stored_row(path, start.snapshot_id) == original
    before = file_digest(path)
    replay = store.commit(ComparisonEngine().assemble(scoped["starting-v1"]))
    checks["edge_latency_replay_returns_stored_with_zero_writes"] = replay == start and file_digest(path) == before
    changed = ComparisonEngine(table=AliasTable(ALIAS_TABLE_V1[1:]))
    second = store.commit(changed.assemble(scoped["starting-v1"]))
    checks["edge_latency_config_change_is_sequence_2"] = (second.sequence, second.snapshot_id != start.snapshot_id) == (2, True)
    checks["edge_latency_starting_unchanged_after_config_change"] = (
        stored_row(path, start.snapshot_id) == original and store.get(start.snapshot_id) == start)
    with contextlib.closing(sqlite3.connect(path)) as db:
        try:
            db.execute("UPDATE comparison_snapshots SET payload_sha256='x' WHERE snapshot_id=?", (start.snapshot_id,))
            checks["update_is_blocked"] = False
        except sqlite3.DatabaseError as error:
            checks["update_is_blocked"] = "immutable" in str(error)

    # 2. sc13 through the full engine: the one-document corpus, then the corpus grows.
    job = seed.seed_scenario(directory / "sc13-evolution.sqlite", seed.scenario("sc13-different-conditions"))
    with contextlib.closing(sqlite3.connect(job.database)) as db:
        corpora = [row[0] for row in db.execute("SELECT corpus_id FROM corpus_snapshots ORDER BY length(document_ids)")]
    smaller = next(item for item in corpora if item != job.corpus_id)
    first = ComparisonEngine().build(job.repository(), smaller, job.index_config_key)
    original = stored_row(job.database, first.snapshot_id)
    ComparisonEngine().build(job.repository(), job.corpus_id, job.index_config_key)
    checks["engine2_smaller_corpus_unchanged_after_growth"] = stored_row(job.database, first.snapshot_id) == original

    # 3. sc08 through the full engine: a later on-demand result is a new input for the same corpus.
    spec = deepcopy(seed.scenario("sc08-on-demand-results"))
    study = spec["studies"][0]
    later = next(item for item in study["on_demand"] if item["request_id"] == "sc08-od-verified")
    study["on_demand"] = [item for item in study["on_demand"] if item is not later]
    job = seed.seed_scenario(directory / "sc08-evolution.sqlite", spec)
    first = ComparisonEngine().build(job.repository(), job.corpus_id, job.index_config_key)
    original = stored_row(job.database, first.snapshot_id)
    seed.add_on_demand_result(job, study, later)
    second = ComparisonEngine().build(job.repository(), job.corpus_id, job.index_config_key)
    checks["engine2_input_change_is_sequence_2"] = (second.sequence, second.input_digest != first.input_digest) == (2, True)
    checks["engine2_first_snapshot_unchanged_after_input_change"] = (
        stored_row(job.database, first.snapshot_id) == original
        and ComparisonRepository(job.repository()).get(first.snapshot_id) == first)
    return {"checks": checks, "unchanged": all(checks.values())}


def commit_round_trips(cases: list[Case], directory: Path) -> dict:
    """A committed snapshot reads back equal to the assembled one, apart from its sequence."""
    failed = []
    for case in cases:
        if case.job is None:
            continue
        target = directory / f"{case.case_id.replace('/', '_')}.roundtrip.sqlite"
        backup(case.job.database, target)
        repo = AcquisitionRepository(JobRepository(target), case.job.ids)
        stored = ComparisonEngine().build(repo, case.job.corpus_id, case.job.index_config_key)
        if stored.model_copy(update={"sequence": None}) != ComparisonEngine().assemble(case.data):
            failed.append(case.case_id)
    return {"cases": sum(case.job is not None for case in cases), "failed": failed}


# --- the fixtures suite --------------------------------------------------------------------------

def git_state() -> dict:
    def run(*args):
        try:
            return subprocess.run(["git", *args], capture_output=True, text=True, cwd=ROOT, timeout=30).stdout.strip()
        except (OSError, subprocess.SubprocessError):
            return None
    status = run("status", "--porcelain")
    return {"commit": run("rev-parse", "HEAD"), "working_tree_clean": (not status) if status is not None else None}


def gate(required, actual, passed: bool) -> dict:
    return {"required": required, "actual": actual, "passed": bool(passed)}


def summarize(scored: list[dict], normalization: dict, layer1: dict, aggregation: dict) -> dict:
    total = lambda key: sum(item["matrix"][key] for item in scored)  # noqa: E731
    cells = total("cells")
    edges = {key: sum(item["edges"][key] for item in scored) for key in ("emitted", "expected", "true_positives")}
    confusion, mapping, tier_counts = Counter(), Counter(), Counter()
    for item in scored:
        confusion.update(item["confusion"])
        mapping.update(item["status_mapping"])
        tier_counts.update(item["tier_counts"])
    off_diagonal = {f"{want} -> {got}": count for (want, got), count in sorted(confusion.items()) if want != got}
    conflict_emitted = conflict_correct = conflict_expected = conflict_found = truth = truth_found = 0
    conflict_misses = []
    for item in scored:
        pairs = item["conflict_pairs"]
        conflict_emitted += len(pairs["emitted"])
        conflict_correct += len(pairs["emitted"] & pairs["expected"])
        conflict_expected += len(pairs["expected"])
        conflict_found += len(pairs["expected"] & pairs["emitted"])
        truth += len(pairs["ground_truth"])
        truth_found += len(pairs["ground_truth"] & pairs["emitted"])
        conflict_misses += [{"case": item["case"], "kind": kind, "claims": sorted(claims)}
                            for kind, claims in sorted(pairs["ground_truth"] - pairs["emitted"],
                                                       key=lambda pair: (pair[0], sorted(pair[1])))]
    labelled = [item for item in scored if "entity_labels" in item]
    label_emitted = sum(item["entity_labels"]["emitted"] for item in labelled)
    label_hits = sum(item["entity_labels"]["anchored_and_expected"] for item in labelled)
    label_expected = sum(item["entity_labels"]["expected"] for item in labelled)
    gap_checks = [check for item in scored for check in item["gap_checks"]]
    exact = lambda key: [item["case"] for item in scored if key in item and not item[key]]  # noqa: E731
    violations_found = {item["case"]: item["invariant_violations"] for item in scored if item["invariant_violations"]}

    metrics = {
        "layer_1_faithfulness": {
            "invariant_violations": violations_found,
            "cases_checked": len(scored),
            "replay_determinism": layer1["determinism"],
            "snapshot_immutability": layer1["immutability"],
            "commit_round_trip": layer1["round_trip"],
        },
        "layer_2_golden_accuracy": {
            "matrix_cells": cells,
            "matrix_status_accuracy": total("status_correct") / cells,
            "matrix_cell_exact_accuracy": total("cells_exact") / cells,
            "matrix_misses": {item["case"]: item["matrix"]["misses"] for item in scored if item["matrix"]["misses"]},
            "rows_mismatched": [item["case"] for item in scored if not item["matrix"]["rows_match"]],
            "edges": {**edges, "precision": edges["true_positives"] / edges["emitted"] if edges["emitted"] else 1.0,
                      "recall": edges["true_positives"] / edges["expected"] if edges["expected"] else 1.0,
                      "misses": {item["case"]: {"missed": item["edges"]["missed"],
                                                "unexpected": item["edges"]["unexpected"]}
                                 for item in scored if item["edges"]["missed"] or item["edges"]["unexpected"]}},
            "nodes_mismatched": exact("nodes_exact"),
            "support_counts_mismatched": exact("support_counts_exact"),
            "conflicts_mismatched": exact("conflicts_exact"),
            "unknown_summary_mismatched": exact("unknown_summary_exact"),
            "claim_tiers_mismatched": exact("tiers_exact"),
            "handoff_discrepancies_mismatched": exact("handoff_discrepancies_exact"),
            "labels_mismatched": exact("labels_exact"),
            "diagnostics_missing": {item["case"]: item["diagnostics_missing"] for item in scored
                                    if item["diagnostics_missing"]},
            "gap_checks": {"checked": len(gap_checks), "exact": sum(check["exact"] for check in gap_checks),
                           "strengths": dict(sorted(Counter(check["emitted"] for check in gap_checks).items()))},
            "gap_aggregation": aggregation,
            "claim_tier_distribution": dict(sorted(tier_counts.items())),
        },
        "layer_3_component_accuracy": {
            "normalization": normalization,
            "entity_anchoring": {
                "cases_with_complete_label_lists": len(labelled), "emitted": label_emitted, "expected": label_expected,
                "precision": label_hits / label_emitted if label_emitted else 1.0,
                "recall": label_hits / label_expected if label_expected else 1.0,
                "missed": {item["case"]: item["entity_labels"]["missed"] for item in labelled
                           if item["entity_labels"]["missed"]},
                "known_recall_misses": [{"case": item["case"], **miss} for item in labelled
                                        for miss in item["entity_labels"]["known_misses"]],
                "labels_not_literally_anchored": {item["case"]: item["labels_unanchored"] for item in scored
                                                  if item["labels_unanchored"]},
            },
            "conflicts": {
                "emitted": conflict_emitted, "expected": conflict_expected,
                "precision": conflict_correct / conflict_emitted if conflict_emitted else 1.0,
                "recall_against_v1_expectations": conflict_found / conflict_expected if conflict_expected else 1.0,
                "ground_truth_pairs": truth,
                "recall_against_ground_truth": truth_found / truth if truth else 1.0,
                "misses": conflict_misses,
            },
            "status_mapping": {
                "confusion_expected_to_emitted": {f"{want} -> {got}": count
                                                  for (want, got), count in sorted(confusion.items())},
                "off_diagonal": off_diagonal,
                "engine2_state_to_engine3_status": {f"{state} => {status}": count
                                                    for (state, status), count in sorted(mapping.items())},
            },
        },
    }
    l2 = metrics["layer_2_golden_accuracy"]
    l3 = metrics["layer_3_component_accuracy"]
    gates = {
        "INV-01..INV-11 on every case": gate("0 violations", sum(map(len, violations_found.values())),
                                             not violations_found),
        "replay determinism": gate("identical", layer1["determinism"]["differing_cases"],
                                   layer1["determinism"]["identical"] and not layer1["determinism"]["replays_that_wrote"]),
        "snapshot immutability": gate("unchanged", layer1["immutability"]["checks"], layer1["immutability"]["unchanged"]),
        "commit round trip": gate("stored equals assembled", layer1["round_trip"]["failed"],
                                  not layer1["round_trip"]["failed"]),
        "matrix status accuracy": gate(1.0, l2["matrix_status_accuracy"], l2["matrix_status_accuracy"] == 1.0),
        "matrix cell exact accuracy": gate(1.0, l2["matrix_cell_exact_accuracy"],
                                           l2["matrix_cell_exact_accuracy"] == 1.0 and not l2["rows_mismatched"]),
        "edge precision": gate(1.0, l2["edges"]["precision"], l2["edges"]["precision"] == 1.0),
        "edge recall": gate(1.0, l2["edges"]["recall"], l2["edges"]["recall"] == 1.0),
        "nodes, support counts and conflicts exact": gate(
            "exact", l2["nodes_mismatched"] + l2["support_counts_mismatched"] + l2["conflicts_mismatched"],
            not (l2["nodes_mismatched"] or l2["support_counts_mismatched"] or l2["conflicts_mismatched"])),
        "gap checks and aggregation exact": gate(
            "exact", {"checks": f"{l2['gap_checks']['exact']}/{l2['gap_checks']['checked']}",
                      "aggregation_wrong": aggregation["wrong"]},
            l2["gap_checks"]["exact"] == l2["gap_checks"]["checked"] > 0
            and aggregation["checked"] > 0 and not aggregation["wrong"]),
        "unknown summary, tiers, handoff discrepancies, labels and diagnostics exact": gate(
            "exact", l2["unknown_summary_mismatched"] + l2["claim_tiers_mismatched"]
            + l2["handoff_discrepancies_mismatched"] + l2["labels_mismatched"] + sorted(l2["diagnostics_missing"]),
            not (l2["unknown_summary_mismatched"] or l2["claim_tiers_mismatched"]
                 or l2["handoff_discrepancies_mismatched"] or l2["labels_mismatched"] or l2["diagnostics_missing"])),
        "normalization merge precision (false merges = 0)": gate(
            1.0, l3["normalization"]["merge_precision"],
            l3["normalization"]["merge_precision"] == 1.0 and not l3["normalization"]["false_merges"]),
        "normalization merge recall on alias-covered pairs": gate(
            1.0, l3["normalization"]["merge_recall_alias_covered"],
            l3["normalization"]["merge_recall_alias_covered"] == 1.0),
        "alias guard cases": gate("all as labelled", l3["normalization"]["guard_case_failures"],
                                  not l3["normalization"]["guard_case_failures"]),
        "entity anchoring precision": gate(
            1.0, l3["entity_anchoring"]["precision"],
            l3["entity_anchoring"]["precision"] == 1.0 and not l3["entity_anchoring"]["labels_not_literally_anchored"]),
        "conflict precision": gate(1.0, l3["conflicts"]["precision"], l3["conflicts"]["precision"] == 1.0),
        "status mapping confusion matrix": gate("diagonal only", l3["status_mapping"]["off_diagonal"],
                                                not l3["status_mapping"]["off_diagonal"]),
    }
    return {"gates": gates, "all_gates_passed": all(item["passed"] for item in gates.values()), "metrics": metrics}


def run_fixtures() -> dict:
    started = perf_counter()
    seed, direct = fixture_loaders()
    datasets = {}
    for name in DATASET_IDS:
        data, digest = load_dataset(name)
        if data["id"] != name or data.get("status") != "frozen":
            raise ValueError(f"{name} is not a frozen dataset")
        datasets[name] = {"sha256": digest, "frozen": data["frozen"]}
    engine = ComparisonEngine()
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        directory = Path(tmp)
        (directory / "pristine").mkdir()
        cases = direct_cases(seed, direct) + seeded_cases(seed, directory / "pristine")
        scored = [score_case(case, assemble_unvalidated(engine, case.data), engine.table) for case in cases]
        layer1 = {"determinism": determinism(cases, directory),
                  "immutability": immutability(seed, direct, directory),
                  "round_trip": commit_round_trips(cases, directory)}
    labels, _ = load_dataset("engine3-normalization-labels-v1")
    frozen = load_dataset(SCENARIOS)[0]
    summary = summarize(scored, normalization_metrics(labels), layer1, aggregation_metrics(frozen))
    scenarios = frozen["scenarios"]
    return {
        "harness_revision": HARNESS_REVISION, "suite": "fixtures", **git_state(),
        "datasets": datasets, "config_digest": engine.config_digest, "normalizer": engine.normalizer.identity,
        "cases": {"total": len(cases), "edge_latency_corpora": len(EDGE_LATENCY_CORPORA),
                  "scenarios": len(scenarios), "direct": sum(case.loader == "direct" for case in cases),
                  "engine2_seed": sum(case.loader == "engine2_seed" for case in cases)},
        **summary,
        "scope_note": ("Layers 1-3 on frozen synthetic fixtures. 'Verified' means verified by Engine 2's model "
                       "verifier as recorded in the fixtures; no live provider was called. Layer 4 (real-data "
                       "audit) is reported separately."),
        "runtime_seconds": round(perf_counter() - started, 2),
    }


# --- the real-data audit (layer 4) ---------------------------------------------------------------

def run_real_audit(database: Path, ids: JobIds, corpus_id: str) -> dict:
    from .comparison.__main__ import locked_index_config_key

    key = locked_index_config_key()
    before = file_digest(database)
    started = perf_counter()
    with TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
        copy = Path(tmp) / "audit-copy.sqlite"
        backup(database, copy)
        repo = AcquisitionRepository(JobRepository(copy), ids)
        snapshot, replayed = ComparisonEngine().run(repo, corpus_id, key)  # runs every invariant before commit
        data = load_comparison_input(repo, corpus_id=corpus_id, index_config_key=key)
        found = violations(snapshot, data, ALIAS_TABLE)
    claims = {item.claim_id: item for study in data.studies for item in study.claims}
    edges = sorted(snapshot.edges, key=lambda item: item.edge_id)
    sampled = len(edges) > REVIEW_SAMPLE
    review = sorted(random.Random(REVIEW_SEED).sample(edges, REVIEW_SAMPLE), key=lambda item: item.edge_id) \
        if sampled else edges
    return {
        "harness_revision": HARNESS_REVISION, "suite": "real-audit", **git_state(),
        "scope": {"session_id": ids.session_id, "job_id": ids.job_id, "corpus_id": corpus_id},
        "snapshot_id": snapshot.snapshot_id, "input_digest": snapshot.input_digest,
        "config_digest": snapshot.config_digest, "index_config_key": key, "replayed": replayed,
        "source_database_unchanged": file_digest(database) == before,
        "invariant_violations": found,
        "studies": len(snapshot.matrix.rows), "edges": len(edges), "conflicts": len(snapshot.conflicts),
        "claim_tiers": dict(sorted(Counter(item.tier for item in claims.values()).items())),
        "tier_reasons": dict(sorted(Counter(reason for item in claims.values() for reason in item.tier_reasons).items())),
        "cell_statuses": dict(sorted(Counter(cell.status for row in snapshot.matrix.rows
                                             for cell in row.cells.values()).items())),
        "unknown_summary": snapshot.unknown_summary.model_dump(mode="json"),
        "handoff_discrepancies": [item.model_dump(mode="json") for item in snapshot.handoff_discrepancies],
        "diagnostics": list(snapshot.diagnostics),
        "edge_review": {
            "rubric": "evaluation/datasets/README.md", "sampled": sampled,
            "sample_seed": REVIEW_SEED if sampled else None,
            "instructions": ("For each edge, judge whether the quoted evidence supports the claim and the edge's "
                             "target. Tag every rejected edge 'engine2_verifier_false_accept' or "
                             "'engine3_faithfulness_error'. Any Engine 3 faithfulness error is a blocking bug."),
            "items": [{"edge_id": edge.edge_id, "relation": edge.relation, "source_id": edge.source_id,
                       "target_id": edge.target_id, "study_id": edge.study_id, "version_id": edge.version_id,
                       "claim_id": edge.claim_id, "polarity": edge.polarity,
                       "claim_value": claims[edge.claim_id].value,
                       "evidence": [{"evidence_id": item.evidence_id, "page": item.page, "quote": item.quote}
                                    for item in claims[edge.claim_id].citations],
                       "reviewer": None, "label": None, "attribution": None} for edge in review]},
        "conflict_review": [{**actual_conflict(pair), "conflict_id": pair.conflict_id, "reviewer": None, "label": None}
                            for pair in snapshot.conflicts],
        "alias_merge_review": [{"label_id": label.label_id, "raw": label.raw, "canonical": label.canonical,
                                "dimension": label.dimension, "alias_entry_id": label.alias_entry_id,
                                "anchor_claim_id": label.anchor_claim_id, "reviewer": None, "label": None}
                               for label in snapshot.labels if label.rule == "alias_table"],
        "runtime_seconds": round(perf_counter() - started, 2),
        "scope_note": ("Read-only audit of a copy of a completed Engine 2 job. Reported separately from the "
                       "controlled fixture results. End-to-end edge support is bounded by Engine 2's model verifier."),
    }


# --- command line --------------------------------------------------------------------------------

def write_new(path: Path, result: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with path.open("x", encoding="utf-8") as file:
        json.dump(result, file, ensure_ascii=False, indent=2)
        file.write("\n")


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="Engine 3 evaluation harness (final plan §9.2)")
    parser.add_argument("--suite", choices=("fixtures", "real-audit", "digests"), required=True)
    parser.add_argument("--output", type=Path)
    parser.add_argument("--database", type=Path)
    parser.add_argument("--session-id")
    parser.add_argument("--job-id")
    parser.add_argument("--corpus-id")
    parser.add_argument("--manifest", type=Path, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if args.suite == "digests":
        if args.manifest is None:
            parser.error("digests is internal and needs --manifest")
        print(json.dumps(digests_for_manifest(json.loads(args.manifest.read_text(encoding="utf-8")))))
        return 0
    if args.output is None or args.output.exists():
        parser.error("supply a new --output path; results are never overwritten")
    if args.suite == "fixtures":
        result = run_fixtures()
    else:
        if not (args.database and args.session_id and args.job_id and args.corpus_id):
            parser.error("real-audit needs --database, --session-id, --job-id and --corpus-id")
        if not args.database.is_file():
            parser.error("the database does not exist")
        local = (ROOT / ".local").resolve()
        if local not in args.output.resolve().parents:
            parser.error("real-audit output holds paper quotes and must go under .local/")
        result = run_real_audit(args.database, JobIds(session_id=args.session_id, job_id=args.job_id), args.corpus_id)
    write_new(args.output, result)
    if args.suite == "fixtures":
        passed = result["all_gates_passed"]
    else:
        passed = not result["invariant_violations"] and result["source_database_unchanged"]
    print(json.dumps({"output": str(args.output), "passed": passed,
                      "failed_gates": [name for name, item in result.get("gates", {}).items() if not item["passed"]]}))
    return 0 if passed else 1


if __name__ == "__main__":
    sys.exit(main())
