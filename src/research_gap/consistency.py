"""Compare two saved runs without opening a network connection or printing paper text."""

import argparse
from collections import Counter
from contextlib import closing
import json
from pathlib import Path
import sqlite3


def read_run(folder):
    def load(name):
        return json.loads((folder / name).read_bytes())

    gaps = load("gaps.json" if (folder / "gaps.json").stat().st_size else "replay.json")
    scope = gaps["session_id"], gaps["job_id"]
    verify = load("verify.json") if (folder / "verify.json").exists() else None
    if verify and (verify["session_id"], verify["job_id"]) != scope:
        raise ValueError("Verification belongs to another run")
    uri = (folder / "jobs.sqlite3").resolve().as_uri() + "?mode=ro"
    with closing(sqlite3.connect(uri, uri=True)) as db:
        row = db.execute("""SELECT d.result FROM discovery_runs d JOIN jobs j ON d.job_id=j.id
                            WHERE j.session_id=? AND j.id=?""", scope).fetchone()
        if not row:
            raise ValueError("Missing matching discovery")
        discovery = json.loads(row[0])
        calls = db.execute("""SELECT id,strategy,status,elapsed,json_extract(reply,'$.error'),
                              json_extract(reply,'$.input_tokens'),json_extract(reply,'$.output_tokens')
                              FROM engine2_strategy_calls WHERE session_id=? AND job_id=? ORDER BY id""", scope)
        attempts = [dict(id=i, strategy=stage, status=status, seconds=round(t, 3) if t is not None else None,
                         error=error, input_tokens=inp, output_tokens=out)
                    for i, stage, status, t, error, inp, out in calls]
    if discovery["idea"] != gaps["idea"]:
        raise ValueError("Discovery and decision questions differ")
    return dict(idea=gaps["idea"], model=gaps["model"], studies={s["id"] for s in discovery["selected"]},
                verdict=gaps["verdict"], calls=attempts, scope=scope,
                candidates=(gaps["gaps"] or {}).get("candidates", []),
                outcomes=Counter(d["decision"]["outcome"] for d in verify["final"].values()) if verify else None)


def overlap(a, b):
    return dict(common=len(a & b), union=len(a | b),
                jaccard=round(len(a & b) / len(a | b), 4) if a or b else None)


def compare(a, b, details=False):
    if a["scope"] == b["scope"] or a["idea"].split() != b["idea"].split():
        raise ValueError("Choose distinct runs of the same question")

    def claims(run):
        return {" ".join(c["revision"]["claim"].casefold().split()) for c in run["candidates"]}

    def summary(run):
        return dict(model=run["model"], verdict=run["verdict"], candidates=len(run["candidates"]),
                    outcomes=run["outcomes"], attempts=[c for c in run["calls"]
                                                       if details or c["strategy"] == "screening_v3"])

    return dict(same_model=a["model"] == b["model"], same_verdict=a["verdict"] == b["verdict"],
                shortlist=overlap(a["studies"], b["studies"]), exact_claims=overlap(claims(a), claims(b)),
                runs=[summary(a), summary(b)])


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("first", type=Path)
    parser.add_argument("second", type=Path)
    parser.add_argument("--all-calls", action="store_true")
    args = parser.parse_args()
    print(json.dumps(compare(read_run(args.first), read_run(args.second), args.all_calls), indent=2))
