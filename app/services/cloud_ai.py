"""Workers AI inference and request-local, metadata-only Langfuse traces."""

import asyncio
import functools
import json
import logging
from contextlib import asynccontextmanager
from contextvars import ContextVar
from time import time_ns
from uuid import uuid4

import httpx

from app.core.config import settings

log = logging.getLogger(__name__)
_spans: ContextVar[list[dict] | None] = ContextVar("langfuse_spans", default=None)


def trace_endpoint():
    """Trace a FastAPI endpoint without replacing its normal response callable."""

    def decorate(handler):
        @functools.wraps(handler)
        async def wrapped(*args, **kwargs):
            async with trace_question():
                return await handler(*args, **kwargs)

        return wrapped

    return decorate


def span(name, trace_id):
    return {
        "traceId": trace_id,
        "spanId": uuid4().hex[:16],
        "name": name,
        "kind": 1,
        "startTimeUnixNano": str(time_ns()),
    }


def attribute(key, value):
    return {"key": key, "value": {"stringValue": value}}


@asynccontextmanager
async def trace_question(*, strict=False):
    public, secret = settings.LANGFUSE_PUBLIC_KEY, settings.LANGFUSE_SECRET_KEY
    if settings.LLM_PROVIDER.lower() != "cloudflare" or not (public and secret):
        yield
        return
    root = span("repository.ask", uuid4().hex)
    spans = [root]
    token = _spans.set(spans)
    try:
        yield root["traceId"]
    finally:
        _spans.reset(token)
        root["endTimeUnixNano"] = str(time_ns())
        resource = {
            "resource": {"attributes": [attribute("service.name", "PersonalGithubAgent")]},
            "scopeSpans": [{"scope": {"name": "app.services.cloud_ai"}, "spans": spans}],
        }
        try:
            async with asyncio.timeout(15 if strict else 2), httpx.AsyncClient() as client:
                res = await client.post(
                    "https://cloud.langfuse.com/api/public/otel/v1/traces",
                    auth=(public, secret),
                    json={"resourceSpans": [resource]},
                )
                res.raise_for_status()
                if res.content and int(
                    res.json().get("partialSuccess", {}).get("rejectedSpans", 0)
                ):
                    raise RuntimeError("Langfuse rejected spans")
        except Exception as exc:
            if strict:
                raise
            log.warning("Langfuse export failed (%s)", type(exc).__name__)


async def generate(prompt: str, timeout: float, schema: dict | None) -> str:
    account, key = settings.CLOUDFLARE_ACCOUNT_ID, settings.CLOUDFLARE_API_TOKEN
    if not account or not key:
        raise RuntimeError("Workers AI requires CLOUDFLARE_ACCOUNT_ID and CLOUDFLARE_API_TOKEN")
    model = settings.CLOUDFLARE_MODEL
    fields = (schema or {}).get("properties", {})
    stage = "plan" if "queries" in fields else "critique" if "sufficient" in fields else "synthesis"
    spans = _spans.get()
    if spans is not None:
        root = spans[0]
        child = span(stage, root["traceId"])
        child["parentSpanId"] = root["spanId"]
        child["attributes"] = [
            attribute("langfuse.observation.type", "generation"),
            attribute("gen_ai.request.model", model),
        ]
    try:
        async with httpx.AsyncClient(timeout=timeout) as client:
            res = await client.post(
                f"https://api.cloudflare.com/client/v4/accounts/{account}/ai/run/{model}",
                headers={"Authorization": f"Bearer {key}"},
                json={
                    "messages": [{"role": "user", "content": prompt}],
                    "response_format": {"type": "json_schema", "json_schema": schema}
                    if schema
                    else {"type": "json_object"},
                    "temperature": 0.1,
                    "max_tokens": 768,
                },
            )
        res.raise_for_status()
        data = res.json()
        if not data.get("success"):
            raise RuntimeError("Workers AI rejected the request")
        result = data["result"]
        usage = result.get("usage") or {}
        tokens = {
            name: usage[k]
            for name, k in [("input", "prompt_tokens"), ("output", "completion_tokens")]
            if isinstance(usage.get(k), int)
        }
        if spans is not None and tokens:
            child["attributes"].append(
                attribute("langfuse.observation.usage_details", json.dumps(tokens))
            )
        answer = result["response"]
        if isinstance(answer, dict):
            return json.dumps(answer)
        if not isinstance(answer, str):
            raise ValueError("Invalid Workers AI result")
        return answer
    except Exception as exc:
        if spans is not None:
            child["status"] = {"code": 2, "message": type(exc).__name__}
        raise
    finally:
        if spans is not None:
            child["endTimeUnixNano"] = str(time_ns())
            spans.append(child)
