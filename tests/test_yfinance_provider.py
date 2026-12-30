"""Offline tests for the Yahoo Finance provider."""

import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock, patch

import pandas as pd

from market_data.models import MarketQuote, PriceBar
from market_data.errors import MarketDataError
from market_data.providers.yfinance_provider import (
    MarketDataError,
    YahooFinanceProvider,
    _valid_ticker,
)


class TickerValidationTests(unittest.TestCase):
    def test_accepts_common_tickers(self):
        self.assertEqual(_valid_ticker("RELIANCE.NS"), "RELIANCE.NS")
        self.assertEqual(_valid_ticker("AAPL"), "AAPL")
        self.assertEqual(_valid_ticker("BRK-B"), "BRK-B")

    def test_rejects_blank_or_malformed_tickers(self):
        for value in ("", "  ", "TWO WORDS", "AAPL;DROP", "../AAPL"):
            with self.subTest(value=value):
                with self.assertRaises(ValueError):
                    _valid_ticker(value)


class YahooHistoryTests(unittest.TestCase):
    @patch("market_data.providers.yfinance_provider.yf.Ticker")
    def test_history_normalizes_daily_bars(self, ticker_factory):
        ticker = MagicMock()
        ticker_factory.return_value = ticker
        ticker.fast_info = {"currency": "INR"}
        ticker.history.return_value = pd.DataFrame(
            {
                "Open": [100.0, 102.0],
                "High": [105.0, 106.0],
                "Low": [99.0, 101.0],
                "Close": [103.25, 104.50],
            },
            index=pd.to_datetime(["2026-10-26", "2026-10-27"]),
        )

        bars = YahooFinanceProvider().get_history(
            "RELIANCE.NS",
            date(2026, 10, 26),
            date(2026, 10, 27),
        )

        self.assertEqual(len(bars), 2)
        self.assertIsInstance(bars[0], PriceBar)
        self.assertEqual(bars[0].price_date, date(2026, 10, 26))
        self.assertEqual(bars[0].close, Decimal("103.25"))
        self.assertEqual(bars[0].currency, "INR")
        self.assertEqual(bars[1].close, Decimal("104.5"))

        _, kwargs = ticker.history.call_args
        self.assertEqual(kwargs["end"], "2026-10-28")
        self.assertEqual(kwargs["interval"], "1d")

    @patch("market_data.providers.yfinance_provider.yf.Ticker")
    def test_empty_history_returns_empty_list(self, ticker_factory):
        ticker = MagicMock()
        ticker_factory.return_value = ticker
        ticker.history.return_value = pd.DataFrame()

        result = YahooFinanceProvider().get_history(
            "AAPL",
            date(2026, 10, 1),
            date(2026, 10, 2),
            currency="USD",
        )

        self.assertEqual(result, [])

    @patch("market_data.providers.yfinance_provider.yf.Ticker")
    def test_provider_exception_is_wrapped(self, ticker_factory):
        ticker_factory.return_value.history.side_effect = TimeoutError("offline")

        with self.assertRaises(MarketDataError):
            YahooFinanceProvider().get_history(
                "AAPL",
                date(2026, 10, 1),
                currency="USD",
            )

    def test_rejects_end_date_before_start_date(self):
        with self.assertRaises(ValueError):
            YahooFinanceProvider().get_history(
                "AAPL",
                date(2026, 10, 2),
                date(2026, 10, 1),
                currency="USD",
            )


class YahooQuoteTests(unittest.TestCase):
    @patch("market_data.providers.yfinance_provider.yf.Ticker")
    def test_latest_quote_uses_latest_intraday_bar_and_utc_timestamp(
        self, ticker_factory
    ):
        ticker = MagicMock()
        ticker_factory.return_value = ticker
        ticker.fast_info = {
            "currency": "USD",
            "previous_close": 198.5,
            "timezone": "America/New_York",
        }
        ticker.history.return_value = pd.DataFrame(
            {
                "Open": [198.0, 199.0],
                "High": [199.0, 201.0],
                "Low": [197.0, 198.5],
                "Close": [198.5, 200.25],
            },
            index=pd.DatetimeIndex(
                ["2026-10-26 10:35:00", "2026-10-26 10:36:00"],
                tz="America/New_York",
            ),
        )

        quote = YahooFinanceProvider().get_latest_quote("AAPL")

        self.assertIsInstance(quote, MarketQuote)
        self.assertEqual(quote.price, Decimal("200.25"))
        self.assertEqual(quote.currency, "USD")
        self.assertEqual(quote.previous_close, Decimal("198.5"))
        self.assertEqual(
            quote.quote_time,
            datetime(2026, 10, 26, 14, 36, tzinfo=timezone.utc),
        )

        _, kwargs = ticker.history.call_args
        self.assertEqual(kwargs["period"], "1d")
        self.assertEqual(kwargs["interval"], "1m")

    @patch("market_data.providers.yfinance_provider.yf.Ticker")
    def test_naive_intraday_timestamp_uses_exchange_timezone(
        self, ticker_factory
    ):
        ticker = MagicMock()
        ticker_factory.return_value = ticker
        ticker.fast_info = {
            "currency": "USD",
            "timezone": "America/New_York",
        }
        ticker.history.return_value = pd.DataFrame(
            {"Close": [200.25]},
            index=pd.DatetimeIndex(["2026-10-26 10:35:00"]),
        )

        quote = YahooFinanceProvider().get_latest_quote("AAPL")

        self.assertEqual(
            quote.quote_time,
            datetime(2026, 10, 26, 14, 35, tzinfo=timezone.utc),
        )

    @patch("market_data.providers.yfinance_provider.yf.Ticker")
    def test_naive_timestamp_falls_back_to_utc_without_exchange_timezone(
        self, ticker_factory
    ):
        ticker = MagicMock()
        ticker_factory.return_value = ticker
        ticker.fast_info = {"currency": "USD"}
        ticker.history.return_value = pd.DataFrame(
            {"Close": [200.25]},
            index=pd.DatetimeIndex(["2026-10-26 10:35:00"]),
        )

        quote = YahooFinanceProvider().get_latest_quote("AAPL")

        self.assertEqual(
            quote.quote_time,
            datetime(2026, 10, 26, 10, 35, tzinfo=timezone.utc),
        )

    @patch("market_data.providers.yfinance_provider.yf.Ticker")
    def test_invalid_latest_intraday_close_is_an_error(self, ticker_factory):
        ticker = MagicMock()
        ticker_factory.return_value = ticker
        ticker.fast_info = {"currency": "USD"}
        ticker.history.return_value = pd.DataFrame(
            {"Close": [0]},
            index=pd.DatetimeIndex(
                ["2026-10-26 10:35:00"],
                tz="America/New_York",
            ),
        )

        with self.assertRaises(MarketDataError):
            YahooFinanceProvider().get_latest_quote("AAPL")

    @patch("market_data.providers.yfinance_provider.yf.Ticker")
    def test_empty_quote_history_is_an_error(self, ticker_factory):
        ticker = MagicMock()
        ticker_factory.return_value = ticker
        ticker.history.return_value = pd.DataFrame()

        with self.assertRaises(MarketDataError):
            YahooFinanceProvider().get_latest_quote("AAPL", currency="USD")


    @patch("market_data.providers.yfinance_provider.yf.Ticker")
    def test_quote_survives_previous_close_lookup_failure(self, ticker_factory):
        ticker = MagicMock()
        ticker_factory.return_value = ticker
        class FailingPreviousClose(dict):
            def get(self, key, default=None):
                if key == "previous_close":
                    raise RuntimeError("optional field unavailable")
                return super().get(key, default)

        # The close is valid; only the optional previous-close field fails.
        ticker.fast_info = FailingPreviousClose({
            "currency": "USD",
            "timezone": "America/New_York",
        })
        ticker.history.return_value = pd.DataFrame(
            {"Open": [198.0], "High": [201.0], "Low": [197.0], "Close": [200.25]},
            index=pd.DatetimeIndex(["2026-10-26 10:35:00"]),
        )

        quote = YahooFinanceProvider().get_latest_quote("AAPL")

        self.assertEqual(quote.price, Decimal("200.25"))
        self.assertIsNone(quote.previous_close)


class YahooBatchQuoteTests(unittest.TestCase):
    @patch("market_data.providers.yfinance_provider.yf.download")
    def test_batch_uses_two_downloads_and_builds_all_quote_fields(
        self, download
    ):
        intraday_index = pd.DatetimeIndex(
            ["2026-10-26 10:36:00"],
            tz="America/New_York",
        )
        daily_index = pd.to_datetime(
            ["2026-10-23", "2026-10-26"]
        )

        intraday_aapl = pd.DataFrame(
            {"Open": [199.0], "High": [201.0],
             "Low": [198.5], "Close": [200.25]},
            index=intraday_index,
        )
        intraday_msft = pd.DataFrame(
            {"Open": [510.0], "High": [512.0],
             "Low": [509.0], "Close": [511.50]},
            index=intraday_index,
        )
        daily_aapl = pd.DataFrame(
            {"Open": [195.0, 199.0], "High": [198.0, 202.0],
             "Low": [194.0, 197.0], "Close": [198.5, 200.25]},
            index=daily_index,
        )
        daily_msft = pd.DataFrame(
            {"Open": [505.0, 510.0], "High": [508.0, 513.0],
             "Low": [503.0, 508.0], "Close": [508.0, 511.50]},
            index=daily_index,
        )

        download.side_effect = [
            pd.concat(
                {"AAPL": intraday_aapl, "MSFT": intraday_msft},
                axis=1,
            ),
            pd.concat(
                {"AAPL": daily_aapl, "MSFT": daily_msft},
                axis=1,
            ),
        ]

        result = YahooFinanceProvider().get_latest_quotes(
            {"AAPL": "USD", "MSFT": "USD"}
        )

        self.assertEqual(download.call_count, 2)
        self.assertEqual(set(result), {"AAPL", "MSFT"})

        aapl = result["AAPL"]
        self.assertIsInstance(aapl, MarketQuote)
        self.assertEqual(aapl.price, Decimal("200.25"))
        self.assertEqual(aapl.open, Decimal("199.0"))
        self.assertEqual(aapl.high, Decimal("202.0"))
        self.assertEqual(aapl.low, Decimal("197.0"))
        self.assertEqual(aapl.previous_close, Decimal("198.5"))
        self.assertEqual(aapl.currency, "USD")
        self.assertEqual(
            aapl.quote_time,
            datetime(2026, 10, 26, 14, 36, tzinfo=timezone.utc),
        )

        self.assertIsInstance(result["MSFT"], MarketQuote)
        self.assertEqual(result["MSFT"].price, Decimal("511.5"))

        self.assertEqual(download.call_args_list[0].kwargs["interval"], "1m")
        self.assertEqual(download.call_args_list[0].kwargs["period"], "1d")
        self.assertEqual(download.call_args_list[1].kwargs["interval"], "1d")
        self.assertEqual(download.call_args_list[1].kwargs["period"], "5d")

    @patch("market_data.providers.yfinance_provider.yf.download")
    def test_missing_ticker_does_not_fail_other_ticker(self, download):
        intraday_index = pd.DatetimeIndex(
            ["2026-10-26 10:36:00"],
            tz="America/New_York",
        )
        daily_index = pd.to_datetime(["2026-10-23", "2026-10-26"])

        intraday = pd.concat({
            "AAPL": pd.DataFrame(
                {"Close": [200.25]}, index=intraday_index
            )
        }, axis=1)
        daily = pd.concat({
            "AAPL": pd.DataFrame(
                {"Open": [195.0, 199.0], "High": [198.0, 202.0],
                 "Low": [194.0, 197.0], "Close": [198.5, 200.25]},
                index=daily_index,
            )
        }, axis=1)
        download.side_effect = [intraday, daily]

        result = YahooFinanceProvider().get_latest_quotes(
            {"AAPL": "USD", "MISSING": "USD"}
        )

        self.assertIsInstance(result["AAPL"], MarketQuote)
        self.assertIsInstance(result["MISSING"], MarketDataError)
        self.assertEqual(download.call_count, 2)

    @patch("market_data.providers.yfinance_provider.yf.download")
    def test_rejects_daily_candle_from_different_date(self, download):
        intraday = pd.concat({
            "AAPL": pd.DataFrame(
                {"Close": [200.25]},
                index=pd.DatetimeIndex(
                    ["2026-10-26 10:36:00"],
                    tz="America/New_York",
                ),
            )
        }, axis=1)
        daily = pd.concat({
            "AAPL": pd.DataFrame(
                {"Open": [195.0], "High": [198.0],
                 "Low": [194.0], "Close": [198.5]},
                index=pd.to_datetime(["2026-10-23"]),
            )
        }, axis=1)
        download.side_effect = [intraday, daily]

        result = YahooFinanceProvider().get_latest_quotes(
            {"AAPL": "USD"}
        )

        self.assertIsInstance(result["AAPL"], MarketDataError)
        self.assertIn("Today's daily candle", str(result["AAPL"]))


if __name__ == "__main__":
    unittest.main()
