"""Query planner routing and model exclusion tests."""

import json
import os
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

import httpx

from research_gap.discovery.planner import ModelRateLimited, ModelRouteMismatch, OmniRoute
from research_gap.jobs.worker import main


def reply(model: str) -> httpx.Response:
    return httpx.Response(200, json={
        "model": model,
        "choices": [{"message": {"content": json.dumps({
            "objective": "Find latency measurements",
            "queries": [{"terms": "edge inference latency", "facet": "metric"}],
        })}}],
        "usage": {"total_tokens": 42},
    })


class OmniRouteTests(unittest.TestCase):
    def client(self, handler):
        return self.enterContext(httpx.Client(transport=httpx.MockTransport(handler)))

    def test_rejects_blocked_models_and_auto_routes_before_sending_any_request(self):
        client = self.client(lambda _: self.fail("must not contact the gateway"))
        for excluded in ("chatgpt/gpt-6-astra", "chatgpt/gpt-6.2-astra",
                         "chatgpt/GPT-6_2-SOL-high", "auto", "auto/fast", "combo/default"):
            with self.subTest(excluded=excluded), self.assertRaises(ValueError):
                OmniRoute(client, "mock-token", ("chatgpt/gpt-6-luna", excluded))
        with self.assertRaises(ValueError):
            OmniRoute(client, "mock-token", ("chatgpt/gpt-6-luna",), "https://remote.example/v1")

    def test_payment_required_stops_the_concrete_route(self):
        route = "chatgpt/gpt-6-luna"
        gateway = OmniRoute(self.client(lambda _: httpx.Response(402)), "fixture", (route,))
        with self.assertRaises(ModelRateLimited):
            gateway.chat(route, {}, 1)

    def test_retry_requests_only_configured_models_in_order(self):
        requests = []

        def respond(request):
            body = json.loads(request.content)
            model = body["model"]
            requests.append(model)
            self.assertEqual(request.url.path, f"/v1/providers/{model.split('/')[0]}/chat/completions")
            self.assertEqual(request.headers["authorization"], "Bearer mock-token")
            self.assertEqual(request.headers["x-omniroute-no-log"], "true")
            self.assertEqual(body["response_format"], {"type": "json_object"})
            return reply(model.split("/", 1)[1])

        models = ("chatgpt/gpt-6-luna", "groq/openai/gpt-oss-20b")
        planner = OmniRoute(self.client(respond), "mock-token", models)
        result = planner.propose({"idea": "edge inference latency"}, 3, attempt=2)
        self.assertEqual(requests, [models[1]])
        self.assertEqual(result.served_model, models[1])
        self.assertEqual(result.tokens, 42)
        self.assertEqual(result.proposal.queries[0].terms, "edge inference latency")

    def test_rejects_a_gateway_response_from_a_different_model(self):
        for reported in ("gpt-6.2-sol", "gpt-6-astra", "gpt-6.1-sol"):
            with self.subTest(reported=reported):
                planner = OmniRoute(
                    self.client(lambda _: reply(reported)), "mock-token", ("chatgpt/gpt-6-luna",)
                )
                with self.assertRaisesRegex(ModelRouteMismatch, "omniroute_served_unexpected_model"):
                    planner.propose({"idea": "edge inference latency"}, 3)

    def test_worker_loads_omniroute_from_dotenv_and_respects_environment_overrides(self):
        folder = Path(self.enterContext(TemporaryDirectory()))
        self.addCleanup(os.chdir, Path.cwd())
        os.chdir(folder)
        (folder / ".env").write_text(
            "OMNIROUTE_API_KEY=mock-file-token\n"
            "RG_OMNIROUTE_MODELS=chatgpt/gpt-6-luna\n"
            "RG_EMBEDDING_MODEL=mock-embedding\n"
            "RG_EMBEDDING_REVISION=mock-revision\n",
            encoding="utf-8",
        )
        args = ["worker", "--database", "local.sqlite", "--discover", "--once"]
        # HTTPX can import Trio here, and its Windows library lookup reads PATH. On Windows, OpenSSL
        # also needs SYSTEMROOT/WINDIR to create an SSL context. No credentials are kept.
        platform_environment = {"PATH": os.environ.get("PATH", os.defpath)} | {
            name: os.environ[name] for name in ("SYSTEMROOT", "WINDIR", "TEMP", "TMP") if name in os.environ}
        for overrides, expected in (
            ({}, "gpt-6-luna"),
            ({"RG_OMNIROUTE_MODELS": "chatgpt/gpt-6.1-sol"}, "gpt-6.1-sol"),
            ({"RG_REASONING_MODEL": "chatgpt/gpt-6.1-sol"}, "gpt-6.1-sol"),
        ):
            with (
                self.subTest(overrides=overrides),
                patch.dict(os.environ, platform_environment | overrides, clear=True),
                patch("sys.argv", args),
                patch("research_gap.jobs.worker.run_worker") as run,
            ):
                main()
                worker, once = run.call_args.args
                self.assertTrue(once)
                self.assertEqual(worker.model.identity, f"omniroute:chatgpt/{expected}")
                self.assertEqual(worker.ranker.identity, "mock-embedding@mock-revision")
