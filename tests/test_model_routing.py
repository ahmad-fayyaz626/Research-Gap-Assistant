import json
import os
import unittest
from unittest.mock import patch

import httpx

from research_gap.llm_config import discovery_models
from research_gap.understanding.field_profiles import WireSizeBound, configured_field_settings
from research_gap.understanding.strategy_model import OmniRouteExtraction, load_engine2_settings
from research_gap.verification.__main__ import settings_from_environment


class RoutingTests(unittest.TestCase):
    def setUp(self):
        self.luna = "chatgpt/gpt-6-luna"
        self.sol = "chatgpt/gpt-6.1-sol"
        self.enterContext(patch.dict(os.environ, {
            "OMNIROUTE_API_KEY": "mock", "RG_OMNIROUTE_BASE_URL": "http://localhost:20128/v1",
            "RG_REASONING_MODEL": self.sol, "RG_OMNIROUTE_MODELS": self.luna + "," + self.sol,
            "RG_ENGINE2_SETTINGS": json.dumps({"model": self.luna, "requests_per_minute": 4}),
        }))

    def test_shared_route_and_legacy_defaults(self):
        self.assertEqual(discovery_models(), self.sol)
        self.assertEqual(load_engine2_settings().model, self.sol)
        self.assertEqual(configured_field_settings(), settings_from_environment())
        self.assertEqual(settings_from_environment().model, self.sol)
        self.assertEqual(settings_from_environment().requests_per_minute, 4)
        os.environ["RG_REASONING_MODEL"] = ""
        self.assertEqual(discovery_models(), self.luna + "," + self.sol)
        self.assertEqual(settings_from_environment().model, self.luna)

    def test_blocked_before_dispatch(self):
        for route in ("chatgpt/gpt-6.2-sol", "chatgpt/gpt-6-astra", "auto", "a,b"):
            os.environ["RG_REASONING_MODEL"] = route
            for loader in (discovery_models, configured_field_settings, settings_from_environment):
                with self.assertRaises(ValueError):
                    loader()

    def test_sol_usage_and_gateway_mismatch(self):
        def respond(request):
            self.assertEqual(json.loads(request.content)["model"], self.sol)
            return httpx.Response(200, json={
                "model": reported, "usage": {"prompt_tokens": 4, "completion_tokens": 2, "total_tokens": 6},
                "choices": [{"finish_reason": "stop", "message": {"content": "{}"}}],
            })

        with httpx.Client(transport=httpx.MockTransport(respond), trust_env=False) as client:
            adapter = OmniRouteExtraction.configured(client, settings_from_environment(),
                                                     WireSizeBound(), qualified=True, burst=2)
            reported = self.sol
            reply = adapter.complete({}, 5)
            self.assertEqual((reply.served_model, reply.input_tokens, reply.output_tokens), (self.sol, 4, 2))
            reported = self.luna
            self.assertEqual(adapter.complete({}, 5).error, "served_model_mismatch")
