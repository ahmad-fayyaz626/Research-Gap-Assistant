import json
import unittest

import httpx

from research_gap.contracts import ResearchSession
from research_gap.discovery.contracts import DiscoveryRequest, Limits, Query
from research_gap.discovery.planner import Groq, ModelUnavailable, Ollama
from research_gap.discovery.providers import Arxiv, Core, OpenAlex, SearchError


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

    def test_core_uses_bearer_auth_and_pages_by_offset(self):
        def respond(request):
            self.assertEqual(request.url.host, "api.core.ac.uk")
            self.assertEqual(request.url.path, "/v3/search/works/")
            self.assertEqual(dict(request.url.params), {"offset": "8", "q": "edge inference", "limit": "10"})
            self.assertEqual(request.headers["Authorization"], "Bearer test-value")
            return httpx.Response(200, json={"totalHits": 12, "offset": 8, "results": [
                {"id": 42, "title": "Edge", "arxivId": "2401.12345", "doi": "10.1234/edge",
                 "authors": [{"name": "A. Researcher"}], "yearPublished": 2024,
                 "language": {"code": "en"}, "downloadUrl": "https://core.ac.uk/download/42.pdf",
                 "fullText": "Full text is not retained by discovery"},
                {"title": "No usable work ID"},
            ]})
        page = Core(self.client(respond), "test-value").fetch(self.request, self.query, "8", 3)
        self.assertEqual((page.records[0].arxiv_id, page.next_cursor), ("2401.12345", "10"))
        self.assertEqual(page.skipped, 1)
        self.assertIsNone(page.records[0].abstract)
        self.assertEqual(page.records[0].version_id, "core:42")
        self.assertEqual(page.records[0].published, "2024")
        self.assertEqual(page.records[0].authors, ("A. Researcher",))
        self.assertIn("https://core.ac.uk/download/42.pdf", page.records[0].locations)
        self.assertNotIn("Full text is not retained", page.model_dump_json())

    def test_openalex_key_is_trimmed_and_denial_reports_no_secrets(self):
        def respond(request):
            self.assertEqual(request.url.params["api_key"], "fixture-key")
            return httpx.Response(401)

        with self.assertRaisesRegex(SearchError, "^authentication_rejected$"):
            OpenAlex(self.client(respond), " fixture-key ").fetch(self.request, self.query, None, 3)

    def test_core_missing_key_sends_no_request(self):
        client = self.client(lambda request: self.fail("Unexpected CORE request"))
        with self.assertRaisesRegex(SearchError, "^missing_api_key$"):
            Core(client).fetch(self.request, self.query, None, 3)

    def test_core_completed_empty_search_is_valid(self):
        client = self.client(lambda request: httpx.Response(
            200, json={"totalHits": 0, "offset": 0, "results": []},
        ))
        page = Core(client, "test-value").fetch(self.request, self.query, None, 3)
        self.assertEqual(page.records, ())
        self.assertIsNone(page.next_cursor)

    def test_arxiv_parses_exact_version_and_pagination(self):
        def respond(request):
            self.assertEqual(request.url.params["search_query"], "all:edge AND all:inference")
            self.assertEqual(request.url.params["start"], "0")
            return httpx.Response(200, text=FEED)
        page = Arxiv(self.client(respond)).fetch(self.request, self.query, None, 3)
        self.assertEqual((page.records[0].work_id, page.next_cursor), ("2401.12345v2", "1"))
        self.assertIn("https://arxiv.org/pdf/2401.12345v2", page.records[0].locations)

    def test_arxiv_matches_documented_single_term_request(self):
        def respond(request):
            self.assertEqual(request.url.scheme, "https")
            self.assertEqual(request.url.host, "export.arxiv.org")
            self.assertEqual(dict(request.url.params), {
                "search_query": "all:electron", "start": "0", "max_results": "1",
            })
            return httpx.Response(200, text=FEED)
        request = self.request.model_copy(update={"limits": Limits(page_size=1)})
        query = Query(terms="electron", facet="connection check")
        self.assertEqual(len(Arxiv(self.client(respond)).fetch(request, query, None, 3).records), 1)

    def test_arxiv_error_feed_is_reported_even_without_pagination_metadata(self):
        error_feed = """<feed xmlns="http://www.w3.org/2005/Atom">
        <entry><id>http://arxiv.org/api/errors#incorrect_id_format</id></entry></feed>"""
        client = self.client(lambda request: httpx.Response(200, text=error_feed))
        with self.assertRaisesRegex(SearchError, "arxiv_feed_error"):
            Arxiv(client).fetch(self.request, self.query, None, 3)

    def test_arxiv_id_lookup_uses_one_id_list_request_and_skips_unknown_ids(self):
        feed = FEED.replace("<opensearch:totalResults>2</opensearch:totalResults>", "").replace(
            "</feed>", "<entry><id>http://arxiv.org/api/errors#incorrect_id_format_for_9999.99999</id></entry></feed>")

        def respond(request):
            self.assertEqual(dict(request.url.params), {"id_list": "2401.12345,9999.99999", "max_results": "2"})
            return httpx.Response(200, text=feed)
        page = Arxiv(self.client(respond)).lookup(("2401.12345", "9999.99999"), 3)
        self.assertEqual([record.version_id for record in page.records], ["arxiv:2401.12345v2"])
        with self.assertRaisesRegex(SearchError, "unsearchable_query"):
            Arxiv(self.client(lambda request: self.fail("sent"))).lookup(("all:edge",), 3)

    def test_arxiv_retains_topic_terms_after_the_fourteenth_word(self):
        terms = [f"term{number}" for number in range(14)] + ["latency", "raspberry", "pi"]

        def respond(request):
            self.assertEqual(
                request.url.params["search_query"], " AND ".join(f"all:{term}" for term in terms)
            )
            return httpx.Response(200, text=FEED)

        query = Query(terms=" ".join(terms), facet="research topic")
        Arxiv(self.client(respond)).fetch(self.request, query, None, 3)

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
        for provider in (OpenAlex, Core, Arxiv):
            for respond, detail, can_retry, delay in cases:
                with self.subTest(provider=provider.__name__, detail=detail):
                    expected = ("anonymous_access_denied" if provider is OpenAlex
                                and detail == "authentication_rejected" else detail)
                    with self.assertRaisesRegex(SearchError, expected) as error:
                        client = self.client(respond)
                        adapter = Core(client, "test-value") if provider is Core else provider(client)
                        adapter.fetch(self.request, self.query, None, 3)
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

    def test_groq_validates_query_plan_and_records_provider_usage(self):
        def respond(request):
            self.assertEqual(str(request.url), "https://api.groq.com/openai/v1/chat/completions")
            self.assertEqual(request.headers["Authorization"], "Bearer mock-key")
            body = json.loads(request.content)
            self.assertEqual(body["model"], "custom-model")
            self.assertEqual(body["response_format"], {"type": "json_object"})
            self.assertEqual(body["max_completion_tokens"], 384)
            return httpx.Response(200, json={
                "choices": [{"message": {"content": '{"objective":"Latency",'
                    '"queries":[{"terms":"edge latency","facet":"metric"}]}'}}],
                "usage": {"total_tokens": 91},
            })

        model = Groq(self.client(respond), "mock-key", "custom-model")
        reply = model.propose({"idea": "Edge latency"}, 3)
        self.assertEqual(model.identity, "groq:custom-model")
        self.assertEqual(reply.proposal.queries[0].terms, "edge latency")
        self.assertEqual(reply.tokens, 91)

    def test_groq_rejects_upstream_errors_and_malformed_outputs(self):
        cases = (
            httpx.Response(401, text="private upstream response"),
            httpx.Response(200, json={"choices": [], "usage": {"total_tokens": 5}}),
            httpx.Response(200, json={
                "choices": [{"message": {"content": '{"queries":[]}'}}],
                "usage": {"total_tokens": 5},
            }),
        )
        for response in cases:
            with self.subTest(status=response.status_code):
                model = Groq(self.client(lambda request: response), "mock-key")
                with self.assertRaisesRegex(ModelUnavailable, "^model_response_unavailable$"):
                    model.propose({}, 3)

    def test_groq_does_not_send_an_oversized_prompt(self):
        model = Groq(self.client(lambda request: self.fail("Unexpected network request")), "mock-key")
        with self.assertRaisesRegex(ModelUnavailable, "planning_context_exceeds_budget"):
            model.propose({"idea": "x" * 3000}, 3)
