"""Tests for current XIRR calculations."""

import unittest
from datetime import date
from decimal import Decimal

from live_performance import calculate_live_xirr


class LiveXirrTests(unittest.TestCase):

    def test_portfolio_account_and_security_xirr_use_current_terminal_values(self):
        valuation_date = date(2026, 12, 22)
        calls = []

        def fake_fetch_all(sql, params=None):
            calls.append((sql, params))

            if "get_total_portfolio_xirr_cash_flows_as_of_date" in sql:
                return [
                    {
                        "entry_date": date(2024, 1, 1),
                        "amount": Decimal("-1000"),
                        "entry_type": "DEPOSIT",
                    },
                    {
                        "entry_date": date(2026, 12, 21),
                        "amount": Decimal("1200"),
                        "entry_type": "VALUATION",
                    },
                ]

            if "get_account_xirr_cash_flows_as_of_date" in sql:
                return [
                    {
                        "entry_date": date(2024, 1, 1),
                        "amount": Decimal("-500"),
                        "entry_type": "DEPOSIT",
                    },
                    {
                        "entry_date": date(2026, 12, 21),
                        "amount": Decimal("600"),
                        "entry_type": "VALUATION",
                    },
                ]

            if "get_all_security_xirr_cash_flows_as_of_date" in sql:
                return [
                    {
                        "account_security_id": 17,
                        "entry_date": date(2024, 1, 1),
                        "amount": Decimal("-10"),
                        "entry_type": "BUY",
                    },
                    {
                        "account_security_id": 17,
                        "entry_date": date(2026, 12, 21),
                        "amount": Decimal("12"),
                        "entry_type": "VALUATION",
                    },
                ]

            if "calculate_xirr_from_cash_flows" in sql:
                return [{"xirr": Decimal("0.125")}]

            raise AssertionError(f"Unexpected SQL: {sql}")

        result = calculate_live_xirr(
            fake_fetch_all,
            valuation_date,
            Decimal("1500"),
            [{
                "account_id": 7,
                "cash_value_inr": Decimal("300"),
            }],
            [{
                "account_id": 7,
                "account_security_id": 17,
                "native_value": Decimal("120"),
                "inr_value": Decimal("1200"),
            }],
        )

        self.assertEqual(
            result["portfolio_xirr_percent"],
            Decimal("12.500"),
        )
        self.assertEqual(
            result["account_xirr_percent"][7],
            Decimal("12.500"),
        )
        self.assertEqual(
            result["security_xirr_percent"][17],
            Decimal("12.500"),
        )

        solver_calls = [
            params for sql, params in calls
            if "calculate_xirr_from_cash_flows" in sql
        ]
        self.assertEqual(len(solver_calls), 3)

        batch_calls = [
            (sql, params) for sql, params in calls
            if "get_all_security_xirr_cash_flows_as_of_date" in sql
        ]
        self.assertEqual(len(batch_calls), 1)
        self.assertEqual(batch_calls[0][1], (valuation_date,))

        # Current portfolio terminal value is INR.
        self.assertEqual(
            solver_calls[0][1][-1],
            Decimal("1500"),
        )

        # Current security terminal value remains in native currency.
        self.assertEqual(
            solver_calls[1][1][-1],
            Decimal("120"),
        )

        # Current account terminal value is cash plus securities in INR.
        self.assertEqual(
            solver_calls[2][1][-1],
            Decimal("1500"),
        )

        # Historical terminal rows must not be included in solver inputs.
        for params in solver_calls:
            self.assertEqual(
                params[0],
                [
                    date(2024, 1, 1),
                    valuation_date,
                ],
            )

    def test_account_xirr_is_skipped_when_cash_is_missing(self):
        calls = []

        def fake_fetch_all(sql, params=None):
            calls.append(sql)
            raise AssertionError("No SQL should be needed")

        result = calculate_live_xirr(
            fake_fetch_all,
            date(2026, 12, 22),
            None,
            [{
                "account_id": 7,
                "cash_value_inr": None,
            }],
            [],
        )

        self.assertIsNone(result["portfolio_xirr_percent"])
        self.assertIsNone(result["account_xirr_percent"][7])
        self.assertEqual(calls, [])

    def test_account_xirr_is_skipped_when_security_inr_value_is_missing(self):
        calls = []

        def fake_fetch_all(sql, params=None):
            calls.append(sql)

            if "get_all_security_xirr_cash_flows_as_of_date" in sql:
                return []

            raise AssertionError(
                "Account XIRR and solver should not be called"
            )

        result = calculate_live_xirr(
            fake_fetch_all,
            date(2026, 12, 22),
            None,
            [{
                "account_id": 7,
                "cash_value_inr": Decimal("100"),
            }],
            [{
                "account_id": 7,
                "account_security_id": 17,
                "native_value": Decimal("10"),
                "inr_value": None,
            }],
        )

        self.assertIsNone(result["account_xirr_percent"][7])
        self.assertIsNone(result["security_xirr_percent"][17])
        self.assertEqual(len(calls), 1)
        self.assertIn(
            "get_all_security_xirr_cash_flows_as_of_date",
            calls[0],
        )

    def test_no_positive_or_negative_cash_flows_returns_none(self):
        calls = []

        def fake_fetch_all(sql, params=None):
            calls.append(sql)
            if "get_total_portfolio_xirr_cash_flows_as_of_date" in sql:
                return []
            raise AssertionError("Solver should not be called")

        result = calculate_live_xirr(
            fake_fetch_all,
            date(2026, 12, 22),
            Decimal("100"),
            [],
            [],
        )

        self.assertIsNone(result["portfolio_xirr_percent"])
        self.assertEqual(len(calls), 1)


if __name__ == "__main__":
    unittest.main()
