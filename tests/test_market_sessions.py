"""Tests for NSE and US-equity market session awareness."""

import unittest
from datetime import datetime
from zoneinfo import ZoneInfo

from market_data.market_sessions import MarketSessionCalendar


class MarketSessionCalendarTests(unittest.TestCase):

    def setUp(self):
        self.calendar = MarketSessionCalendar()

    @staticmethod
    def security(currency):
        return {"currency": currency}

    def test_nse_open_during_regular_session(self):
        now = datetime(
            2026, 12, 14, 10, 0,
            tzinfo=ZoneInfo("Asia/Kolkata"),
        )

        opened, reason = self.calendar.check(
            self.security("INR"), now
        )

        self.assertTrue(opened)
        self.assertIsNone(reason)

    def test_nse_closed_before_open(self):
        now = datetime(
            2026, 12, 14, 9, 0,
            tzinfo=ZoneInfo("Asia/Kolkata"),
        )

        opened, reason = self.calendar.check(
            self.security("INR"), now
        )

        self.assertFalse(opened)
        self.assertIn("before", reason)

    def test_nse_closed_after_close(self):
        now = datetime(
            2026, 12, 14, 15, 31,
            tzinfo=ZoneInfo("Asia/Kolkata"),
        )

        opened, reason = self.calendar.check(
            self.security("INR"), now
        )

        self.assertFalse(opened)
        self.assertIn("closing", reason)

    def test_nse_holiday_is_closed(self):
        now = datetime(
            2026, 1, 26, 10, 0,
            tzinfo=ZoneInfo("Asia/Kolkata"),
        )

        opened, reason = self.calendar.check(
            self.security("INR"), now
        )

        self.assertFalse(opened)
        self.assertIn("holiday", reason)

    def test_weekend_is_closed(self):
        now = datetime(
            2026, 12, 13, 10, 0,
            tzinfo=ZoneInfo("Asia/Kolkata"),
        )

        opened, reason = self.calendar.check(
            self.security("INR"), now
        )

        self.assertFalse(opened)
        self.assertEqual(reason, "weekend")

    def test_us_market_open_during_regular_session(self):
        now = datetime(
            2026, 12, 14, 15, 0,
            tzinfo=ZoneInfo("America/New_York"),
        )

        opened, reason = self.calendar.check(
            self.security("USD"), now
        )

        self.assertTrue(opened)
        self.assertIsNone(reason)

    def test_us_market_holiday_is_closed(self):
        now = datetime(
            2026, 12, 25, 11, 0,
            tzinfo=ZoneInfo("America/New_York"),
        )

        opened, reason = self.calendar.check(
            self.security("USD"), now
        )

        self.assertFalse(opened)
        self.assertIn("holiday", reason)

    def test_us_half_day_closes_at_1300(self):
        before_close = datetime(
            2026, 11, 27, 12, 30,
            tzinfo=ZoneInfo("America/New_York"),
        )
        after_close = datetime(
            2026, 11, 27, 13, 30,
            tzinfo=ZoneInfo("America/New_York"),
        )

        opened_before, _ = self.calendar.check(
            self.security("USD"), before_close
        )
        opened_after, reason_after = self.calendar.check(
            self.security("USD"), after_close
        )

        self.assertTrue(opened_before)
        self.assertFalse(opened_after)
        self.assertIn("closing", reason_after)

    def test_unsupported_currency_fails_closed(self):
        now = datetime(
            2026, 12, 14, 10, 0,
            tzinfo=ZoneInfo("UTC"),
        )

        opened, reason = self.calendar.check(
            self.security("EUR"), now
        )

        self.assertFalse(opened)
        self.assertIn("Unsupported", reason)

    def test_naive_datetime_is_rejected(self):
        with self.assertRaises(ValueError):
            self.calendar.check(
                self.security("INR"),
                datetime(2026, 12, 14, 10, 0),
            )


if __name__ == "__main__":
    unittest.main()
