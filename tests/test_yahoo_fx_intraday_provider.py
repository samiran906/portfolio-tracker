"""Offline tests for the Yahoo Finance intraday FX provider."""

import unittest
from datetime import datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pandas as pd

from market_data.errors import MarketDataError
from market_data.providers.yahoo_fx_intraday_provider import (
    YahooFinanceFxIntradayProvider,
    YAHOO_FX_TICKER,
)


class YahooFinanceFxIntradayProviderTests(unittest.TestCase):

    def setUp(self):
        self.now = datetime(2026, 12, 30, 10, 5, 30, tzinfo=timezone.utc)
        self.provider = YahooFinanceFxIntradayProvider(
            clock=lambda: self.now
        )

    @patch("market_data.providers.yahoo_fx_intraday_provider.yf.Ticker")
    def test_returns_latest_completed_candle(self, ticker_factory):
        ticker = MagicMock()
        ticker_factory.return_value = ticker

        ticker.history.return_value = pd.DataFrame(
            {
                "Open": [91.10, 91.20, 91.30],
                "High": [91.20, 91.30, 91.40],
                "Low": [91.00, 91.10, 91.20],
                "Close": [91.15, 91.25, 91.35],
            },
            index=pd.to_datetime(
                [
                    "2026-12-30 10:02:00+00:00",
                    "2026-12-30 10:04:00+00:00",
                    "2026-12-30 10:05:00+00:00",
                ],
                utc=True,
            ),
        )

        bar = self.provider.get_latest()

        self.assertIsNotNone(bar)
        self.assertEqual(
            bar.quote_time,
            datetime(2026, 12, 30, 10, 5, tzinfo=timezone.utc),
        )
        self.assertEqual(bar.close, Decimal("91.25"))
        self.assertEqual(bar.base_currency, "USD")
        self.assertEqual(bar.quote_currency, "INR")

        ticker_factory.assert_called_once_with(YAHOO_FX_TICKER)
        _, kwargs = ticker.history.call_args
        self.assertEqual(kwargs["period"], "1d")
        self.assertEqual(kwargs["interval"], "1m")

    @patch("market_data.providers.yahoo_fx_intraday_provider.yf.Ticker")
    def test_ignores_unfinished_candle(self, ticker_factory):
        ticker_factory.return_value.history.return_value = pd.DataFrame(
            {"Close": [91.25]},
            index=pd.to_datetime(
                ["2026-12-30 10:05:00+00:00"],
                utc=True,
            ),
        )

        self.assertIsNone(self.provider.get_latest())

    @patch("market_data.providers.yahoo_fx_intraday_provider.yf.Ticker")
    def test_empty_history_returns_none(self, ticker_factory):
        ticker_factory.return_value.history.return_value = pd.DataFrame()

        self.assertIsNone(self.provider.get_latest())

    @patch("market_data.providers.yahoo_fx_intraday_provider.yf.Ticker")
    def test_invalid_close_is_skipped(self, ticker_factory):
        ticker_factory.return_value.history.return_value = pd.DataFrame(
            {"Close": [None, 0, "invalid"]},
            index=pd.to_datetime(
                [
                    "2026-12-30 10:01:00+00:00",
                    "2026-12-30 10:02:00+00:00",
                    "2026-12-30 10:03:00+00:00",
                ],
                utc=True,
            ),
        )

        self.assertIsNone(self.provider.get_latest())

    @patch("market_data.providers.yahoo_fx_intraday_provider.yf.Ticker")
    def test_provider_exception_is_wrapped(self, ticker_factory):
        ticker_factory.return_value.history.side_effect = TimeoutError("offline")

        with self.assertRaises(MarketDataError):
            self.provider.get_latest()

    def test_naive_provider_clock_is_rejected(self):
        provider = YahooFinanceFxIntradayProvider(
            clock=lambda: datetime(2026, 12, 30, 10, 5)
        )

        with patch(
            "market_data.providers.yahoo_fx_intraday_provider.yf.Ticker"
        ) as ticker_factory:
            ticker_factory.return_value.history.return_value = pd.DataFrame(
                {"Close": [91.25]},
                index=pd.to_datetime(
                    ["2026-12-30 10:01:00+00:00"],
                    utc=True,
                ),
            )

            with self.assertRaises(ValueError):
                provider.get_latest()


if __name__ == "__main__":
    unittest.main()
