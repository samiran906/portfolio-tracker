"""Offline tests for intraday FX persistence."""

import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock

from market_data.fx_intraday_models import FxIntradayBar
from market_data.fx_intraday_storage import FxIntradayStorage


class FxIntradayStorageTests(unittest.TestCase):

    def setUp(self):
        self.connection = MagicMock()
        self.cursor = MagicMock()

        self.connection.__enter__.return_value = self.connection
        self.connection.cursor.return_value.__enter__.return_value = self.cursor

        self.storage = FxIntradayStorage(
            lambda: self.connection
        )

    def make_bar(self, minute=5, close="91.25", pair=("USD", "INR")):
        return FxIntradayBar(
            quote_time=datetime(
                2026, 12, 30, 10, minute, tzinfo=timezone.utc
            ),
            base_currency=pair[0],
            quote_currency=pair[1],
            open=Decimal("91.20"),
            high=Decimal("91.30"),
            low=Decimal("91.10"),
            close=Decimal(close),
        )

    def test_empty_input_does_not_open_connection(self):
        factory = MagicMock()
        storage = FxIntradayStorage(factory)

        self.assertEqual(storage.save_intraday([]), 0)
        factory.assert_not_called()

    def test_intraday_uses_idempotent_upsert(self):
        bars = [
            self.make_bar(minute=4),
            self.make_bar(minute=5),
        ]

        count = self.storage.save_intraday(bars)

        self.assertEqual(count, 2)
        self.cursor.executemany.assert_called_once()

        sql, values = self.cursor.executemany.call_args.args

        self.assertIn("INSERT INTO fx_intraday_rates", sql)
        self.assertIn(
            "ON CONFLICT (base_currency, quote_currency, quote_time)",
            sql,
        )
        self.assertIn("fetched_at = NOW()", sql)
        self.assertEqual(len(values), 2)
        self.assertEqual(values[0][1:3], ("USD", "INR"))
        self.assertEqual(values[0][6], Decimal("91.25"))
        self.assertEqual(values[0][7], "YAHOO_1M")

    def test_rejects_mixed_currency_pairs(self):
        bars = [
            self.make_bar(),
            self.make_bar(pair=("EUR", "INR")),
        ]

        with self.assertRaisesRegex(ValueError, "same currency pair"):
            self.storage.save_intraday(bars)

        self.cursor.executemany.assert_not_called()

    def test_rejects_non_intraday_records(self):
        with self.assertRaises(TypeError):
            self.storage.save_intraday([object()])

        self.cursor.executemany.assert_not_called()

    def test_get_latest_intraday_rate(self):
        expected = {
            "quote_time": datetime(
                2026, 12, 30, 10, 5, tzinfo=timezone.utc
            ),
            "close_rate": Decimal("91.25"),
            "provider": "YAHOO_1M",
            "fetched_at": datetime(
                2026, 12, 30, 10, 5, 2, tzinfo=timezone.utc
            ),
        }
        self.cursor.fetchone.return_value = expected

        result = self.storage.get_latest_intraday_rate("usd", "inr")

        self.assertEqual(result, expected)
        self.cursor.execute.assert_called_once()

        sql, values = self.cursor.execute.call_args.args
        self.assertIn("FROM fx_intraday_rates", sql)
        self.assertIn("quote_time <= NOW()", sql)
        self.assertIn("ORDER BY quote_time DESC", sql)
        self.assertEqual(values, ("USD", "INR"))

    def test_latest_rate_returns_none_when_no_rows(self):
        self.cursor.fetchone.return_value = None

        self.assertIsNone(
            self.storage.get_latest_intraday_rate("USD", "INR")
        )

    def test_rejects_identical_currency_pair(self):
        with self.assertRaises(ValueError):
            self.storage.get_latest_intraday_rate("USD", "USD")

        self.cursor.execute.assert_not_called()


if __name__ == "__main__":
    unittest.main()
