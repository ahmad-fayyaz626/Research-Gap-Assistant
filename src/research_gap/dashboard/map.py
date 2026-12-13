"""Read-only projections for the in-progress research map."""

import json
from functools import lru_cache


def comparison_map(data):
    """Keep every link tied to its original claim and evidence, including negative results."""
    studies = {}
    values = {}
    for row in data["matrix"]["rows"]:
        study = row["study_id"]
        studies[study] = dict(id=study, title=row["title"] or "Untitled study",
                              detail=row["availability"], links=[])
        for cell in row["cells"].values():
            for item in cell["observations"]:
                values[study, item["span"]["evidence_id"]] = item["value"]
            for claim in cell["claims"]:
                values[study, claim["claim_id"]] = claim["value"]

    for edge in data["edges"]:
        study = edge["study_id"]
        target = edge["target_id"]
        key = edge["evidence_ids"][0] if edge["tier"] == "abstract" else edge["claim_id"]
        label = values.get((study, key)) if target.startswith("claim:") else target
        studies[study]["links"].append(dict(
            id=edge["edge_id"], label=label or target, relation=edge["relation"],
            version=edge["version_id"], tier=edge["tier"], polarity=edge["polarity"],
            evidence=edge["evidence_ids"]))
    return dict(mode="comparison", snapshot=data["snapshot_id"], items=list(studies.values()))


@lru_cache(maxsize=8)
def saved_map(run, snapshot_id):
    with run.repo.connect() as db:
        row = db.execute("""SELECT payload FROM comparison_snapshots
                            WHERE session_id=? AND job_id=? AND snapshot_id=?""",
                         (run.ids.session_id, run.ids.job_id, snapshot_id)).fetchone()
    return comparison_map(json.loads(row[0]))


def live_map(run, db, tables, job):
    scope = (run.ids.session_id, run.ids.job_id)
    if "comparison_snapshots" in tables:
        latest = db.execute("""SELECT snapshot_id FROM comparison_snapshots
                              WHERE session_id=? AND job_id=? ORDER BY sequence DESC LIMIT 1""", scope).fetchone()
        if latest:
            return saved_map(run, latest[0])

    items = []
    if job.discovery and job.discovery.selected:
        access = {}
        if "source_documents" in tables:
            access = dict(db.execute("""SELECT study_id, json_extract(outcome, '$.document.availability')
                                       FROM source_documents WHERE session_id=? AND job_id=?""", scope))
        for paper in job.discovery.selected:
            record = next(v for v in paper.versions if v.version_id == paper.scored_version_id)
            items.append(dict(id=paper.id, title=record.title or "Untitled study",
                              detail=access.get(paper.id, "shortlisted"), links=[
                                  dict(id=v.version_id, label=v.title or v.work_id, relation=v.source,
                                       version=v.version_id, tier="version", evidence=[])
                                  for v in paper.versions]))
        return dict(mode="shortlist", items=items)

    # Show only settled attempts. The returned records may overlap across queries.
    if "discovery_attempts" not in tables:
        return dict(mode="search", items=[])
    for source, terms, status, hits, reason in db.execute("""
            SELECT source,json_extract(payload,'$.query.terms'),json_extract(payload,'$.status'),
                   json_array_length(payload,'$.page.records'),json_extract(payload,'$.reason')
            FROM discovery_attempts WHERE job_id=? AND kind='provider' AND payload IS NOT NULL
            ORDER BY started,operation,number""", (run.ids.job_id,)):
        if not terms or status == "unattempted":
            continue
        group = next((item for item in items if item["id"] == source), None)
        if group is None:
            group = dict(id=source, title=source, detail="search_provider", links=[])
            items.append(group)
        group["links"].append(dict(id=str(len(group["links"])), label=terms,
                                   relation=f"{hits} records" if status == "success" else reason or status,
                                   tier="query", evidence=[]))
    return dict(mode="search", items=items)
