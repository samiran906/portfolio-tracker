"""Unit tests for current portfolio valuation helpers."""

import unittest
from datetime import date, datetime, timedelta, timezone
from decimal import Decimal

from current_valuation import (
    build_current_valuation,
    _build_fx_lookup,
    _convert_to_inr,
    _freshness,
    _select_bank_snapshot,
    _select_security_price,
)


class FreshnessTests(unittest.TestCase):

    def setUp(self):
        self.today = date(2026, 12, 8)

    def test_observation_on_valuation_date_is_fresh(self):
        self.assertEqual(
            _freshness(self.today, self.today),
            "FRESH",
        )

    def test_observation_exactly_three_calendar_days_old_is_fresh(self):
        self.assertEqual(
            _freshness(date(2026, 12, 5), self.today),
            "FRESH",
        )

    def test_observation_older_than_three_calendar_days_is_stale(self):
        self.assertEqual(
            _freshness(date(2026, 12, 4), self.today),
            "STALE",
        )

    def test_missing_observation_is_missing(self):
        self.assertEqual(
            _freshness(None, self.today),
            "MISSING",
        )

    def test_future_observation_is_missing(self):
        self.assertEqual(
            _freshness(date(2026, 12, 9), self.today),
            "MISSING",
        )


class CurrencyConversionTests(unittest.TestCase):

    def setUp(self):
        self.today = date(2026, 12, 8)

    def test_inr_conversion_uses_identity_rate(self):
        amount, info = _convert_to_inr(
            Decimal("1250.50"),
            "INR",
            self.today,
            {},
        )

        self.assertEqual(amount, Decimal("1250.50"))
        self.assertEqual(info["rate"], Decimal("1"))
        self.assertEqual(info["status"], "FRESH")
        self.assertEqual(info["provider"], "IDENTITY")

    def test_direct_usd_inr_conversion(self):
        rows = [{
            "base_currency": "USD",
            "quote_currency": "INR",
            "rate_date": date(2026, 12, 7),
            "close_rate": Decimal("92.70"),
            "provider": "YAHOO",
        }]
        lookup = _build_fx_lookup(rows)

        amount, info = _convert_to_inr(
            Decimal("100"),
            "USD",
            self.today,
            lookup,
        )

        self.assertEqual(amount, Decimal("9270.00"))
        self.assertEqual(info["rate"], Decimal("92.70"))
        self.assertEqual(info["status"], "FRESH")
        self.assertEqual(info["provider"], "YAHOO")

    def test_inverse_rate_is_supported(self):
        rows = [{
            "base_currency": "INR",
            "quote_currency": "USD",
            "rate_date": date(2026, 12, 7),
            "close_rate": Decimal("0.01078"),
            "provider": "TEST",
        }]
        lookup = _build_fx_lookup(rows)

        amount, info = _convert_to_inr(
            Decimal("100"),
            "USD",
            self.today,
            lookup,
        )

        self.assertAlmostEqual(
            float(amount),
            100 / 0.01078,
            places=6,
        )
        self.assertEqual(info["status"], "FRESH")

    def test_stale_fx_rate_is_reported_as_stale(self):
        rows = [{
            "base_currency": "USD",
            "quote_currency": "INR",
            "rate_date": date(2026, 12, 4),
            "close_rate": Decimal("92.70"),
            "provider": "YAHOO",
        }]
        lookup = _build_fx_lookup(rows)

        amount, info = _convert_to_inr(
            Decimal("100"),
            "USD",
            self.today,
            lookup,
        )

        self.assertEqual(amount, Decimal("9270.00"))
        self.assertEqual(info["status"], "STALE")

    def test_missing_fx_rate_does_not_assume_zero_or_one(self):
        amount, info = _convert_to_inr(
            Decimal("100"),
            "USD",
            self.today,
            {},
        )

        self.assertIsNone(amount)
        self.assertEqual(info["status"], "MISSING")
        self.assertIsNone(info["rate"])

    def test_missing_amount_does_not_produce_conversion(self):
        amount, info = _convert_to_inr(
            None,
            "USD",
            self.today,
            {},
        )

        self.assertIsNone(amount)
        self.assertEqual(info["status"], "MISSING")


class FxLookupTests(unittest.TestCase):

    def test_latest_rate_is_selected_for_each_currency_pair(self):
        rows = [
            {
                "base_currency": "USD",
                "quote_currency": "INR",
                "rate_date": date(2026, 12, 5),
                "close_rate": Decimal("92.00"),
                "provider": "OLD",
            },
            {
                "base_currency": "USD",
                "quote_currency": "INR",
                "rate_date": date(2026, 12, 7),
                "close_rate": Decimal("92.70"),
                "provider": "NEW",
            },
        ]

        lookup = _build_fx_lookup(rows)

        self.assertEqual(
            lookup[("USD", "INR")]["close_rate"],
            Decimal("92.70"),
        )
        self.assertEqual(
            lookup[("USD", "INR")]["provider"],
            "NEW",
        )


class IntradayFxTests(unittest.TestCase):

    def setUp(self):
        self.today = date(2026, 12, 30)
        self.now = datetime(2026, 12, 30, 10, 0, tzinfo=timezone.utc)

        self.daily = [{
            "base_currency": "USD",
            "quote_currency": "INR",
            "rate_date": date(2026, 12, 29),
            "close_rate": Decimal("90.00"),
            "provider": "YAHOO_DAILY",
        }]

    def intraday(self, quote_time, rate="92.50"):
        return [{
            "base_currency": "USD",
            "quote_currency": "INR",
            "quote_time": quote_time,
            "close_rate": Decimal(rate),
            "provider": "YAHOO_1M",
        }]

    def convert(self, lookup):
        return _convert_to_inr(
            Decimal("100"),
            "USD",
            self.today,
            lookup,
        )

    def test_fresh_intraday_overrides_daily_rate(self):
        quote_time = self.now - timedelta(minutes=5)
        lookup = _build_fx_lookup(
            self.daily,
            self.intraday(quote_time),
            self.now,
        )

        amount, info = self.convert(lookup)

        self.assertEqual(amount, Decimal("9250.00"))
        self.assertEqual(info["source"], "INTRADAY")
        self.assertEqual(info["provider"], "YAHOO_1M")
        self.assertEqual(info["status"], "FRESH")
        self.assertEqual(info["quote_time"], quote_time)

    def test_intraday_exactly_ten_minutes_old_is_fresh(self):
        quote_time = self.now - timedelta(minutes=10)
        lookup = _build_fx_lookup(
            self.daily,
            self.intraday(quote_time),
            self.now,
        )

        amount, info = self.convert(lookup)

        self.assertEqual(amount, Decimal("9250.00"))
        self.assertEqual(info["source"], "INTRADAY")
        self.assertEqual(info["status"], "FRESH")

    def test_stale_intraday_falls_back_to_daily(self):
        quote_time = self.now - timedelta(minutes=11)
        lookup = _build_fx_lookup(
            self.daily,
            self.intraday(quote_time),
            self.now,
        )

        amount, info = self.convert(lookup)

        self.assertEqual(amount, Decimal("9000.00"))
        self.assertEqual(info["source"], "DAILY")
        self.assertEqual(info["provider"], "YAHOO_DAILY")

    def test_future_intraday_is_ignored(self):
        quote_time = self.now + timedelta(minutes=1)
        lookup = _build_fx_lookup(
            self.daily,
            self.intraday(quote_time),
            self.now,
        )

        amount, info = self.convert(lookup)

        self.assertEqual(amount, Decimal("9000.00"))
        self.assertEqual(info["source"], "DAILY")

    def test_daily_only_lookup_remains_supported(self):
        lookup = _build_fx_lookup(self.daily)

        amount, info = self.convert(lookup)

        self.assertEqual(amount, Decimal("9000.00"))
        self.assertEqual(info["source"], "DAILY")

    def test_intraday_inverse_conversion(self):
        quote_time = self.now - timedelta(minutes=2)
        inverse = [{
            "base_currency": "INR",
            "quote_currency": "USD",
            "quote_time": quote_time,
            "close_rate": Decimal("0.01"),
            "provider": "YAHOO_1M",
        }]

        lookup = _build_fx_lookup([], inverse, self.now)

        amount, info = self.convert(lookup)

        self.assertEqual(amount, Decimal("10000"))
        self.assertEqual(info["source"], "INTRADAY")
        self.assertEqual(info["status"], "FRESH")

    def test_intraday_without_daily_rate_is_supported(self):
        quote_time = self.now - timedelta(minutes=2)
        lookup = _build_fx_lookup(
            [],
            self.intraday(quote_time),
            self.now,
        )

        amount, info = self.convert(lookup)

        self.assertEqual(amount, Decimal("9250.00"))
        self.assertEqual(info["source"], "INTRADAY")

    def test_naive_now_is_rejected(self):
        with self.assertRaises(ValueError):
            _build_fx_lookup(
                self.daily,
                [],
                datetime(2026, 12, 30, 10, 0),
            )

    def test_naive_intraday_timestamp_is_rejected(self):
        with self.assertRaises(ValueError):
            _build_fx_lookup(
                self.daily,
                self.intraday(datetime(2026, 12, 30, 9, 58)),
                self.now,
            )


class BankSnapshotSelectionTests(unittest.TestCase):

    def snapshot(
        self,
        balance_date,
        balance=None,
        global_market_balance=None,
        indian_market_balance=None,
    ):
        return {
            "balance_date": balance_date,
            "recorded_at": None,
            "balance": balance,
            "global_market_balance": global_market_balance,
            "indian_market_balance": indian_market_balance,
        }

    def test_newer_incomplete_snapshot_does_not_replace_valid_balance(self):
        valid = self.snapshot(
            date(2026, 12, 5),
            balance=Decimal("150000"),
        )
        incomplete = self.snapshot(
            date(2026, 12, 7),
            global_market_balance=Decimal("100000"),
        )

        selected, warning_date = _select_bank_snapshot(
            [incomplete, valid]
        )

        self.assertIs(selected, valid)
        self.assertEqual(warning_date, date(2026, 12, 7))

    def test_latest_valid_single_balance_is_selected(self):
        older = self.snapshot(
            date(2026, 12, 5),
            balance=Decimal("140000"),
        )
        newer = self.snapshot(
            date(2026, 12, 7),
            balance=Decimal("150000"),
        )

        selected, warning_date = _select_bank_snapshot(
            [newer, older]
        )

        self.assertIs(selected, newer)
        self.assertIsNone(warning_date)

    def test_split_balance_requires_both_components(self):
        valid = self.snapshot(
            date(2026, 12, 5),
            global_market_balance=Decimal("10000"),
            indian_market_balance=Decimal("90000"),
        )
        incomplete = self.snapshot(
            date(2026, 12, 7),
            global_market_balance=Decimal("12000"),
        )

        selected, warning_date = _select_bank_snapshot(
            [incomplete, valid]
        )

        self.assertIs(selected, valid)
        self.assertEqual(warning_date, date(2026, 12, 7))

    def test_no_valid_snapshot_returns_missing_selection(self):
        rows = [
            self.snapshot(
                date(2026, 12, 7),
                global_market_balance=Decimal("10000"),
            ),
            self.snapshot(
                date(2026, 12, 5),
                balance=None,
            ),
        ]

        selected, warning_date = _select_bank_snapshot(rows)

        self.assertIsNone(selected)
        self.assertEqual(warning_date, date(2026, 12, 7))

    def test_older_incomplete_snapshot_does_not_warn(self):
        valid = self.snapshot(
            date(2026, 12, 7),
            balance=Decimal("150000"),
        )
        incomplete = self.snapshot(
            date(2026, 12, 5),
            global_market_balance=Decimal("100000"),
        )

        selected, warning_date = _select_bank_snapshot(
            [valid, incomplete]
        )

        self.assertIs(selected, valid)
        self.assertIsNone(warning_date)


class SecurityPriceSelectionTests(unittest.TestCase):

    def setUp(self):
        self.holding = {
            "security_currency": "INR",
            "daily_close": Decimal("100"),
            "daily_price_date": date(2026, 12, 11),
            "daily_currency": "INR",
            "quote_price": None,
            "quote_date": None,
            "quote_currency": None,
            "quote_provider": None,
            "quote_time": None,
        }

    def test_newer_valid_quote_is_selected(self):
        self.holding.update({
            "quote_price": Decimal("110"),
            "quote_date": date(2026, 12, 12),
            "quote_currency": "INR",
            "quote_provider": "NSE",
        })

        result = _select_security_price(self.holding)

        self.assertEqual(result["price"], Decimal("110"))
        self.assertEqual(result["price_source"], "LIVE_QUOTE")
        self.assertEqual(result["provider"], "NSE")

    def test_newer_daily_price_wins_over_older_quote(self):
        self.holding.update({
            "daily_price_date": date(2026, 12, 12),
            "quote_price": Decimal("110"),
            "quote_date": date(2026, 12, 11),
            "quote_currency": "INR",
            "quote_provider": "NSE",
        })

        result = _select_security_price(self.holding)

        self.assertEqual(result["price"], Decimal("100"))
        self.assertEqual(result["price_source"], "DAILY_CLOSE")

    def test_mismatched_daily_currency_is_rejected(self):
        self.holding["daily_currency"] = "USD"

        result = _select_security_price(self.holding)

        self.assertIsNone(result["price"])
        self.assertIsNone(result["price_source"])
        self.assertTrue(result["daily_currency_mismatch"])

    def test_valid_quote_is_used_when_daily_currency_mismatches(self):
        self.holding.update({
            "daily_currency": "USD",
            "quote_price": Decimal("110"),
            "quote_date": date(2026, 12, 10),
            "quote_currency": "INR",
            "quote_provider": "NSE",
        })

        result = _select_security_price(self.holding)

        self.assertEqual(result["price"], Decimal("110"))
        self.assertEqual(result["price_source"], "LIVE_QUOTE")
        self.assertTrue(result["daily_currency_mismatch"])

    def test_valid_daily_price_is_used_when_quote_is_missing(self):
        result = _select_security_price(self.holding)

        self.assertEqual(result["price"], Decimal("100"))
        self.assertEqual(result["price_source"], "DAILY_CLOSE")

    def test_mismatched_quote_is_rejected_and_daily_price_used(self):
        self.holding.update({
            "quote_price": Decimal("110"),
            "quote_date": date(2026, 12, 12),
            "quote_currency": "USD",
            "quote_provider": "NSE",
        })

        result = _select_security_price(self.holding)

        self.assertEqual(result["price"], Decimal("100"))
        self.assertEqual(result["price_source"], "DAILY_CLOSE")
        self.assertTrue(result["quote_currency_mismatch"])

    def test_both_mismatched_currencies_produce_no_price(self):
        self.holding.update({
            "daily_currency": "USD",
            "quote_price": Decimal("110"),
            "quote_date": date(2026, 12, 12),
            "quote_currency": "EUR",
            "quote_provider": "NSE",
        })

        result = _select_security_price(self.holding)

        self.assertIsNone(result["price"])
        self.assertIsNone(result["price_source"])
        self.assertTrue(result["daily_currency_mismatch"])
        self.assertTrue(result["quote_currency_mismatch"])

    def test_currency_comparison_is_case_and_whitespace_insensitive(self):
        self.holding.update({
            "security_currency": " inr ",
            "daily_currency": "INR ",
        })

        result = _select_security_price(self.holding)

        self.assertEqual(result["price"], Decimal("100"))
        self.assertEqual(result["price_source"], "DAILY_CLOSE")
        self.assertFalse(result["daily_currency_mismatch"])


    def test_zero_daily_price_is_rejected(self):
        self.holding["daily_close"] = Decimal("0")

        result = _select_security_price(self.holding)

        self.assertIsNone(result["price"])
        self.assertTrue(result["daily_price_invalid"])

    def test_negative_daily_price_is_rejected(self):
        self.holding["daily_close"] = Decimal("-10")

        result = _select_security_price(self.holding)

        self.assertIsNone(result["price"])
        self.assertTrue(result["daily_price_invalid"])

    def test_invalid_quote_falls_back_to_valid_daily_price(self):
        self.holding.update({
            "quote_price": Decimal("0"),
            "quote_date": date(2026, 12, 12),
            "quote_currency": "INR",
            "quote_provider": "NSE",
        })

        result = _select_security_price(self.holding)

        self.assertEqual(result["price"], Decimal("100"))
        self.assertEqual(result["price_source"], "DAILY_CLOSE")
        self.assertTrue(result["quote_price_invalid"])


class CurrentValuationQuoteQueryTests(unittest.TestCase):

    def test_quote_query_accepts_yahoo_for_stocks_and_etfs(self):
        captured_queries = []

        def fake_fetch_all(sql, params=None):
            captured_queries.append(sql)

            if "AS valuation_date" in sql:
                return [{
                    "valuation_date": date(2026, 12, 22),
                    "generated_at": datetime(
                        2026, 12, 22, tzinfo=timezone.utc
                    ),
                }]

            return []

        build_current_valuation(fake_fetch_all)

        quote_query = next(
            sql for sql in captured_queries
            if "FROM security_quotes" in sql
        )

        self.assertIn(
            "s.instrument_type IN ('STOCK', 'ETF')",
            quote_query,
        )
        self.assertIn(
            "provider = 'Yahoo Finance'",
            quote_query,
        )
        self.assertIn(
            "provider = 'NSE' AND s.exchange = 'NSE'",
            quote_query,
        )


if __name__ == "__main__":
    unittest.main()
