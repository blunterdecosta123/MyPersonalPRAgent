import json
import unittest
from unittest.mock import patch

import httpx

from app.core.config import settings
from app.services import cloud_ai, query_planner
from configure_cloud import verify


class CloudTests(unittest.IsolatedAsyncioTestCase):
    def setUp(self):
        self.requests: list[httpx.Request] = []
        self.trace_id: str
        self.code = 200

        def handler(req):
            self.requests.append(req)
            if req.url.host == "cloud.langfuse.com":
                if req.url.path.endswith("/projects"):
                    return httpx.Response(200)
                if req.url.path == "/api/public/v2/observations":
                    self.assertEqual(req.url.params["traceId"], self.trace_id)
                    return httpx.Response(
                        200,
                        json={
                            "data": [
                                {
                                    "name": name,
                                    "traceId": self.trace_id,
                                    "type": "GENERATION",
                                    "level": "DEFAULT",
                                }
                                for name in ("plan", "critique", "synthesis")
                            ]
                        },
                    )
                self.assertEqual(req.url.path, "/api/public/otel/v1/traces")
                self.trace_id = self.spans(req)[0]["traceId"]
                return httpx.Response(getattr(self, "export_code", 503), json={})
            return httpx.Response(
                self.code,
                json={
                    "success": True,
                    "result": {
                        "response": {"queries": ["private output"]},
                        "usage": {"prompt_tokens": 15},
                    },
                },
            )

        client = httpx.AsyncClient
        self.enterContext(
            patch.object(
                httpx,
                "AsyncClient",
                side_effect=lambda **kw: client(transport=httpx.MockTransport(handler), **kw),
            )
        )
        self.enterContext(
            patch.multiple(
                settings,
                LLM_PROVIDER="cloudflare",
                CLOUDFLARE_ACCOUNT_ID="test",
                CLOUDFLARE_API_TOKEN="private token",
                LANGFUSE_PUBLIC_KEY="pk",
                LANGFUSE_SECRET_KEY="sk",
            )
        )

    @staticmethod
    def spans(req):
        return json.loads(req.content)["resourceSpans"][0]["scopeSpans"][0]["spans"]

    async def test_setup_verification(self):
        self.export_code = 200
        with (
            patch.object(query_planner, "plan_query"),
            patch.object(query_planner, "critique_evidence", return_value={"sufficient": True}),
            patch.object(query_planner, "synthesize_answer", return_value={"answer": "7329"}),
        ):
            await verify({"LANGFUSE_PUBLIC_KEY": "pk", "LANGFUSE_SECRET_KEY": "sk"})

    async def test_setup_export_failure(self):
        with self.assertRaises(httpx.HTTPStatusError):
            async with cloud_ai.trace_question(strict=True):
                pass

    async def test_private_trace_and_export_outage(self):
        async with cloud_ai.trace_question():
            for _ in range(2):
                self.assertEqual(
                    await query_planner.plan_query("private input"), ["private output"]
                )
        req, _, trace = self.requests
        self.assertEqual(req.headers["Authorization"], "Bearer private token")
        self.assertEqual(json.loads(req.content)["response_format"]["type"], "json_schema")
        self.assertNotIn(b"private", trace.content)
        root, a, b = self.spans(trace)
        self.assertEqual(a["traceId"], root["traceId"])
        self.assertEqual(b["traceId"], root["traceId"])
        self.assertEqual(a["parentSpanId"], root["spanId"])
        attrs = {x["key"]: x["value"]["stringValue"] for x in a["attributes"]}
        self.assertEqual(attrs["langfuse.observation.type"], "generation")
        self.assertEqual(json.loads(attrs["langfuse.observation.usage_details"]), {"input": 15})

    async def test_rate_limit(self):
        self.code = 429
        with self.assertRaises(httpx.HTTPStatusError):
            async with cloud_ai.trace_question():
                await query_planner.plan_query("private input")
        self.assertEqual(self.spans(self.requests[-1])[1]["status"]["code"], 2)

    async def test_missing_token(self):
        with patch.object(settings, "CLOUDFLARE_API_TOKEN", None), self.assertRaises(RuntimeError):
            await query_planner.plan_query("question")
        self.assertFalse(self.requests)

    async def test_no_trace_without_keys(self):
        with patch.object(settings, "LANGFUSE_SECRET_KEY", None):
            async with cloud_ai.trace_question():
                await query_planner.plan_query("question")
        self.assertEqual(len(self.requests), 1)
