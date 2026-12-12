"""M5 offline checks for live-path optimizations."""
from contextlib import redirect_stderr
import io
import json
from unittest import TestCase
from unittest.mock import patch

import httpx
import numpy as np

from research_gap.acquisition.encoder import JobEncoder
from research_gap.consistency import compare
from research_gap.discovery.planner import ModelUnavailable, OmniRoute
from research_gap.embeddings import LocalSentenceEncoder
from research_gap.gaps.contracts import GapSignal
from research_gap.gaps.literature import fallback_bundles
from research_gap.gaps.wording import incomplete
from research_gap.understanding.preliminary import balanced_width


class DemoTests(TestCase):
    def test_duplicate_vectors_keep_order_limits_and_job_isolation(self):
        def encode(texts, *, max_content_tokens):
            return np.array([[len(t), max_content_tokens] for t in texts])
        with patch.object(LocalSentenceEncoder, "encode_passages", side_effect=encode) as base:
            encoder = JobEncoder("local", "rev")
            encoder.capacity = 2
            rows = encoder.encode_passages(["abc", "d", "abc"], max_content_tokens=8)
            self.assertEqual(rows.tolist(), [[3, 8], [1, 8], [3, 8]])
            base.assert_called_once_with(["abc", "d"], max_content_tokens=8)
            rows[:] = 0
            self.assertEqual(encoder.encode_passages(["abc"], max_content_tokens=8).tolist(), [[3, 8]])
            encoder.encode_passages(["abc"], max_content_tokens=4)
            encoder.encode_passages(["d"], max_content_tokens=8)
            JobEncoder("local", "rev").encode_passages(["abc"], max_content_tokens=8)
            self.assertEqual(base.call_count, 4)
            self.assertEqual(encoder.reused, 2)

    def test_balancing_never_adds_requests(self):
        for count in range(1, 26):
            remaining = count
            widths = []
            while remaining:
                widths.append(balanced_width(remaining))
                remaining -= widths[-1]
            self.assertEqual(len(widths), (count + 4) // 5)
            self.assertLessEqual(max(widths), 5)
            if count == 12:
                self.assertEqual(widths, [4, 4, 4])

    def test_long_title_never_cuts_a_question(self):
        signal = GapSignal(signal_id="S1", kind="author_reported_limitation", attribution="author_reported",
                           summary="Accuracy at low light is unknown.", field="limitations", basis_study_ids=("a",),
                           evidence_ids=("e",), quotes=("A long quote " * 70,), tier="verified", key="k")
        bundle, = fallback_bundles((signal,), {"a": "long title " * 55}, "corpus", 1)
        self.assertTrue(bundle.revision.question.endswith("?"))
        self.assertTrue(bundle.revision.claim.endswith("unknown."))
        self.assertTrue(incomplete("It remains unclear whether,"))
        self.assertTrue(incomplete("Whether retrieval can reduce"))
        self.assertFalse(incomplete("What is the impact of retrieval?"))

    def test_comparison_requires_distinct_jobs_and_same_question(self):
        run = dict(scope=("s", "a"), idea="same question", model="m", studies={"a","b"},
                   verdict="uncertain", calls=[], candidates=[], outcomes=None)
        other = dict(run, scope=("t", "b"), studies={"b","c"})
        result = compare(run, other)
        self.assertEqual(result["shortlist"]["common"], 1)
        self.assertIsNone(result["exact_claims"]["jaccard"])
        for invalid in (run, dict(other, idea="different")):
            with self.assertRaises(ValueError):
                compare(run, invalid)

    def test_timed_gateway_does_not_log_input_or_key(self):
        route = "chatgpt/gpt-6.1-sol"
        def handle(request):
            if request.headers.get("authorization") and b"slow" in request.content:
                raise httpx.ReadTimeout("private")
            return httpx.Response(200, json={"model": route})
        stream = io.StringIO()
        with httpx.Client(transport=httpx.MockTransport(handle)) as client, redirect_stderr(stream):
            gateway = OmniRoute(client, "secret-token", (route,))
            gateway.chat(route, {"input": "private"}, 10)
            with self.assertRaises(ModelUnavailable):
                gateway.chat(route, {"input": "slow"}, 10)
        rows = [json.loads(line) for line in stream.getvalue().splitlines()]
        self.assertEqual([row["outcome"] for row in rows], ["received", "timeout"])
        self.assertTrue(all(row["seconds"] >= 0 for row in rows))
        self.assertNotIn("private", stream.getvalue())
        self.assertNotIn("secret-token", stream.getvalue())
