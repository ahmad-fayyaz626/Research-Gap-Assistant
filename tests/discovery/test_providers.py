import unittest

import httpx

from research_gap.contracts import ResearchSession
from research_gap.discovery.contracts import DiscoveryRequest, Query
from research_gap.discovery.planner import ModelUnavailable, Ollama
from research_gap.discovery.providers import Arxiv, OpenAlex, SearchError, SemanticScholar


FEED = """<feed xmlns="http://www.w3.org/2005/Atom"
 xmlns:opensearch="http://a9.com/-/spec/opensearch/1.1/"
 xmlns:arxiv="http://arxiv.org/schemas/atom">
 <opensearch:totalResults>2</opensearch:totalResults>
 <entry><id>https://arxiv.org/abs/2401.12345v2</id><title>Edge inference</title>
 <published>2024-01-02T00:00:00Z</published><summary>Measured latency.</summary>
 <author><name>A. Researcher</name></author><arxiv:doi>10.1234/example</arxiv:doi>
 <link href="https://arxiv.org/pdf/2401.12345v2" type="application/pdf"/></entry></feed>"""


class ProviderTests(unittest.TestCase):
    def setUp(self):
        self.request = DiscoveryRequest(session=ResearchSession(id="s", idea="edge inference"), job_id="j")
        self.query = Query(terms="edge inference", facet="method")

    def client(self, respond):
        client = httpx.Client(transport=httpx.MockTransport(respond))
        self.addCleanup(client.close)
        return client

    def test_openalex_preserves_query_and_abstract_order(self):
        def respond(request):
            self.assertEqual(request.url.params["cursor"], "second-page")
            self.assertEqual(request.url.params["search"], "edge inference")
            self.assertNotIn("filter", request.url.params)
            return httpx.Response(200, json={"results": [
                {"id": "https://openalex.org/W1", "title": "Edge", "publication_year": 2024,
                 "abstract_inverted_index": {"latency": [1], "Edge": [0]}},
                {"title": "No identity"},
            ], "meta": {"next_cursor": "third-page"}})
        page = OpenAlex(self.client(respond)).fetch(self.request, self.query, "second-page", 3)
        self.assertEqual((page.skipped, page.next_cursor), (1, "third-page"))
        self.assertEqual((page.records[0].work_id, page.records[0].abstract), ("W1", "Edge latency"))

    def test_semantic_scholar_pages_and_missing_metadata(self):
        def respond(request):
            self.assertEqual(request.url.params["offset"], "8")
            self.assertEqual(request.headers["x-api-key"], "test-value")
            return httpx.Response(200, json={"data": [
                {"paperId": "s2", "title": "Edge", "externalIds": {"ArXiv": "2401.12345"}},
            ], "next": 9})
        page = SemanticScholar(self.client(respond), "test-value").fetch(self.request, self.query, "8", 3)
        self.assertEqual((page.records[0].arxiv_id, page.next_cursor), ("2401.12345", "9"))
        self.assertIsNone(page.records[0].abstract)

    def test_arxiv_parses_exact_version_and_pagination(self):
        def respond(request):
            self.assertEqual(request.url.params["search_query"], 'all:"edge" AND all:"inference"')
            self.assertEqual(request.url.params["start"], "0")
            return httpx.Response(200, text=FEED)
        page = Arxiv(self.client(respond)).fetch(self.request, self.query, None, 3)
        self.assertEqual((page.records[0].work_id, page.next_cursor), ("2401.12345v2", "1"))
        self.assertIn("https://arxiv.org/pdf/2401.12345v2", page.records[0].locations)

    def test_arxiv_rejects_dtd_and_accepts_empty_feed(self):
        declaration = "<!DOCTYPE feed [<!ENTITY payload 'probe'>]>"
        client = self.client(lambda request: httpx.Response(200, text=declaration + FEED))
        with self.assertRaisesRegex(SearchError, "malformed_response"):
            Arxiv(client).fetch(self.request, self.query, None, 3)
        empty = FEED.split("<entry>")[0].replace(">2<", ">0<") + "</feed>"
        adapter = Arxiv(self.client(lambda request: httpx.Response(200, text=empty)))
        self.assertEqual(adapter.fetch(self.request, self.query, None, 3).records, ())

    def test_each_adapter_distinguishes_rate_limit_timeout_and_credentials(self):
        def timeout(request):
            raise httpx.ReadTimeout("transport private data")
        cases = (
            (lambda request: httpx.Response(429, headers={"Retry-After": "3"}), "rate_limited", True, 3),
            (timeout, "timeout", True, 0),
            (lambda request: httpx.Response(403, text="private upstream data"), "authentication_rejected", False, 0),
            (lambda request: httpx.Response(200, text="malformed"), "malformed_response", False, 0),
        )
        for provider in (OpenAlex, SemanticScholar, Arxiv):
            for respond, detail, can_retry, delay in cases:
                with self.subTest(provider=provider.__name__, detail=detail):
                    with self.assertRaisesRegex(SearchError, detail) as error:
                        provider(self.client(respond)).fetch(self.request, self.query, None, 3)
                    self.assertEqual((error.exception.retryable, error.exception.delay), (can_retry, delay))

    def test_ollama_validates_schema_and_returns_usage(self):
        def respond(request):
            self.assertIn(b'"num_predict":384', request.content)
            return httpx.Response(200, json={"message": {"content": '{"objective":"Edge","queries":'
                '[{"terms":"edge latency","facet":"metric"}]}'}, "prompt_eval_count":10, "eval_count":4})
        self.assertEqual(Ollama(self.client(respond), "test-model").propose({"idea": "Edge"}, 3).tokens, 14)
        bad = self.client(lambda request: httpx.Response(200, json={"message": {"content": "not json"}}))
        with self.assertRaises(ModelUnavailable):
            Ollama(bad, "test-model").propose({}, 3)
