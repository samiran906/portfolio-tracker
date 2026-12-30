import unittest
from datetime import date
from unittest.mock import MagicMock, patch
from urllib.error import URLError

from market_data.errors import MarketDataError
from market_data.providers.amfi_provider import (
    AMFIProvider,
    LATEST_URL,
    MAX_HISTORY_DAYS,
)


def amfi_row(code, nav, nav_date, name="Test Fund"):
    # Eight-column AMFI-style row; NAV is column 7 (index 6).
    return f"{code};{name};;;;;{nav};{nav_date}"


class AMFIProviderTests(unittest.TestCase):
    def setUp(self):
        self.provider = AMFIProvider()

    def test_latest_navs_matches_scheme_code_and_uses_latest_date(self):
        report = "\n".join([
            "Scheme Code;ISIN Div Payout/ ISIN Growth;ISIN Div Reinvestment;""Scheme Name;Plan;Option;Net Asset Value;Date"
            "Repurchase Price;Sale Price;Date",
            amfi_row("123456", "100.25", "28-Dec-2026"),
            amfi_row("123456", "101.50", "29-Dec-2026"),
            amfi_row("654321", "999.00", "29-Dec-2026"),
            amfi_row("123456", "invalid", "30-Dec-2026"),
            "This is a section heading",
        ])

        with patch.object(
            self.provider, "_download", return_value=report
        ) as download:
            result = self.provider.get_latest_navs(["123456"])

        download.assert_called_once_with(LATEST_URL)
        self.assertEqual(set(result), {"123456"})
        self.assertEqual(result["123456"].price_date, date(2026, 12, 29))
        self.assertEqual(str(result["123456"].close), "101.50")
        self.assertEqual(result["123456"].currency, "INR")

    def test_parser_handles_blank_plan_and_option_columns(self):
        report = "127042;Test Fund;;;;;120.8920;29-Dec-2026"

        parsed = self.provider._parse_rows(
            report,
            {"127042"},
            nav_index=6,
            date_index=7,
        )

        self.assertEqual(len(parsed["127042"]), 1)
        self.assertEqual(
            str(parsed["127042"][0].close),
            "120.8920",
        )

    def test_parser_ignores_malformed_and_unrequested_rows(self):
        report = "\n".join([
            amfi_row("123456", "10.50", "29-Dec-2026"),
            amfi_row("999999", "20.50", "29-Dec-2026"),
            amfi_row("123456", "not-a-nav", "29-Dec-2026"),
            amfi_row("123456", "11.50", "invalid-date"),
        ])

        parsed = self.provider._parse_rows(
            report,
            {"123456"},
            nav_index=6,
            date_index=7,
        )

        self.assertEqual(len(parsed["123456"]), 1)
        self.assertEqual(str(parsed["123456"][0].close), "10.50")

    def test_history_splits_requests_into_maximum_90_day_windows(self):
        start = date(2026, 1, 1)
        end = date(2026, 4, 1)

        with patch.object(
            self.provider, "_download", return_value=""
        ) as download:
            result = self.provider.get_history(
                ["123456"], start, end
            )

        self.assertEqual(download.call_count, 2)
        urls = [call.args[0] for call in download.call_args_list]

        self.assertIn("frmdt=01-Jan-2026", urls[0])
        self.assertIn("todt=31-Mar-2026", urls[0])
        self.assertIn("frmdt=01-Apr-2026", urls[1])
        self.assertIn("todt=01-Apr-2026", urls[1])
        self.assertEqual(result, {"123456": []})

    def test_history_filters_rows_to_requested_date_range(self):
        report = "\n".join([
            amfi_row("123456", "10.00", "31-Dec-2025"),
            amfi_row("123456", "10.50", "01-Jan-2026"),
            amfi_row("123456", "11.00", "02-Jan-2026"),
            amfi_row("123456", "11.50", "03-Jan-2026"),
        ])

        with patch.object(
            self.provider, "_download", return_value=report
        ):
            result = self.provider.get_history(
                ["123456"],
                date(2026, 1, 1),
                date(2026, 1, 2),
            )

        bars = result["123456"]
        self.assertEqual(
            [bar.price_date for bar in bars],
            [date(2026, 1, 1), date(2026, 1, 2)],
        )
        self.assertEqual(
            [str(bar.close) for bar in bars],
            ["10.50", "11.00"],
        )

    def test_history_rejects_end_date_before_start_date(self):
        with self.assertRaises(ValueError):
            self.provider.get_history(
                ["123456"],
                date(2026, 1, 2),
                date(2026, 1, 1),
            )

    def test_scheme_codes_must_be_numeric(self):
        with self.assertRaises(ValueError):
            self.provider.get_latest_navs(["ABC123"])

    def test_empty_scheme_codes_are_rejected(self):
        with self.assertRaises(ValueError):
            self.provider.get_latest_navs([])

    def test_download_retries_transient_network_error(self):
        response = MagicMock()
        response.__enter__.return_value = response
        response.read.return_value = b"AMFI response"

        with patch(
            "market_data.providers.amfi_provider.urlopen",
            side_effect=[URLError("temporary failure"), response],
        ) as urlopen, patch(
            "market_data.providers.amfi_provider.time.sleep"
        ) as sleep:
            result = self.provider._download(LATEST_URL)

        self.assertEqual(result, "AMFI response")
        self.assertEqual(urlopen.call_count, 2)
        sleep.assert_called_once_with(1.0)

    def test_download_fails_after_retry_limit(self):
        with patch(
            "market_data.providers.amfi_provider.urlopen",
            side_effect=URLError("network unavailable"),
        ) as urlopen, patch(
            "market_data.providers.amfi_provider.time.sleep"
        ):
            with self.assertRaises(MarketDataError):
                self.provider._download(LATEST_URL)

        self.assertEqual(urlopen.call_count, 3)


if __name__ == "__main__":
    unittest.main()
