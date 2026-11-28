import asyncio
import unittest
from unittest.mock import AsyncMock, patch

from app.main import process_push_event
from app.services.github_client import GitHubClient


class IncrementalSyncTests(unittest.TestCase):
    def test_paginated_commit_file_collection_handles_rename_delete_and_java_only(self):
        client = GitHubClient()
        commits = [{"sha": f"sha-{i}"} for i in range(100)]

        async def details(owner, repo, sha):
            if sha == "sha-0":
                return {
                    "files": [
                        {
                            "filename": "src/New.java",
                            "previous_filename": "src/Old.java",
                            "status": "renamed",
                        },
                        {"filename": "README.md", "status": "modified"},
                    ]
                }
            if sha == "last":
                return {"files": [{"filename": "src/Gone.java", "status": "removed"}]}
            return {"files": []}

        get_mock = AsyncMock(
            side_effect=[
                {"commits": commits},
                {"commits": [{"sha": "last"}]},
            ]
        )
        commit_details_mock = AsyncMock(side_effect=details)
        with (
            patch.object(client, "get", get_mock),
            patch.object(client, "get_commit_details", commit_details_mock),
        ):
            changed = asyncio.run(client.get_changed_files_between("o", "r", "before", "after"))
        self.assertEqual(
            changed,
            {
                "src/New.java": "renamed",
                "src/Old.java": "removed",
                "src/Gone.java": "removed",
            },
        )
        self.assertEqual(get_mock.await_count, 2)

    def test_push_event_updates_only_changed_java_paths(self):
        event = type(
            "Event",
            (),
            {
                "payload": {
                    "repository": {"id": 12, "full_name": "owner/repo"},
                    "before": "a" * 40,
                    "after": "b" * 40,
                }
            },
        )()
        client = GitHubClient()
        changed_files_mock = AsyncMock(
            return_value={
                "src/A.java": "modified",
                "src/Deleted.java": "removed",
            }
        )
        get_content_mock = AsyncMock(return_value="class A {}")

        with (
            patch("app.main.GitHubClient", return_value=client),
            patch.object(client, "get_changed_files_between", changed_files_mock),
            patch.object(client, "get_file_content_at_ref", get_content_mock),
            patch("app.main.clear_file_vectors") as clear,
            patch("app.main.index_chunks") as index,
        ):
            result = asyncio.run(process_push_event(event))
        self.assertEqual(result["updated_files"], 2)
        self.assertEqual(result["indexed_chunks"], 1)
        self.assertEqual(clear.call_count, 2)
        index.assert_called_once()
        self.assertEqual(get_content_mock.await_count, 1)


if __name__ == "__main__":
    unittest.main()
