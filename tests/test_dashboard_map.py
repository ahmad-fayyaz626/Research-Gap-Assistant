"""Read-only map transitions with an isolated dashboard job."""
import json
from pathlib import Path
from tempfile import TemporaryDirectory
from time import time
from unittest import TestCase

from research_gap.dashboard.runs import Run
from research_gap.dashboard.views import progress, verification_matches
from research_gap.discovery.contracts import DiscoveryRequest
from research_gap.discovery.repository import Journal
from research_gap.jobs.contracts import SubmitResearch
from research_gap.jobs.repository import JobRepository


class MapTests(TestCase):
    def setUp(self):
        path = Path(self.enterContext(TemporaryDirectory()))
        repo = JobRepository(path / "jobs.sqlite3")
        repo.initialize()
        self.ids = repo.submit(SubmitResearch(idea="What affects retrieval accuracy?"))
        self.run = Run(path)
        self.run.update(status="running", stage="discovery", started=time())

    def test_related_studies_are_scoped_to_revision_round_and_snapshot(self):
        rows = [{"study_id": "kept"}, {"study_id": "foreign"}]
        verify = {"revisions": [{"id": "old", "gap_id": "g"}, {"id": "new", "gap_id": "g"}],
                  "rounds": [{"round_number": 1, "queries": [{"revision_id": "old", "side": "counter"}]}]}
        with self.run.repo.write() as db:
            self.assertEqual(verification_matches(db, self.ids, verify, rows), [])
            db.execute("CREATE TABLE engine2_strategy_plans(session_id,job_id,strategy,document_id,operation,payload)")
            for session, study in [("other", "foreign"), (self.ids.session_id, "kept")]:
                db.execute("""INSERT INTO engine2_strategy_plans VALUES
                    (?, ?, 'verification', '@verification', 'round:1:selection', ?)""",
                    (session, self.ids.job_id, json.dumps({"hits": {study: ["old:counter", "new:supporting"],
                                                                   "absent": ["old:counter"]}})))
            self.assertEqual(verification_matches(db, self.ids, verify, rows),
                [dict(study_id="kept", gap_id="g", revision_id="old", side="counter", round=1)])

    def test_only_recorded_requests_appear(self):
        self.assertEqual(progress(self.run)["network"], {"mode": "search", "items": []})
        repo = self.run.repo
        repo.claim()
        Journal(repo, self.ids, DiscoveryRequest(session=repo.session(self.ids), job_id=self.ids.job_id))
        with repo.write() as db:
            for number, status in enumerate(("success", "limit", "unattempted", None)):
                payload = json.dumps(dict(query=dict(terms="retrieval"), status=status,
                                          page=dict(records=[{}, {}]))) if status else None
                db.execute("""INSERT INTO discovery_attempts
                    (job_id,operation,number,kind,source,reserved_tokens,started,payload)
                    VALUES (?, 'query', ?, 'provider', 'core', 0, ?, ?)""",
                           (self.ids.job_id, number, number, payload))
        network = progress(self.run)["network"]
        self.assertEqual([s["id"] for s in network["items"]], ["core"])
        self.assertEqual([e["relation"] for e in network["items"][0]["links"]], ["2 records", "limit"])

    def test_latest_scoped_snapshot_preserves_negative_evidence(self):
        row = dict(study_id="s", title="Study", availability="full_text",
                   cells=dict(method=dict(claims=[dict(claim_id="c", value="No effect")],
                                          observations=[dict(span=dict(evidence_id="a"), value="Trial")])))
        data = dict(snapshot_id="latest", matrix=dict(rows=[row]), edges=[
            dict(study_id="s", edge_id="1", version_id="v", target_id="claim:c", claim_id="c",
                 tier="verified", polarity="explicit_negative", relation="reports", evidence_ids=["x","y"]),
            dict(study_id="s", edge_id="2", version_id="v", target_id="claim:a",
                 tier="abstract", polarity="supported", relation="uses", evidence_ids=["a"])])
        with self.run.repo.write() as db:
            db.execute("CREATE TABLE comparison_snapshots(snapshot_id,job_id,session_id,sequence,payload)")
            for seq, session, snapshot in [(1,self.ids.session_id,"old"), (2,self.ids.session_id,"latest"),
                                           (3,"other","foreign")]:
                db.execute("INSERT INTO comparison_snapshots VALUES(?,?,?,?,?)",
                           (snapshot,self.ids.job_id,session,seq,json.dumps(data) if seq == 2 else "{}"))
        network = progress(self.run)["network"]
        self.assertEqual(network["snapshot"], "latest")
        verified, abstract = network["items"][0]["links"]
        self.assertEqual((verified["label"], verified["polarity"], verified["evidence"]),
                         ("No effect", "explicit_negative", ["x", "y"]))
        self.assertEqual((abstract["label"], abstract["tier"]), ("Trial", "abstract"))
