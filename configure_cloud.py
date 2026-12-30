"""Run from the backend root. Validate credentials with synthetic data before saving."""

import asyncio
import os
from getpass import getpass
from pathlib import Path
from tempfile import NamedTemporaryFile

import httpx
from dotenv import dotenv_values, set_key


async def main():
    path = Path(".env")
    if not path.is_file() or path.is_symlink():
        raise SystemExit("Run in the existing project root with a regular .env file.")
    print(
        "Cloudflare will receive questions, history and retrieved code. Langfuse receives metrics only."
    )
    original = path.read_bytes()
    account = input("Cloudflare account ID: ").strip()
    if len(account) != 32 or not all(c in "0123456789abcdef" for c in account):
        raise SystemExit("Invalid account ID")
    values = {"LLM_PROVIDER": "cloudflare", "CLOUDFLARE_ACCOUNT_ID": account}
    for name in ("CLOUDFLARE_API_TOKEN", "LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY"):
        values[name] = getpass(name + ": ").strip()
        if not values[name]:
            raise SystemExit("No changes saved.")
    os.environ.update(values)
    await verify(values)
    if path.read_bytes() != original:
        raise SystemExit("Configuration changed during verification. No changes saved.")

    with NamedTemporaryFile(dir=".", delete=False) as tmp:
        target = Path(tmp.name)
        tmp.write(path.read_bytes())
    try:
        for k, v in values.items():
            set_key(str(target), k, v)
        if not values.items() <= dotenv_values(target).items():
            raise SystemExit("Could not verify configuration.")
        target.chmod(0o600)
        target.replace(path)
    finally:
        target.unlink(missing_ok=True)
    print("Credentials checked and .env updated. Restart the backend.")


async def verify(values):
    from app.services.cloud_ai import trace_question
    from app.services.query_planner import critique_evidence, plan_query, synthesize_answer

    async with httpx.AsyncClient(timeout=15) as client:
        response = await client.get(
            "https://cloud.langfuse.com/api/public/projects",
            auth=(values["LANGFUSE_PUBLIC_KEY"], values["LANGFUSE_SECRET_KEY"]),
        )
        response.raise_for_status()
        question = "What integer literal does Sample.marker() return? Include its digits."
        evidence = [
            {
                "file_path": "Sample.java",
                "start_line": 1,
                "end_line": 1,
                "text": "class Sample { static int marker() { return 7329; } }",
            }
        ]
        async with trace_question(strict=True) as trace_id:
            if not trace_id:
                raise RuntimeError("Tracing disabled")
            await plan_query(question)
            critique = await critique_evidence(question, evidence)
            answer = await synthesize_answer(question, evidence)
            if not critique["sufficient"] or "7329" not in answer["answer"]:
                raise RuntimeError("Synthetic answer check failed")
        for attempt in range(12):
            if attempt:
                await asyncio.sleep(3)
            trace = await client.get(
                "https://cloud.langfuse.com/api/public/v2/observations",
                params={"traceId": trace_id, "fields": "core,basic"},
                auth=(values["LANGFUSE_PUBLIC_KEY"], values["LANGFUSE_SECRET_KEY"]),
            )
            trace.raise_for_status()
            stages = {
                o.get("name")
                for o in trace.json().get("data", [])
                if o.get("traceId") == trace_id
                and o.get("type") == "GENERATION"
                and o.get("level") != "ERROR"
            }
            if {"plan", "critique", "synthesis"} <= stages:
                print("Synthetic inference passed. Verified Langfuse trace", trace_id)
                return
        raise RuntimeError("Could not verify all three Langfuse generations. No changes saved.")


if __name__ == "__main__":
    asyncio.run(main())
