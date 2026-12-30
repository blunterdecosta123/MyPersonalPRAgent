import asyncio
import json
import logging
import uuid
from urllib.parse import urlparse

import asyncpg
from fastapi import APIRouter, HTTPException, status
from pydantic import BaseModel, Field, HttpUrl
from sqlalchemy import select

from app.core.config import settings
from app.core.redis import redis
from app.database import ASYNC_PG_DSN, async_session, ssl_context
from app.models import ChatMessage
from app.services.cloud_ai import trace_endpoint
from app.services.query_planner import critique_evidence, plan_query, synthesize_answer
from app.services.semantic_processor import retrieve_code
from app.workers.queue import enqueue_ingestion

router = APIRouter(prefix="/api/repos", tags=["Repositories"])
logger = logging.getLogger(__name__)


class RepositoryIngestRequest(BaseModel):
    repo_url: HttpUrl


class CodeSearchRequest(BaseModel):
    repo_id: int
    query: str = Field(min_length=1, max_length=4000)
    top_k: int = Field(default=5, ge=1, le=20)
    thread_id: str | None = None


async def _retrieve_queries_sequentially(queries, repo_id: int, top_k: int):
    """Run planned searches one at a time to cap peak embedding memory."""
    batches = []
    for query in queries:
        batches.append(await asyncio.to_thread(retrieve_code, query, repo_id, top_k))
    return batches


@router.get("/{repo_id}/churn")
async def repository_churn(repo_id: int, days: int = 30):
    if days < 1 or days > 365:
        raise HTTPException(status_code=400, detail="days must be between 1 and 365")
    conn = await asyncpg.connect(ASYNC_PG_DSN, ssl=ssl_context)
    try:
        rows = await conn.fetch(
            """
            SELECT commit_timestamp::date AS date,
                   SUM(additions)::bigint AS additions,
                   SUM(deletions)::bigint AS deletions,
                   SUM(changes)::bigint AS changes,
                   COUNT(*)::bigint AS files_changed
            FROM public.file_commits
            WHERE repo_id = $1 AND commit_timestamp >= now() - ($2 * interval '1 day')
            GROUP BY commit_timestamp::date
            ORDER BY date
        """,
            repo_id,
            days,
        )
    finally:
        await conn.close()
    return {"repo_id": repo_id, "days": days, "data": [dict(row) for row in rows]}


@router.get("/{repo_id}/hotspots")
async def repository_hotspots(repo_id: int, days: int = 90, limit: int = 12):
    """Rank frequently changed files and pairs that change in the same commits."""
    if days < 1 or days > 365:
        raise HTTPException(status_code=400, detail="days must be between 1 and 365")
    if limit < 1 or limit > 50:
        raise HTTPException(status_code=400, detail="limit must be between 1 and 50")

    conn = await asyncpg.connect(ASYNC_PG_DSN, ssl=ssl_context)
    try:
        files = await conn.fetch(
            """
            SELECT filename,
                   COUNT(DISTINCT commit_sha)::bigint AS commit_count,
                   SUM(additions)::bigint AS additions,
                   SUM(deletions)::bigint AS deletions,
                   SUM(changes)::bigint AS changes
            FROM public.file_commits
            WHERE repo_id = $1
              AND commit_timestamp >= now() - ($2 * interval '1 day')
            GROUP BY filename
            ORDER BY commit_count DESC, changes DESC, filename
            LIMIT $3
            """,
            repo_id,
            days,
            limit,
        )
        co_changes = await conn.fetch(
            """
            SELECT left_file.filename AS file_a,
                   right_file.filename AS file_b,
                   COUNT(DISTINCT left_file.commit_sha)::bigint AS shared_commits
            FROM public.file_commits AS left_file
            JOIN public.file_commits AS right_file
              ON right_file.repo_id = left_file.repo_id
             AND right_file.commit_sha = left_file.commit_sha
             AND right_file.filename > left_file.filename
            WHERE left_file.repo_id = $1
              AND left_file.commit_timestamp >= now() - ($2 * interval '1 day')
              AND right_file.commit_timestamp >= now() - ($2 * interval '1 day')
            GROUP BY left_file.filename, right_file.filename
            HAVING COUNT(DISTINCT left_file.commit_sha) >= 2
            ORDER BY shared_commits DESC, file_a, file_b
            LIMIT $3
            """,
            repo_id,
            days,
            limit,
        )
    finally:
        await conn.close()

    return {
        "repo_id": repo_id,
        "days": days,
        "files": [dict(row) for row in files],
        "co_changes": [dict(row) for row in co_changes],
    }


@router.post("/search")
async def search_repository_code(request: CodeSearchRequest):
    """Search indexed Java chunks for a repository."""
    try:
        results = await asyncio.to_thread(
            retrieve_code, request.query, request.repo_id, request.top_k
        )
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Code search is unavailable") from exc
    return {"repo_id": request.repo_id, "results": results}


@router.post("/ask")
@trace_endpoint()
async def ask_repository(request: CodeSearchRequest):
    """Plan a question, retrieve evidence for each part, and merge results."""
    thread_id = request.thread_id or str(uuid.uuid4())
    async with async_session() as session:
        history_result = await session.execute(
            select(ChatMessage)
            .where(ChatMessage.thread_id == thread_id)
            .order_by(ChatMessage.created_at.desc())
            .limit(8)
        )
        history = list(reversed(history_result.scalars().all()))
    history_context = "\n".join(f"{m.role}: {m.content}" for m in history)
    contextual_question = (
        f"Prior conversation:\n{history_context}\n\nCurrent question: {request.query}"
        if history_context
        else request.query
    )
    try:
        subqueries = await plan_query(contextual_question)

        batches = await _retrieve_queries_sequentially(subqueries, request.repo_id, request.top_k)
        evidence = [
            dict(item, matched_query=query)
            for query, batch in zip(subqueries, batches)
            for item in batch
        ]
        critique = await critique_evidence(contextual_question, evidence)
        followups = critique["follow_up_queries"] if not critique["sufficient"] else []
        if followups:
            followup_batches = await _retrieve_queries_sequentially(
                followups, request.repo_id, request.top_k
            )
            evidence.extend(
                dict(item, matched_query=query)
                for query, batch in zip(followups, followup_batches)
                for item in batch
            )
            subqueries.extend(followups)
        synthesis = await synthesize_answer(contextual_question, evidence)
    except Exception as exc:
        logger.exception(
            "Repository ask failed (repo_id=%s, provider=%s)",
            request.repo_id,
            settings.LLM_PROVIDER,
        )
        raise HTTPException(status_code=503, detail="Repository retrieval is unavailable") from exc

    results = []
    seen = set()
    for result in evidence:
        key = (
            result.get("file_path"),
            result.get("start_line"),
            result.get("end_line"),
            result.get("text"),
        )
        if key in seen:
            continue
        seen.add(key)
        results.append(result)
    results.sort(key=lambda item: item.get("score") or 0, reverse=True)
    citations = [
        {
            "file_path": evidence[i].get("file_path"),
            "start_line": evidence[i].get("start_line"),
            "end_line": evidence[i].get("end_line"),
            "text": evidence[i].get("text"),
        }
        for i in synthesis["source_ids"]
    ]
    answer = synthesis["answer"]
    async with async_session() as session:
        session.add_all(
            [
                ChatMessage(
                    thread_id=thread_id, repo_id=request.repo_id, role="user", content=request.query
                ),
                ChatMessage(
                    thread_id=thread_id,
                    repo_id=request.repo_id,
                    role="assistant",
                    content=answer,
                    citations=citations,
                ),
            ]
        )
        await session.commit()
    cache_key = f"chat:{thread_id}"
    await redis.set(
        cache_key,
        json.dumps(
            [{"role": m.role, "content": m.content} for m in history]
            + [{"role": "user", "content": request.query}, {"role": "assistant", "content": answer}]
        ),
        ex=3600,
    )
    return {
        "repo_id": request.repo_id,
        "thread_id": thread_id,
        "subqueries": subqueries,
        "critique": critique,
        "answer": synthesis["answer"],
        "citations": citations,
        "results": results[: request.top_k],
    }


@router.get("/threads/{thread_id}")
async def get_chat_thread(thread_id: str):
    key = f"chat:{thread_id}"
    cached = await redis.get(key)
    if cached:
        return {"thread_id": thread_id, "messages": json.loads(cached), "cached": True}
    async with async_session() as session:
        result = await session.execute(
            select(ChatMessage)
            .where(ChatMessage.thread_id == thread_id)
            .order_by(ChatMessage.created_at.asc())
        )
        messages = [
            {
                "role": m.role,
                "content": m.content,
                "citations": m.citations,
                "created_at": m.created_at.isoformat(),
            }
            for m in result.scalars().all()
        ]
    await redis.set(key, json.dumps(messages), ex=3600)
    return {"thread_id": thread_id, "messages": messages, "cached": False}


@router.post("/ingest", status_code=status.HTTP_202_ACCEPTED)
async def ingest_repository(request: RepositoryIngestRequest):

    parsed = urlparse(str(request.repo_url))

    if parsed.hostname not in {"github.com", "www.github.com"}:
        raise HTTPException(status_code=400, detail="Only GitHub repositories are supported")

    parts = parsed.path.strip("/").split("/")

    if len(parts) != 2:
        raise HTTPException(status_code=400, detail="Invalid GitHub repository URL")

    owner, repo = parts

    repo = repo.removesuffix(".git")

    try:
        job = await enqueue_ingestion(owner, repo)
    except Exception as exc:
        raise HTTPException(status_code=503, detail="Unable to enqueue ingestion job") from exc

    if job is None:
        raise HTTPException(status_code=503, detail="Unable to enqueue ingestion job")

    return {"message": "Repository ingestion queued", "job_id": job.job_id, "status": "queued"}
