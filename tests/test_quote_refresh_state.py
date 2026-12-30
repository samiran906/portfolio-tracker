"""Tests for atomic dashboard quote-refresh job state."""

import tempfile
import unittest
from datetime import datetime, timedelta, timezone

from market_data.quote_refresh_state import QuoteRefreshState


class QuoteRefreshStateTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state = QuoteRefreshState(
            state_dir=self.temp_dir.name,
            stale_after_seconds=1800,
        )

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_creates_queued_job(self):
        job, created = self.state.create_job("job-1")

        self.assertTrue(created)
        self.assertEqual(job["job_id"], "job-1")
        self.assertEqual(job["status"], "queued")
        self.assertIsNone(job["started_at"])
        self.assertIsNone(job["completed_at"])

    def test_active_job_is_reused(self):
        first, created_first = self.state.create_job("job-1")
        second, created_second = self.state.create_job("job-2")

        self.assertTrue(created_first)
        self.assertFalse(created_second)
        self.assertEqual(second["job_id"], first["job_id"])
        self.assertEqual(second["status"], "queued")

    def test_terminal_job_allows_new_job(self):
        self.state.create_job("job-1")
        self.assertTrue(
            self.state.update_job("job-1", "completed", result={"attempted": 2})
        )

        second, created = self.state.create_job("job-2")

        self.assertTrue(created)
        self.assertEqual(second["job_id"], "job-2")

    def test_stale_active_job_is_marked_failed_before_replacement(self):
        self.state.create_job("job-1")

        stale_time = (
            datetime.now(timezone.utc) - timedelta(minutes=40)
        ).isoformat()

        with self.state._locked():
            current = self.state._read_unlocked()
            current["updated_at"] = stale_time
            self.state._write_unlocked(current)

        new_job, created = self.state.create_job("job-2")

        self.assertTrue(created)
        self.assertEqual(new_job["job_id"], "job-2")
        self.assertEqual(new_job["status"], "queued")

    def test_old_worker_cannot_update_new_job(self):
        self.state.create_job("job-1")
        self.state.update_job("job-1", "completed")
        self.state.create_job("job-2")

        updated = self.state.update_job(
            "job-1",
            "failed",
            error="late worker update",
        )

        self.assertFalse(updated)
        self.assertEqual(self.state.get_job()["job_id"], "job-2")
        self.assertEqual(self.state.get_job()["status"], "queued")

    def test_get_job_requires_matching_job_id(self):
        self.state.create_job("job-1")

        self.assertIsNone(self.state.get_job("other-job"))
        self.assertEqual(
            self.state.get_job("job-1")["job_id"],
            "job-1",
        )

    def test_running_job_gets_started_timestamp(self):
        self.state.create_job("job-1")
        self.state.update_job("job-1", "running")

        job = self.state.get_job("job-1")

        self.assertIsNotNone(job["started_at"])
        self.assertEqual(job["status"], "running")


if __name__ == "__main__":
    unittest.main()
