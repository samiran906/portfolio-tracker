"""Tests for the asynchronous dashboard quote-refresh worker."""

import unittest
from unittest.mock import MagicMock, patch

from market_data import quote_refresh_worker as worker


class FakeCursor:
    def __init__(self, fetch_results):
        self.fetch_results = list(fetch_results)
        self.executed = []

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, query, params=None):
        self.executed.append((query, params))

    def fetchone(self):
        if not self.fetch_results:
            return None
        return self.fetch_results.pop(0)


class FakeConnection:
    def __init__(self, fetch_results):
        self.fake_cursor = FakeCursor(fetch_results)
        self.commit_count = 0
        self.rollback_count = 0
        self.close_count = 0

    def cursor(self):
        return self.fake_cursor

    def commit(self):
        self.commit_count += 1

    def rollback(self):
        self.rollback_count += 1

    def close(self):
        self.close_count += 1


class FakeState:
    def __init__(self, update_result=True):
        self.updates = []
        self.update_result = update_result

    def update_job(self, job_id, status, **fields):
        self.updates.append((job_id, status, fields))
        return self.update_result

    def status(self):
        return [item[1] for item in self.updates]


class QuoteRefreshWorkerTests(unittest.TestCase):

    def setUp(self):
        self.state = FakeState()
        self.storage = MagicMock()
        self.service = MagicMock()
        self.runner = MagicMock()

        self.storage.get_active_market_data_securities.return_value = [
            {"security_id": 101, "instrument_type": "STOCK"}
        ]

        self.report = {
            "attempted": 1,
            "succeeded": 1,
            "failed": 0,
            "records_written": 1,
            "results": [],
            "skipped": [],
            "unchanged": 0,
            "no_data": 0,
            "skipped_count": 0,
        }
        self.runner.execute.return_value = self.report

    def run_worker(self, connection):
        with (
            patch.object(
                worker, "MarketDataStorage", return_value=self.storage
            ),
            patch.object(
                worker, "QuoteBatchRunner", return_value=self.runner
            ),
        ):
            return worker.run_quote_refresh(
                "job-test",
                connection_factory=MagicMock(return_value=connection),
                market_data_service=self.service,
                state_manager=self.state,
            )

    def test_success_completes_job_persists_cooldown_and_releases_lock(self):
        connection = FakeConnection([
            {"acquired": True},
            {"retry_after_seconds": 0},
        ])

        result = self.run_worker(connection)

        self.assertEqual(result, 0)
        self.assertEqual(
            self.state.status(),
            ["running", "completed"],
        )
        self.storage.get_active_market_data_securities.assert_called_once()
        self.runner.execute.assert_called_once()
        self.assertEqual(
            self.state.updates[-1][2]["result"],
            self.report,
        )

        sql = [query for query, _ in connection.fake_cursor.executed]
        self.assertTrue(any("INSERT INTO market_data_refresh_state" in q for q in sql))
        self.assertTrue(any("pg_advisory_unlock" in q for q in sql))
        self.assertEqual(connection.close_count, 1)

    def test_obsolete_job_exits_without_opening_database_connection(self):
        self.state.update_result = False
        connection_factory = MagicMock()

        with (
            patch.object(
                worker, "MarketDataStorage", return_value=self.storage
            ),
            patch.object(
                worker, "QuoteBatchRunner", return_value=self.runner
            ),
        ):
            result = worker.run_quote_refresh(
                "old-job",
                connection_factory=connection_factory,
                market_data_service=self.service,
                state_manager=self.state,
            )

        self.assertEqual(result, 0)
        connection_factory.assert_not_called()
        self.storage.get_active_market_data_securities.assert_not_called()
        self.runner.execute.assert_not_called()

    def test_advisory_lock_contention_marks_already_running(self):
        connection = FakeConnection([
            {"acquired": False},
        ])

        result = self.run_worker(connection)

        self.assertEqual(result, 0)
        self.assertEqual(
            self.state.status(),
            ["running", "already_running"],
        )
        self.storage.get_active_market_data_securities.assert_not_called()
        self.runner.execute.assert_not_called()

        sql = [query for query, _ in connection.fake_cursor.executed]
        self.assertFalse(any("pg_advisory_unlock" in q for q in sql))
        self.assertEqual(connection.close_count, 1)

    def test_cooldown_marks_job_without_running_batch(self):
        connection = FakeConnection([
            {"acquired": True},
            {"retry_after_seconds": 23},
        ])

        result = self.run_worker(connection)

        self.assertEqual(result, 0)
        self.assertEqual(
            self.state.status(),
            ["running", "cooldown"],
        )
        self.assertEqual(
            self.state.updates[-1][2]["retry_after_seconds"],
            23,
        )
        self.storage.get_active_market_data_securities.assert_not_called()
        self.runner.execute.assert_not_called()

        sql = [query for query, _ in connection.fake_cursor.executed]
        self.assertFalse(any("INSERT INTO market_data_refresh_state" in q for q in sql))
        self.assertTrue(any("pg_advisory_unlock" in q for q in sql))
        self.assertEqual(connection.close_count, 1)

    def test_batch_exception_marks_failed_and_releases_lock(self):
        connection = FakeConnection([
            {"acquired": True},
            {"retry_after_seconds": 0},
        ])
        self.runner.execute.side_effect = RuntimeError("simulated batch failure")

        result = self.run_worker(connection)

        self.assertEqual(result, 1)
        self.assertEqual(
            self.state.status(),
            ["running", "failed"],
        )
        self.assertIn(
            "simulated batch failure",
            self.state.updates[-1][2]["error"],
        )

        sql = [query for query, _ in connection.fake_cursor.executed]
        self.assertFalse(any("INSERT INTO market_data_refresh_state" in q for q in sql))
        self.assertTrue(any("pg_advisory_unlock" in q for q in sql))
        self.assertGreaterEqual(connection.rollback_count, 1)
        self.assertEqual(connection.close_count, 1)


if __name__ == "__main__":
    unittest.main()
