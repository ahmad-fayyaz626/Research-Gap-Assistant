"""Load frozen Engine 3 records straight into `ComparisonInput`, without Engine 2 storage.

This is the `direct` loader for scenarios Engine 2 cannot hold (several analyzed versions, partial
parsing) and for `edge-latency-comparison-v1`, whose dual-version study is synthetic (dataset
`synthetic_notes`). It reuses the seed helpers, so every quoted passage is still checked against
its document text and every strategy C claim still passes through the real gate. Tampered or
unstored citations and on-demand results are not supported here (`direct_strategy_claims`
raises): those scenarios are Engine 2-shaped and use the seeded path.
"""

import json
from hashlib import sha256

from research_gap.acquisition.repository import stable_key
from research_gap.comparison.contracts import (CitedSpan, ComparisonInput, ScreeningObservation, StudyInput,
                                               VersionInput)
from research_gap.contracts import Extraction
from research_gap.understanding.contracts import FIELDS, FieldEvidence

from .seed import DEFAULT_FIELD, PINNED, direct_strategy_claims, load_dataset

DIRECT_SCOPE = ("direct-session", "direct-job")


def _roles(study: dict, version: dict) -> tuple[str, ...]:
    if "roles" in version:
        return tuple(sorted(version["roles"]))
    roles = {"scored"} if version["version_id"] == study.get("scored_version_id") else set()
    acquired = study.get("acquired")
    if acquired and acquired["version_id"] == version["version_id"]:
        roles.add("acquired")
    return tuple(sorted(roles))


def _document(study: dict, version: dict) -> dict | None:
    if "document" in version:
        return version["document"]
    acquired = study.get("acquired")
    return acquired if acquired and acquired["version_id"] == version["version_id"] else None


def _profile_fields(study: dict, profile: dict, claims: dict) -> dict:
    states, extractions = {}, {}
    for name in FIELDS:
        item = profile["fields"].get(name, DEFAULT_FIELD)
        status = item["extraction"]
        if status in {"supported", "explicit_negative"}:
            claim = claims[item["claim_id"]]
            extractions[name] = Extraction(study_id=study["study_id"], field=name, status=status, value=claim["value"],
                                           evidence_ids=tuple(claim["citations"]),
                                           examined_passage_ids=tuple(claim["citations"]))
        else:
            examined = item.get("examined", item.get("examined_passage_ids", ()))
            extractions[name] = Extraction(study_id=study["study_id"], field=name, status=status,
                                           examined_passage_ids=tuple(examined))
        states[name] = FieldEvidence(status=item["field_state"], evidence_level=item["evidence_level"],
                                     reason=item.get("reason"), support_verdict=item.get("support_verdict"))
    return dict(profile_status=profile["status"], evidence_source=profile["evidence_source"],
                field_states=states, extractions=extractions)


def _screening(study: dict, abstract: str) -> tuple[dict, tuple[ScreeningObservation, ...]]:
    spec = study["screening"]
    states, observations = {}, []
    digest = sha256(abstract.encode()).hexdigest()
    for name in FIELDS:
        item = spec["fields"][name]
        if item["status"] == "stated":
            span = item["span"]
            end = span["start"] + len(span["quote"])
            if abstract[span["start"]:end] != span["quote"]:
                raise ValueError("a screening span does not match the scored abstract")
            states[name] = FieldEvidence(status="stated", evidence_level="abstract")
            evidence_id = stable_key("abstract-span", study["study_id"], spec["version_id"], digest, span["start"], end)
            observations.append(ScreeningObservation(
                study_id=study["study_id"], version_id=spec["version_id"], field=name, value=item["value"],
                span=CitedSpan(evidence_id=evidence_id, kind="abstract_span", study_id=study["study_id"],
                               version_id=spec["version_id"], start=span["start"], end=end, quote=span["quote"],
                               resolved=True)))
        elif item["status"] == "not_stated_in_abstract":
            states[name] = FieldEvidence(status="not_stated_in_abstract", evidence_level="abstract",
                                         reason="no_observation_in_examined_abstract")
        else:
            states[name] = FieldEvidence(status=item["status"], evidence_level="none", reason=item["reason"])
    return dict(screening_status=spec["status"], screening_states=states), tuple(observations)


def _study(study: dict, gated: dict) -> StudyInput:
    claims = {item["claim_id"]: item for item in study.get("claims", [])}
    profiles = {item["version_id"]: item for item in (study.get("profiles") or [])}
    if study.get("profile"):
        profiles[study["profile"]["version_id"]] = study["profile"]
    versions, observations = [], ()
    for version in study["versions"]:
        roles = _roles(study, version)
        document = _document(study, version)
        values = dict(kind=version.get("kind") or "unknown", peer_reviewed=version.get("peer_reviewed"),
                      title=study.get("title"))
        if "acquired" in roles:
            values |= dict(document_id=document["document_id"], availability=document["availability"],
                           parsing=document["parsing"], source_reason=document.get("source_reason"))
            if version["version_id"] in profiles:
                values |= _profile_fields(study, profiles.pop(version["version_id"]), claims)
        screening = study.get("screening")
        if "scored" in roles and screening:
            if screening["version_id"] != version["version_id"]:
                raise ValueError("screening belongs to the scored version")
            extra, observations = _screening(study, version.get("abstract") or "")
            values |= extra
        versions.append(VersionInput(version_id=version["version_id"], roles=roles, **values))
    if profiles:
        raise ValueError("a profile names a version that was not acquired")
    return StudyInput(study_id=study["study_id"], versions=tuple(sorted(versions, key=lambda item: item.version_id)),
                      ambiguous_with=tuple(sorted(study.get("ambiguous_with", ()))),
                      claims=tuple(sorted((gated[item] for item in claims), key=lambda item: item.claim_id)),
                      observations=observations)


def direct_input(spec: dict, *, corpus_id: str | None = None) -> ComparisonInput:
    """A scenario (or scenario-shaped corpus) as a `ComparisonInput`, gated by the real gate."""
    gated = direct_strategy_claims(spec)
    studies = tuple(sorted((_study(item, gated) for item in spec["studies"]), key=lambda item: item.study_id))
    documents = tuple(sorted({item.document_id for study in studies for item in study.versions if item.document_id}))
    digest = stable_key("direct", sha256(json.dumps(spec, sort_keys=True).encode()).hexdigest())
    return ComparisonInput(session_id=DIRECT_SCOPE[0], job_id=DIRECT_SCOPE[1], corpus_id=corpus_id or spec["id"],
                           document_ids=documents, index_config_key=spec.get("index_config_key", PINNED),
                           studies=studies, input_digest=digest)


def edge_latency_spec(corpus_id: str) -> dict:
    """Bring one `edge-latency-comparison-v1` corpus to the scenario shape, copying every record."""
    data = load_dataset("edge-latency-comparison-v1")
    corpus = next(item for item in data["corpora"] if item["id"] == corpus_id)
    documents = {item["id"]: item for item in data["documents"]}
    members = {documents[item]["version_id"] for item in corpus["document_ids"]}
    studies = []
    for study in data["studies"]:
        versions = [item for item in data["versions"] if item["study_id"] == study["id"] and item["id"] in members]
        if not versions:
            continue
        ids = {item["id"] for item in versions}
        own = {item["document_id"] for item in versions}
        studies.append({
            "study_id": study["id"], "title": study["title"],
            "versions": [{"version_id": item["id"], "kind": item["kind"], "peer_reviewed": item["peer_reviewed"],
                          "roles": item["roles"],
                          "document": {"document_id": item["document_id"],
                                       **{key: value for key, value in documents[item["document_id"]].items()
                                          if key in {"availability", "parsing", "pages", "abstract"}}}}
                         for item in versions],
            "passages": [{key: item[key] for key in ("id", "kind", "document_id", "page", "start", "quote")}
                         for item in data["passages"] if item["document_id"] in own],
            "claims": [{**{key: item[key] for key in ("claim_id", "source", "version_id", "field", "subject",
                                                       "attribute", "value", "polarity", "verdict", "citations",
                                                       "possible_conflicts")},
                        "qualifiers": [[entry["name"], entry["value"]] for entry in item["qualifiers"]],
                        "clause_support": [[clause["claim"], [[span["passage_id"], span["quote"], span["qualifier"]]
                                                              for span in clause["spans"]]]
                                           for clause in item["clause_support"]]}
                       for item in data["claims"] if item["version_id"] in ids],
            "profiles": [item for item in data["profiles"] if item["version_id"] in ids]})
    return {"id": f"edge-latency-comparison-v1:{corpus_id}", "index_config_key": data["index_config_key"],
            "loaders": ["direct"], "studies": studies}


def edge_latency_input(corpus_id: str) -> ComparisonInput:
    return direct_input(edge_latency_spec(corpus_id), corpus_id=corpus_id)
