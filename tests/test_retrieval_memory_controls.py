import asyncio
import threading
import time
import unittest
from unittest.mock import patch

from app.api.repos import _retrieve_queries_sequentially


class RetrievalMemoryControlsTests(unittest.TestCase):
    def test_planned_retrievals_run_one_at_a_time_in_order(self):
        active = 0
        peak_active = 0
        active_lock = threading.Lock()
        completed = []

        def retrieve(query, repo_id, top_k):
            nonlocal active, peak_active
            with active_lock:
                active += 1
                peak_active = max(peak_active, active)
            time.sleep(0.02)
            completed.append((query, repo_id, top_k))
            with active_lock:
                active -= 1
            return [query]

        with patch("app.api.repos.retrieve_code", side_effect=retrieve):
            batches = asyncio.run(
                _retrieve_queries_sequentially(["first", "second", "third"], 42, 4)
            )

        self.assertEqual(batches, [["first"], ["second"], ["third"]])
        self.assertEqual(peak_active, 1)
        self.assertEqual(
            completed,
            [("first", 42, 4), ("second", 42, 4), ("third", 42, 4)],
        )


if __name__ == "__main__":
    unittest.main()
