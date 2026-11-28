import asyncio

import asyncpg

from app.database import ASYNC_PG_DSN, ssl_context
from app.services.churn_processor import process_and_save_file_churn
from app.services.github_client import GitHubClient
from app.services.semantic_processor import (
    clear_repository_vectors,
    extract_java_chunks,
    index_chunks,
)


async def fetch_repository(owner, repo):

    github = GitHubClient()

    metadata = await github.get_repository(owner, repo)

    branch = metadata["default_branch"]

    tree = await github.get_default_branch_tree(owner, repo, branch)

    commits = await github.get_commits(owner, repo)

    return {
        "owner": owner,
        "repo": repo,
        "branch": branch,
        "repository_id": metadata["id"],
        "tree": tree["tree"],
        "commits": commits,
    }


async def initial_repository_ingestion(ctx, owner, repo):
    """Fetch repository history, save file churn, and index Java source."""
    github = GitHubClient()
    metadata = await github.get_repository(owner, repo)
    repo_id = int(metadata["id"])
    commits = await github.get_commits(owner, repo)

    # GitHub's list endpoint omits per-file stats; fetch commit details.
    details = await asyncio.gather(
        *(github.get_commit_details(owner, repo, commit["sha"]) for commit in commits)
    )
    db_pool = await asyncpg.create_pool(ASYNC_PG_DSN, ssl=ssl_context, min_size=1, max_size=3)
    try:
        churn = await process_and_save_file_churn(db_pool, repo_id, details)
    finally:
        await db_pool.close()

    tree = await github.get_default_branch_tree(owner, repo, metadata["default_branch"])
    await asyncio.to_thread(clear_repository_vectors, repo_id)
    indexed = 0
    for item in tree.get("tree", []):
        path = item.get("path", "")
        if item.get("type") != "blob" or not path.endswith(".java"):
            continue
        content = await github.get_file_content(owner, repo, path)
        chunks = extract_java_chunks(content)
        await asyncio.to_thread(index_chunks, chunks, repo_id, path)
        indexed += len(chunks)
    return {"repo_id": repo_id, "commits": len(details), "churn": churn, "indexed_chunks": indexed}
