from datetime import datetime

import polars as pl

INSERT_FILE_CHURN_QUERY = """
    INSERT INTO file_commits (
        repo_id,
        commit_sha,
        filename,
        additions,
        deletions,
        changes,
        status,
        commit_timestamp
    )
    VALUES ($1, $2, $3, $4, $5, $6, $7, $8::timestamptz)

    ON CONFLICT (repo_id, commit_sha, filename)
    DO UPDATE SET
        additions = EXCLUDED.additions,
        deletions = EXCLUDED.deletions,
        changes = EXCLUDED.changes,
        status = EXCLUDED.status,
        commit_timestamp = EXCLUDED.commit_timestamp;
"""


def process_file_churn(commits):
    """
    Extract file-level changes from GitHub commit details
    and return them as a Polars DataFrame.

    Expected input:
    Each commit must contain:
        sha
        files: [
            {
                filename,
                additions,
                deletions,
                changes,
                status
            }
        ]
    """

    records = []

    for commit in commits:
        sha = commit["sha"]
        commit_timestamp = commit.get("commit", {}).get("author", {}).get("date") or commit.get(
            "commit", {}
        ).get("committer", {}).get("date")
        if commit_timestamp:
            commit_timestamp = datetime.fromisoformat(commit_timestamp.replace("Z", "+00:00"))

        for file in commit.get("files", []):
            records.append(
                {
                    "commit_sha": sha,
                    "filename": file["filename"],
                    "additions": file.get("additions", 0),
                    "deletions": file.get("deletions", 0),
                    "changes": file.get("changes", 0),
                    "status": file.get("status"),
                    "commit_timestamp": commit_timestamp,
                }
            )

    if not records:
        return pl.DataFrame()

    return pl.DataFrame(records)


async def save_file_churn(pool, repo_id, df):
    """
    Insert file-level commit records into Neon PostgreSQL.

    Uses UPSERT to avoid duplicate records when the same
    repository commits are processed again.
    """

    if df.is_empty():
        return 0

    rows = [
        (
            repo_id,
            row["commit_sha"],
            row["filename"],
            row["additions"],
            row["deletions"],
            row["changes"],
            row["status"],
            row["commit_timestamp"],
        )
        for row in df.iter_rows(named=True)
    ]

    async with pool.acquire() as conn:
        async with conn.transaction():
            await conn.executemany(INSERT_FILE_CHURN_QUERY, rows)

    return len(rows)


async def process_and_save_file_churn(pool, repo_id, commits):
    """
    Complete pipeline:
        GitHub commit details
            -> Polars DataFrame
            -> Neon PostgreSQL
    """

    df = process_file_churn(commits)

    if df.is_empty():
        return {"processed": 0, "inserted_or_updated": 0}

    saved_count = await save_file_churn(pool=pool, repo_id=repo_id, df=df)

    return {"processed": df.height, "inserted_or_updated": saved_count}
