import json
import re

import httpx

from app.core.config import settings
from app.services import cloud_ai


def _json_schema(kind: str) -> dict:
    """Schemas keep local Ollama responses aligned with the pipeline contract."""
    schemas = {
        "queries": {
            "type": "object",
            "properties": {"queries": {"type": "array", "items": {"type": "string"}}},
            "required": ["queries"],
        },
        "critique": {
            "type": "object",
            "properties": {
                "sufficient": {"type": "boolean"},
                "follow_up_queries": {"type": "array", "items": {"type": "string"}},
                "reason": {"type": "string"},
            },
            "required": ["sufficient", "follow_up_queries", "reason"],
        },
        "synthesis": {
            "type": "object",
            "properties": {
                "answer": {"type": "string", "maxLength": 800},
                "source_ids": {"type": "array", "items": {"type": "integer"}},
            },
            "required": ["answer", "source_ids"],
        },
    }
    return schemas[kind]


def _decode_json_object(text: str) -> dict:
    """Parse JSON objects even when a model wraps them in markdown fences."""
    candidate = text.strip()
    candidate = re.sub(r"^```(?:json)?\s*|\s*```$", "", candidate, flags=re.IGNORECASE)
    try:
        parsed = json.loads(candidate)
    except json.JSONDecodeError:
        start, end = candidate.find("{"), candidate.rfind("}")
        if start < 0 or end <= start:
            raise
        parsed = json.loads(candidate[start : end + 1])
    if not isinstance(parsed, dict):
        raise ValueError("LLM response must be a JSON object")
    return parsed


async def _generate_json(prompt: str, timeout: float = 60, schema: dict | None = None) -> str:
    if settings.LLM_PROVIDER.lower() == "cloudflare":
        return await cloud_ai.generate(prompt, timeout, schema)
    if settings.LLM_PROVIDER.lower() == "ollama":
        async with httpx.AsyncClient(timeout=timeout) as client:
            response = await client.post(
                f"{settings.OLLAMA_BASE_URL.rstrip('/')}/api/chat",
                json={
                    "model": settings.OLLAMA_MODEL,
                    "messages": [{"role": "user", "content": prompt}],
                    "format": schema or "json",
                    "stream": False,
                    "options": {"temperature": 0.1, "num_predict": 512},
                },
            )
            response.raise_for_status()
        return response.json()["message"]["content"]

    if settings.LLM_PROVIDER.lower() != "gemini":
        raise RuntimeError("LLM_PROVIDER must be 'ollama', 'cloudflare' or 'gemini'")
    if not settings.GEMINI_API_KEY:
        raise RuntimeError("GEMINI_API_KEY is not configured")
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{settings.GEMINI_MODEL}:generateContent"
    async with httpx.AsyncClient(timeout=timeout) as client:
        response = await client.post(
            url,
            headers={"x-goog-api-key": settings.GEMINI_API_KEY},
            json={
                "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                "generationConfig": {
                    "responseMimeType": "application/json",
                    **({"responseSchema": schema} if schema else {}),
                },
            },
        )
        response.raise_for_status()
    return response.json()["candidates"][0]["content"]["parts"][0]["text"]


async def plan_query(question: str) -> list[str]:
    """Ask the model to decompose a repository question into retrieval queries."""
    prompt = (
        "Decompose the user's codebase question into the smallest useful set "
        "of independent semantic code-search queries. Preserve names and intent. "
        'Return only JSON: {"queries": ["..."]}. Do not answer the question.\n\n'
        f"Question: {question}"
    )
    text = await _generate_json(prompt, timeout=60, schema=_json_schema("queries"))
    data = _decode_json_object(text)
    queries = data.get("queries")
    if not isinstance(queries, list) or not all(isinstance(q, str) and q.strip() for q in queries):
        raise ValueError("the model returned an invalid query plan")
    return list(dict.fromkeys(q.strip() for q in queries))[:8] or [question]


async def critique_evidence(question: str, evidence: list[dict]) -> dict:
    """Assess retrieval coverage and suggest at most a few focused searches."""
    compact = [
        {
            "file_path": item.get("file_path"),
            "start_line": item.get("start_line"),
            "end_line": item.get("end_line"),
            "text": item.get("text", "")[:1800],
        }
        for item in evidence
    ]
    prompt = (
        "Judge whether these code snippets contain sufficient direct evidence to answer the question. "
        "If not, propose up to 3 targeted code-search queries for missing evidence. "
        'Return only JSON: {"sufficient":true|false,"follow_up_queries":["..."],"reason":"..."}.\n'
        f"Question: {question}\nEvidence: {json.dumps(compact)}"
    )
    text = await _generate_json(prompt, timeout=90, schema=_json_schema("critique"))
    result = _decode_json_object(text)
    followups = result.get("follow_up_queries", [])
    if not isinstance(result.get("sufficient"), bool) or not isinstance(followups, list):
        raise ValueError("the model returned an invalid evidence critique")
    result["follow_up_queries"] = [
        q.strip() for q in followups if isinstance(q, str) and q.strip()
    ][:3]
    return result


async def synthesize_answer(question: str, evidence: list[dict]) -> dict:
    """Write a grounded answer and identify the evidence IDs supporting it."""
    numbered = [
        {
            "id": i,
            "file_path": item.get("file_path"),
            "start_line": item.get("start_line"),
            "end_line": item.get("end_line"),
            "text": item.get("text", "")[:3000],
        }
        for i, item in enumerate(evidence)
    ]
    prompt = (
        "Answer the codebase question using only the supplied code evidence. "
        "Answer directly in no more than 2 short sentences. Do not use headings or bullets. "
        "Do not give a general file summary, code review, or unrelated suggestions. "
        "Describe what the code actually does, including its declared return type. "
        "Do not say a method returns a count when it returns a boolean or only prints a list; "
        "if the evidence shows no count-returning method, say so clearly. "
        "If evidence is insufficient, say what cannot be determined. Cite claims with [1], [2], etc. "
        'Return only JSON: {"answer":"...","source_ids":[0]}.\n'
        f"Question: {question}\nEvidence: {json.dumps(numbered)}"
    )
    text = await _generate_json(prompt, timeout=90, schema=_json_schema("synthesis"))
    result = _decode_json_object(text)
    answer, ids = result.get("answer"), result.get("source_ids")
    if not isinstance(answer, str) or not isinstance(ids, list):
        raise ValueError(
            "LLM returned an invalid synthesized answer: expected string 'answer' and list 'source_ids'"
        )
    result["source_ids"] = list(
        dict.fromkeys(i for i in ids if isinstance(i, int) and 0 <= i < len(evidence))
    )
    return result
