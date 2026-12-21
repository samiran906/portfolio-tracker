"""Tests for the dashboard quote-refresh endpoint."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from flask import Flask

from market_data.flask_routes import create_market_data_blueprint


class FakeCursor:
    def __init__(self, fetchone_values):
        self.fetchone_values = list(fetchone_values)
        self.executed_sql = []
        self.fail_on_sql = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, sql, params=None):
        self.executed_sql.append((sql, params))
        if self.fail_on_sql and self.fail_on_sql in sql:
            raise RuntimeError("Simulated cooldown persistence failure")

    def fetchone(self):
        if not self.fetchone_values:
            raise AssertionError("Unexpected fetchone() call")
        return self.fetchone_values.pop(0)


class FakeConnection:
    def __init__(self, cursor):
        self.fake_cursor = cursor
        self.commit_count = 0
        self.rollback_count = 0

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def cursor(self):
        return self.fake_cursor

    def commit(self):
        self.commit_count += 1

    def rollback(self):
        self.rollback_count += 1


class QuoteRefreshRouteTests(unittest.TestCase):

    def make_client(self, fetchone_values, securities=None):
        self.cursor = FakeCursor(fetchone_values)
        self.connection = FakeConnection(self.cursor)
        self.connection_factory = MagicMock(
            return_value=self.connection
        )

        self.service = MagicMock()
        self.service.refresh_quote_result.return_value = SimpleNamespace(
            status="success",
            records_written=1,
            provider="NSE",
            fallback_reason=None,
            error=None,
        )

        self.storage = MagicMock()
        self.storage.get_active_market_data_securities.return_value = (
            securities or []
        )

        app = Flask(__name__)

        with patch(
            "market_data.flask_routes.MarketDataStorage",
            return_value=self.storage,
        ), patch(
            "market_data.quote_batch.MarketSessionCalendar"
        ) as market_sessions_class:
            market_sessions_class.return_value.check.return_value = (
                True,
                None,
            )
            blueprint = create_market_data_blueprint(
                self.connection_factory,
                self.service,
            )

        app.register_blueprint(blueprint)
        app.testing = True
        return app.test_client()

    def executed_sql(self):
        return [sql for sql, _ in self.cursor.executed_sql]

    def test_successful_batch_records_cooldown_and_unlocks(self):
        securities = [
            {
                "security_id": 1,
                "name": "Test Stock",
                "instrument_type": "STOCK",
                "currency": "INR",
                "account_name": "Zerodha",
                "active_association_count": 1,
            },
            {
                "security_id": 2,
                "name": "Test Fund",
                "instrument_type": "MUTUAL_FUND",
                "account_name": "Paytm Money",
                "active_association_count": 1,
            },
        ]

        client = self.make_client(
            [
                {"acquired": True},
                {"retry_after_seconds": 0},
            ],
            securities,
        )

        response = client.post("/api/market-data/quotes/refresh")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(response.json["status"], "completed")
        self.assertEqual(response.json["attempted"], 1)
        self.assertEqual(response.json["skipped_count"], 1)

        self.service.refresh_quote_result.assert_called_once()
        self.assertEqual(
            self.service.refresh_quote_result.call_args.args[0]["security_id"],
            1,
        )

        sql = self.executed_sql()
        self.assertTrue(
            any("INSERT INTO market_data_refresh_state" in q for q in sql)
        )
        self.assertTrue(
            any("pg_advisory_unlock" in q for q in sql)
        )

    def test_cooldown_returns_429_and_unlocks(self):
        client = self.make_client([
            {"acquired": True},
            {"retry_after_seconds": 25},
        ])

        response = client.post("/api/market-data/quotes/refresh")

        self.assertEqual(response.status_code, 429)
        self.assertEqual(response.json["status"], "cooldown")
        self.assertEqual(response.json["retry_after_seconds"], 25)

        self.assertFalse(
            any("INSERT INTO market_data_refresh_state" in q
                for q in self.executed_sql())
        )
        self.assertTrue(
            any("pg_advisory_unlock" in q for q in self.executed_sql())
        )
        self.storage.get_active_market_data_securities.assert_not_called()

    def test_concurrent_refresh_returns_202(self):
        client = self.make_client([
            {"acquired": False},
        ])

        response = client.post("/api/market-data/quotes/refresh")

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json["status"], "already_running")

        self.assertEqual(len(self.cursor.executed_sql), 1)
        self.storage.get_active_market_data_securities.assert_not_called()
        self.service.refresh_quote_result.assert_not_called()

    def test_batch_exception_does_not_record_cooldown_and_unlocks(self):
        client = self.make_client([
            {"acquired": True},
            {"retry_after_seconds": 0},
        ])

        self.storage.get_active_market_data_securities.side_effect = (
            RuntimeError("Simulated storage failure")
        )

        response = client.post("/api/market-data/quotes/refresh")

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json["status"], "failed")

        sql = self.executed_sql()
        self.assertFalse(
            any("INSERT INTO market_data_refresh_state" in q for q in sql)
        )
        self.assertTrue(
            any("pg_advisory_unlock" in q for q in sql)
        )


    def test_cooldown_write_failure_rolls_back_and_unlocks(self):
        client = self.make_client([
            {"acquired": True},
            {"retry_after_seconds": 0},
        ])

        self.cursor.fail_on_sql = "INSERT INTO market_data_refresh_state"

        response = client.post("/api/market-data/quotes/refresh")

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json["status"], "failed")
        self.assertIn(
            "Simulated cooldown persistence failure",
            response.json["error"],
        )

        sql = self.executed_sql()

        self.assertTrue(
            any("INSERT INTO market_data_refresh_state" in q for q in sql)
        )
        self.assertTrue(
            any("pg_advisory_unlock" in q for q in sql)
        )
        self.assertGreaterEqual(self.connection.rollback_count, 1)


if __name__ == "__main__":
    unittest.main()
