"""A compact, deterministic view of one comparison snapshot for the decision reasoner.

Each citable record gets a short alias (`E1`, `E2`, ...) so the model never copies a long evidence
identifier. Verified claims and abstract statements are listed with their tier, value and exact
quotes; unknown fields are listed by name only and are never evidence.
"""

from ..understanding.contracts import FIELDS
from ..comparison.contracts import ABSTRACT_STATUS, FACTUAL_STATUSES, ComparisonInput, ComparisonSnapshot
from .contracts import DecisionBrief, EvidenceRef

QUOTE_CHARACTERS = 400
# Shorter quote cuts, tried in order only when the decision request would not fit the context
# (live run 11: 12 screened studies, 48 abstract items, refused as `context_limit` with 400).
QUOTE_LADDER = (QUOTE_CHARACTERS, 250, 150)


def build_brief(snapshot: ComparisonSnapshot, data: ComparisonInput, idea: str,
                studies: tuple[str, ...] = ()) -> DecisionBrief:
    """`studies`, when given, limits the brief to the screened studies (DF-01): unscreened studies
    carry no screening evidence and are reported separately, not shown to the reasoner."""
    if (data.session_id, data.job_id, data.corpus_id) != (snapshot.session_id, snapshot.job_id, snapshot.corpus_id):
        raise ValueError("the comparison input belongs to another snapshot")
    citations = {item.evidence_id: item for study in data.studies for claim in study.claims
                 for item in claim.citations if item.resolved}
    refs, unknown, titles = [], {}, {}
    for row in snapshot.matrix.rows:
        if studies and row.study_id not in studies:
            continue
        titles[row.study_id] = row.title
        missing = []
        for field in FIELDS:
            cell = row.cells[field]
            if cell.status in FACTUAL_STATUSES:
                for claim in cell.claims:
                    if claim.challenged or claim.duplicate_of:
                        continue
                    spans = [citations[item] for item in claim.evidence_ids]
                    refs.append(dict(study_id=row.study_id, version_id=claim.version_id, field=field,
                                     tier="verified", value=claim.value, evidence_ids=claim.evidence_ids,
                                     quotes=tuple(item.quote for item in spans),
                                     location=", ".join(f"p. {item.page}" if item.page else "abstract"
                                                        for item in spans)))
            elif cell.status == ABSTRACT_STATUS:
                for item in cell.observations:
                    refs.append(dict(study_id=row.study_id, version_id=item.version_id, field=field,
                                     tier="abstract", value=item.value, evidence_ids=(item.span.evidence_id,),
                                     quotes=(item.span.quote,), location="abstract"))
            else:
                missing.append(field)
        if missing:
            unknown[row.study_id] = tuple(missing)
    evidence = tuple(EvidenceRef(alias=f"E{number}", **item) for number, item in enumerate(refs, 1))
    return DecisionBrief(idea=idea, snapshot_id=snapshot.snapshot_id, evidence=evidence,
                         unknown_fields=unknown, titles=titles)


def compact_studies(payload: dict, quote_limit: int) -> dict:
    """Keep all values, tiers and IDs. Share repeated quote excerpts only within a study."""
    studies = []
    for study in payload["studies"]:
        quotes = {}
        rows = []
        for item in study["evidence"]:
            row = [item[k] for k in ("id", "field", "tier", "value")]
            if quote_limit:
                quote = item["quote"]
                if len(quote) > quote_limit:
                    quote = quote[:quote_limit].rsplit(" ", 1)[0] + "..."
                row.append(quotes.setdefault(quote, len(quotes)))
            rows.append(row)
        studies.append({**study, "evidence": rows, "quote_excerpts": list(quotes)})
    fields = ["evidence_id", "field", "tier", "value"]
    if quote_limit:
        fields.append("index_in_study_quote_excerpts_from_zero")
    return {**payload, "evidence_columns": fields, "studies": studies}


def brief_payload(brief: DecisionBrief, quote_characters: int = QUOTE_CHARACTERS) -> dict:
    """What the reasoner receives: the idea and, per study, its aliased evidence. A shorter quote
    cut only shortens the quoted context; every item keeps its full value and its alias."""
    studies = []
    for study_id, title in brief.titles.items():
        studies.append({
            "study_id": study_id, "title": title,
            "evidence": [{"id": item.alias, "field": item.field, "tier": item.tier, "value": item.value,
                          "quote": " … ".join(item.quotes)[:quote_characters]}
                         for item in brief.evidence if item.study_id == study_id],
            "unknown_fields": list(brief.unknown_fields.get(study_id, ())),
        })
    if brief.readable_versions is not None:
        for study in studies:
            version = brief.readable_versions.get(study["study_id"])
            study["readable_full_text"] = version is not None
            study["checkable_ids"] = [ref.alias for ref in brief.evidence
                                      if ref.study_id == study["study_id"] and ref.version_id == version]
    return {"idea": brief.idea, "studies": studies}
