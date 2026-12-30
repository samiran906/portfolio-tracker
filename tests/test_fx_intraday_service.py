"""Offline tests for intraday FX refresh orchestration."""

import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock

from market_data.fx_intraday_models import FxIntradayBar
from market_data.fx_intraday_service import FxIntradayService


class FxIntradayServiceTests(unittest.TestCase):

    def setUp(self):
        self.storage = MagicMock()
        self.provider = MagicMock()
        self.service = FxIntradayService(self.storage, self.provider)

        self.bar = FxIntradayBar(
            quote_time=datetime(2026, 12, 30, 10, 5, tzinfo=timezone.utc),
            base_currency="USD",
            quote_currency="INR",
            close=Decimal("91.25"),
        )

    def test_refresh_saves_latest_bar(self):
        self.provider.get_latest.return_value = self.bar
        self.storage.save_intraday.return_value = 1

        result = self.service.refresh_latest()

        self.assertEqual(result["status"], "success")
        self.assertEqual(result["records_written"], 1)
        self.assertEqual(result["quote_time"], self.bar.quote_time)
        self.assertEqual(result["provider"], "YAHOO_1M")
        self.storage.save_intraday.assert_called_once_with([self.bar])

    def test_no_data_does_not_write_to_storage(self):
        self.provider.get_latest.return_value = None

        result = self.service.refresh_latest()

        self.assertEqual(result["status"], "no_data")
        self.assertEqual(result["records_written"], 0)
        self.assertIsNone(result["quote_time"])
        self.storage.save_intraday.assert_not_called()

    def test_zero_records_written_returns_unchanged(self):
        self.provider.get_latest.return_value = self.bar
        self.storage.save_intraday.return_value = 0

        result = self.service.refresh_latest()

        self.assertEqual(result["status"], "unchanged")
        self.assertEqual(result["records_written"], 0)

    def test_provider_exception_propagates(self):
        self.provider.get_latest.side_effect = RuntimeError("provider failure")

        with self.assertRaisesRegex(RuntimeError, "provider failure"):
            self.service.refresh_latest()

        self.storage.save_intraday.assert_not_called()

    def test_storage_exception_propagates(self):
        self.provider.get_latest.return_value = self.bar
        self.storage.save_intraday.side_effect = RuntimeError("database failure")

        with self.assertRaisesRegex(RuntimeError, "database failure"):
            self.service.refresh_latest()


if __name__ == "__main__":
    unittest.main()
