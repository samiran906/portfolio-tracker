"""Offline tests for account-aware market-data provider selection."""

import unittest
from datetime import date, datetime, timezone
from decimal import Decimal
from unittest.mock import MagicMock

from market_data.errors import MarketDataError
from market_data.models import MarketQuote, PriceBar
from market_data.service import MarketDataService


class MarketDataServiceTests(unittest.TestCase):
    def setUp(self):
        self.storage = MagicMock()
        self.yahoo = MagicMock()
        self.mfapi = MagicMock()
        self.nse = MagicMock()

        self.service = MarketDataService(
            storage=self.storage,
            yahoo_provider=self.yahoo,
            mfapi_provider=self.mfapi,
            nse_provider=self.nse,
        )

    def zerodha_security(self, **overrides):
        security = {
            "security_id": 1,
            "account_name": "Zerodha",
            "instrument_type": "STOCK",
            "symbol": "RELIANCE.NS",
            "broker_symbol": "RELIANCE",
            "currency": "INR",
        }
        security.update(overrides)
        return security

    def indmoney_security(self, **overrides):
        security = {
            "security_id": 2,
            "account_name": "INDmoney",
            "instrument_type": "STOCK",
            "symbol": "AAPL",
            "broker_symbol": "AAPL",
            "currency": "USD",
        }
        security.update(overrides)
        return security

    def paytm_security(self, **overrides):
        security = {
            "security_id": 3,
            "account_name": "Paytm Money",
            "instrument_type": "MUTUAL_FUND",
            "symbol": "123456",
            "broker_symbol": None,
            "currency": "INR",
        }
        security.update(overrides)
        return security

    def sample_bar(self, currency="INR"):
        return PriceBar(
            date(2026, 10, 27),
            Decimal("100"),
            currency,
        )

    def sample_quote(self, currency="INR"):
        return MarketQuote(
            price=Decimal("100"),
            quote_time=datetime(2026, 10, 27, tzinfo=timezone.utc),
            currency=currency,
        )

    # ---------------------------------------------------------
    # Zerodha: NSE primary provider
    # ---------------------------------------------------------

    def test_zerodha_history_uses_nse_first(self):
        security = self.zerodha_security()
        self.nse.get_history.return_value = [self.sample_bar()]
        self.storage.save_history.return_value = 1

        result = self.service.refresh_history_result(
            security, date(2026, 10, 1), date(2026, 10, 27)
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.provider, "NSE")
        self.assertEqual(result.records_written, 1)

        self.nse.get_history.assert_called_once_with(
            "RELIANCE",
            date(2026, 10, 1),
            date(2026, 10, 27),
            currency="INR",
            series="EQ",
        )
        self.yahoo.get_history.assert_not_called()
        self.mfapi.get_history.assert_not_called()

    def test_zerodha_sgb_history_uses_gb_series(self):
        security = self.zerodha_security(
            symbol="SGBFEB32IV",
            broker_symbol="SGBFEB32IV",
        )
        self.nse.get_history.return_value = [self.sample_bar()]

        result = self.service.refresh_history_result(
            security, date(2026, 10, 1)
        )

        self.assertEqual(result.provider, "NSE")
        self.nse.get_history.assert_called_once_with(
            "SGBFEB32IV",
            date(2026, 10, 1),
            None,
            currency="INR",
            series="GB",
        )
        self.yahoo.get_history.assert_not_called()

    def test_zerodha_history_falls_back_to_yahoo_when_nse_returns_no_data(self):
        security = self.zerodha_security()
        self.nse.get_history.return_value = []
        self.yahoo.get_history.return_value = [self.sample_bar()]
        self.storage.save_history.return_value = 1

        result = self.service.refresh_history_result(
            security, date(2026, 10, 1)
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.provider, "Yahoo Finance")
        self.assertIn("no historical data", result.fallback_reason)

        self.yahoo.get_history.assert_called_once_with(
            "RELIANCE.NS",
            date(2026, 10, 1),
            None,
            currency="INR",
        )

    def test_zerodha_history_falls_back_to_yahoo_when_nse_fails(self):
        security = self.zerodha_security()
        self.nse.get_history.side_effect = MarketDataError("NSE offline")
        self.yahoo.get_history.return_value = [self.sample_bar()]
        self.storage.save_history.return_value = 1

        result = self.service.refresh_history_result(
            security, date(2026, 10, 1)
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.provider, "Yahoo Finance")
        self.assertIn("NSE offline", result.fallback_reason)

    def test_zerodha_history_uses_security_symbol_for_yahoo_fallback(self):
        security = self.zerodha_security(
            symbol="RELIANCE.NS",
            broker_symbol="RELIANCE",
        )
        self.nse.get_history.return_value = []
        self.yahoo.get_history.return_value = [self.sample_bar()]

        self.service.refresh_history_result(security, date(2026, 10, 1))

        args = self.yahoo.get_history.call_args
        self.assertEqual(args.args[0], "RELIANCE.NS")

    def test_zerodha_history_adds_ns_for_unsuffixed_symbol(self):
        security = self.zerodha_security(
            symbol="ITC",
            broker_symbol="ITC",
        )
        self.nse.get_history.side_effect = MarketDataError("NSE offline")
        self.yahoo.get_history.return_value = [self.sample_bar()]

        self.service.refresh_history_result(security, date(2026, 10, 1))

        self.assertEqual(
            self.yahoo.get_history.call_args.args[0],
            "ITC.NS",
        )

    def test_zerodha_history_reports_failure_when_both_providers_fail(self):
        security = self.zerodha_security()
        self.nse.get_history.side_effect = MarketDataError("NSE offline")
        self.yahoo.get_history.side_effect = MarketDataError("Yahoo offline")

        result = self.service.refresh_history_result(
            security, date(2026, 10, 1)
        )

        self.assertEqual(result.status, "failed")
        self.assertIn("NSE offline", result.error)
        self.assertIn("Yahoo Finance fallback failed", result.error)
        self.assertIn("Yahoo offline", result.error)
        self.storage.save_history.assert_not_called()

    def test_zerodha_quote_uses_nse_first(self):
        security = self.zerodha_security()
        quote = self.sample_quote()
        self.nse.get_latest_quote.return_value = quote

        result = self.service.refresh_quote_result(security)

        self.assertEqual(result.status, "success")
        self.assertEqual(result.provider, "NSE")
        self.storage.save_quote.assert_called_once_with(1, quote, "NSE")
        self.yahoo.get_latest_quote.assert_not_called()

    def test_zerodha_quote_falls_back_to_yahoo_when_nse_fails(self):
        security = self.zerodha_security()
        quote = self.sample_quote()

        self.nse.get_latest_quote.side_effect = MarketDataError("NSE offline")
        self.yahoo.get_latest_quote.return_value = quote

        result = self.service.refresh_quote_result(security)

        self.assertEqual(result.status, "success")
        self.assertEqual(result.provider, "Yahoo Finance")
        self.assertIn("NSE offline", result.fallback_reason)
        self.storage.save_quote.assert_called_once_with(1, quote, "Yahoo Finance")

    def test_zerodha_sgb_quote_does_not_fall_back_to_yahoo(self):
        security = self.zerodha_security(
            symbol="SGBFEB32IV",
            broker_symbol="SGBFEB32IV",
        )
        self.nse.get_latest_quote.side_effect = MarketDataError("NSE offline")

        result = self.service.refresh_quote_result(security)

        self.assertEqual(result.status, "failed")
        self.assertIn("SGB SGBFEB32IV", result.error)
        self.assertIn("fallback is not supported", result.error)
        self.yahoo.get_latest_quote.assert_not_called()
        self.storage.save_quote.assert_not_called()

    def test_zerodha_quote_adds_ns_for_unsuffixed_symbol(self):
        security = self.zerodha_security(
            symbol="ITC",
            broker_symbol="ITC",
        )
        self.nse.get_latest_quote.side_effect = MarketDataError("NSE offline")
        self.yahoo.get_latest_quote.return_value = self.sample_quote()

        self.service.refresh_quote_result(security)

        self.assertEqual(
            self.yahoo.get_latest_quote.call_args.args[0],
            "ITC.NS",
        )

    def test_zerodha_quote_failure_preserves_existing_quote(self):
        security = self.zerodha_security()
        self.nse.get_latest_quote.side_effect = MarketDataError("NSE offline")
        self.yahoo.get_latest_quote.side_effect = MarketDataError("Yahoo offline")

        result = self.service.refresh_quote_result(security)

        self.assertEqual(result.status, "failed")
        self.storage.save_quote.assert_not_called()

    # ---------------------------------------------------------
    # INDmoney: Yahoo Finance only
    # ---------------------------------------------------------

    def test_indmoney_history_uses_yahoo_only(self):
        security = self.indmoney_security()
        self.yahoo.get_history.return_value = [self.sample_bar("USD")]
        self.storage.save_history.return_value = 1

        result = self.service.refresh_history_result(
            security, date(2026, 10, 1)
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.provider, "Yahoo Finance")

        self.yahoo.get_history.assert_called_once_with(
            "AAPL",
            date(2026, 10, 1),
            None,
            currency="USD",
        )
        self.nse.get_history.assert_not_called()
        self.mfapi.get_history.assert_not_called()

    def test_indmoney_uses_broker_symbol_before_security_symbol(self):
        security = self.indmoney_security(
            symbol="APPLE",
            broker_symbol="AAPL",
        )
        self.yahoo.get_history.return_value = []

        self.service.refresh_history_result(security, date(2026, 10, 1))

        self.assertEqual(
            self.yahoo.get_history.call_args.args[0],
            "AAPL",
        )

    def test_indmoney_quote_uses_yahoo_only(self):
        security = self.indmoney_security()
        quote = self.sample_quote("USD")
        self.yahoo.get_latest_quote.return_value = quote

        result = self.service.refresh_quote_result(security)

        self.assertEqual(result.status, "success")
        self.assertEqual(result.provider, "Yahoo Finance")
        self.storage.save_quote.assert_called_once_with(2, quote, "Yahoo Finance")
        self.nse.get_latest_quote.assert_not_called()

    # ---------------------------------------------------------
    # Paytm Money: MFapi only
    # ---------------------------------------------------------

    def test_paytm_mutual_fund_history_uses_mfapi(self):
        security = self.paytm_security()
        self.mfapi.get_history.return_value = [self.sample_bar()]
        self.storage.save_history.return_value = 1

        result = self.service.refresh_history_result(
            security, date(2026, 10, 1)
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.provider, "MFapi")
        self.mfapi.get_history.assert_called_once_with(
            "123456", date(2026, 10, 1), None
        )
        self.yahoo.get_history.assert_not_called()
        self.nse.get_history.assert_not_called()

    def test_paytm_mutual_fund_quote_uses_nav_date(self):
        security = self.paytm_security()
        nav = PriceBar(
            date(2026, 10, 27),
            Decimal("25.75"),
            "INR",
        )
        self.mfapi.get_latest_nav.return_value = nav

        result = self.service.refresh_quote_result(security)

        self.assertEqual(result.status, "success")
        self.assertEqual(result.provider, "MFapi")
        self.mfapi.get_latest_nav.assert_called_once_with("123456")

        saved_quote = self.storage.save_quote.call_args.args[1]
        self.assertEqual(self.storage.save_quote.call_args.args[2], "MFapi")
        self.assertEqual(saved_quote.price, Decimal("25.75"))
        self.assertEqual(saved_quote.quote_time.date(), date(2026, 10, 27))

    # ---------------------------------------------------------
    # Validation
    # ---------------------------------------------------------

    def test_zerodha_rejects_mutual_fund(self):
        security = self.zerodha_security(instrument_type="MUTUAL_FUND")

        with self.assertRaises(ValueError):
            self.service.refresh_history(security, date(2026, 1, 1))

    def test_indmoney_rejects_mutual_fund(self):
        security = self.indmoney_security(instrument_type="MUTUAL_FUND")

        with self.assertRaises(ValueError):
            self.service.refresh_history(security, date(2026, 1, 1))

    def test_paytm_money_rejects_stock(self):
        security = self.paytm_security(instrument_type="STOCK")

        with self.assertRaises(ValueError):
            self.service.refresh_history(security, date(2026, 1, 1))

    def test_unsupported_account_is_rejected(self):
        security = self.zerodha_security(account_name="Kotak Bank")

        with self.assertRaises(ValueError):
            self.service.refresh_history(security, date(2026, 1, 1))

    def test_missing_account_name_is_rejected(self):
        security = self.zerodha_security(account_name=None)

        with self.assertRaises(ValueError):
            self.service.refresh_history(security, date(2026, 1, 1))

    def test_invalid_mutual_fund_scheme_code_is_rejected(self):
        security = self.paytm_security(symbol="NOT_A_CODE")

        with self.assertRaises(ValueError):
            self.service.refresh_history(security, date(2026, 1, 1))

    def test_missing_currency_is_rejected(self):
        security = self.zerodha_security(currency=None)

        with self.assertRaises(ValueError):
            self.service.refresh_history(security, date(2026, 1, 1))

    def test_missing_zerodha_nse_symbol_is_rejected(self):
        security = self.zerodha_security(
            symbol=None,
            broker_symbol=None,
        )

        with self.assertRaises(ValueError):
            self.service.refresh_history(security, date(2026, 1, 1))


class StructuredRefreshResultTests(unittest.TestCase):
    def setUp(self):
        self.storage = MagicMock()
        self.yahoo = MagicMock()
        self.mfapi = MagicMock()
        self.nse = MagicMock()

        self.service = MarketDataService(
            storage=self.storage,
            yahoo_provider=self.yahoo,
            mfapi_provider=self.mfapi,
            nse_provider=self.nse,
        )

        self.security = {
            "security_id": 20,
            "account_name": "INDmoney",
            "instrument_type": "STOCK",
            "symbol": "AAPL",
            "broker_symbol": "AAPL",
            "currency": "USD",
        }

    def test_history_success_reports_records_written_and_provider(self):
        self.yahoo.get_history.return_value = [
            PriceBar(date(2026, 10, 27), Decimal("200"), "USD")
        ]
        self.storage.save_history.return_value = 1

        result = self.service.refresh_history_result(
            self.security, date(2026, 10, 1), date(2026, 10, 27)
        )

        self.assertEqual(result.status, "success")
        self.assertEqual(result.records_written, 1)
        self.assertEqual(result.provider, "Yahoo Finance")
        self.assertTrue(result.succeeded)
        self.assertIsNone(result.error)

    def test_empty_history_reports_no_data(self):
        self.yahoo.get_history.return_value = []

        result = self.service.refresh_history_result(
            self.security, date(2026, 10, 1)
        )

        self.assertEqual(result.status, "no_data")
        self.assertEqual(result.records_written, 0)
        self.assertEqual(result.provider, "Yahoo Finance")
        self.assertFalse(result.succeeded)

    def test_history_provider_failure_reports_failed(self):
        self.yahoo.get_history.side_effect = MarketDataError("offline")

        result = self.service.refresh_history_result(
            self.security, date(2026, 10, 1)
        )

        self.assertEqual(result.status, "failed")
        self.assertIn("offline", result.error)
        self.storage.save_history.assert_not_called()

    def test_quote_failure_reports_failed(self):
        self.yahoo.get_latest_quote.side_effect = MarketDataError("offline")

        result = self.service.refresh_quote_result(self.security)

        self.assertEqual(result.status, "failed")
        self.assertIn("offline", result.error)
        self.storage.save_quote.assert_not_called()

    def test_quote_with_older_timestamp_is_reported_as_unchanged(self):
        self.yahoo.get_latest_quote.return_value = MarketQuote(
            price=Decimal("100"),
            quote_time=datetime(2026, 10, 27, tzinfo=timezone.utc),
            currency="USD",
        )
        self.storage.save_quote.return_value = False

        result = self.service.refresh_quote_result(self.security)

        self.assertEqual(result.status, "unchanged")
        self.assertEqual(result.records_written, 0)
        self.assertEqual(result.provider, "Yahoo Finance")
        self.assertFalse(result.succeeded)

    def test_invalid_security_id_is_reported_without_raising(self):
        security = {**self.security, "security_id": "not-an-id"}

        result = self.service.refresh_quote_result(security)

        self.assertEqual(result.status, "failed")
        self.assertEqual(result.security_id, 0)
        self.assertIsNotNone(result.error)
        self.storage.save_quote.assert_not_called()


class YahooBatchServiceTests(unittest.TestCase):
    def setUp(self):
        self.storage = MagicMock()
        self.yahoo = MagicMock()
        self.nse = MagicMock()
        self.service = MarketDataService(
            storage=self.storage,
            yahoo_provider=self.yahoo,
            nse_provider=self.nse,
            mfapi_provider=MagicMock(),
        )

    @staticmethod
    def quote(price, currency):
        return MarketQuote(
            price=Decimal(price),
            quote_time=datetime(2026, 10, 27, tzinfo=timezone.utc),
            currency=currency,
        )

    def test_mixed_batch_uses_one_yahoo_batch_after_nse_attempt(self):
        zerodha = {
            "security_id": 1,
            "account_name": "Zerodha",
            "instrument_type": "STOCK",
            "symbol": "RELIANCE.NS",
            "broker_symbol": "RELIANCE",
            "currency": "INR",
        }
        indmoney = {
            "security_id": 2,
            "account_name": "INDmoney",
            "instrument_type": "STOCK",
            "symbol": "AAPL",
            "broker_symbol": "AAPL",
            "currency": "USD",
        }

        nse_quote = self.quote("1400", "INR")
        yahoo_quotes = {
            "RELIANCE.NS": self.quote("1410", "INR"),
            "AAPL": self.quote("250", "USD"),
        }
        self.nse.get_latest_quote.return_value = nse_quote
        self.nse.get_latest_quote.side_effect = MarketDataError(
            "NSE temporarily unavailable"
        )
        self.yahoo.get_latest_quotes.return_value = yahoo_quotes
        self.storage.save_quote.return_value = True

        results = self.service.refresh_quote_batch_results(
            [zerodha, indmoney]
        )

        self.assertEqual(len(results), 2)
        self.assertTrue(all(r.status == "success" for r in results))
        self.yahoo.get_latest_quotes.assert_called_once_with({
            "RELIANCE.NS": "INR",
            "AAPL": "USD",
        })
        self.yahoo.get_latest_quote.assert_not_called()
        self.assertEqual(self.storage.save_quote.call_count, 2)
        self.assertEqual(results[0].provider, "Yahoo Finance")
        self.assertIn(
            "NSE temporarily unavailable",
            results[0].fallback_reason,
        )
        self.assertEqual(results[1].provider, "Yahoo Finance")

    def test_sgb_nse_failure_never_enters_yahoo_batch(self):
        sgb = {
            "security_id": 10,
            "account_name": "Zerodha",
            "instrument_type": "STOCK",
            "symbol": "SGBFEB32IV",
            "broker_symbol": "SGBFEB32IV",
            "currency": "INR",
        }
        self.nse.get_latest_quote.side_effect = MarketDataError(
            "NSE unavailable"
        )

        results = self.service.refresh_quote_batch_results([sgb])

        self.assertEqual(results[0].status, "failed")
        self.assertIn("fallback is not supported", results[0].error)
        self.yahoo.get_latest_quotes.assert_not_called()
        self.storage.save_quote.assert_not_called()

    def test_one_failed_yahoo_ticker_does_not_fail_another(self):
        first = {
            "security_id": 21,
            "account_name": "INDmoney",
            "instrument_type": "STOCK",
            "symbol": "AAPL",
            "broker_symbol": "AAPL",
            "currency": "USD",
        }
        second = {
            "security_id": 22,
            "account_name": "INDmoney",
            "instrument_type": "STOCK",
            "symbol": "MSFT",
            "broker_symbol": "MSFT",
            "currency": "USD",
        }
        good_quote = self.quote("500", "USD")
        self.yahoo.get_latest_quotes.return_value = {
            "AAPL": good_quote,
            "MSFT": MarketDataError("Ticker unavailable"),
        }
        self.storage.save_quote.return_value = True

        results = self.service.refresh_quote_batch_results(
            [first, second]
        )

        self.assertEqual(results[0].status, "success")
        self.assertEqual(results[1].status, "failed")
        self.assertIn("Ticker unavailable", results[1].error)
        self.storage.save_quote.assert_called_once_with(
            21, good_quote, "Yahoo Finance"
        )



if __name__ == "__main__":
    unittest.main()