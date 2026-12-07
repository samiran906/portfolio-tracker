import unittest
from datetime import date
from decimal import Decimal

from dashboard_metrics import (
    ACCOUNT_DAILY_FLOWS_SQL,
    INVESTED_CAPITAL_SQL,
    PORTFOLIO_EXTERNAL_FLOWS_SQL,
    PREVIOUS_MARKET_DATE_SQL,
    build_dashboard_overview,
)


class DashboardMetricsTests(unittest.TestCase):

    def test_overview_calculations_and_account_daily_change(self):
        current_date = date(2026, 12, 5)
        previous_date = date(2026, 12, 4)

        calls = []

        def fetch_one(sql, params=None):
            calls.append((sql, params))

            if "WITH market_dates AS" in sql:
                return {"previous_valuation_date": previous_date}

            if "get_total_portfolio_valuation_as_of_date" in sql:
                return {"total_value": Decimal("900")}

            if "AS invested_capital" in sql:
                return {"invested_capital": Decimal("700")}

            if "AS net_external_flows" in sql:
                return {"net_external_flows": Decimal("100")}

            if "AS retirement_balance" in sql:
                return {
                    "retirement_balance": (
                        Decimal("200")
                        if params[0] == current_date
                        else Decimal("150")
                    )
                }

            if "a.name = 'Kotak Bank'" in sql:
                return {"bank_value": Decimal("20")}

            if "AS bank_value" in sql:
                return {"bank_value": Decimal("50")}

            if "LOWER(name) = 'debt'" in sql:
                return {"id": 2}

            if "get_classification_valuation_as_of_date" in sql:
                return {"current_value": Decimal("25")}

            if "get_account_valuation_as_of_date" in sql:
                return {"total_value": Decimal("400")}

            if "AS net_flows" in sql:
                return {"net_flows": Decimal("100")}

            raise AssertionError(f"Unexpected SQL in test: {sql}")

        portfolio = {
            "valuation_date": current_date,
            "total_portfolio_value": Decimal("1000"),
            "portfolio_xirr_percent": None,
        }

        accounts = [
            {
                "account_id": 1,
                "account_role": "PORTFOLIO",
                "total_account_value": Decimal("600"),
            }
        ]

        overview = build_dashboard_overview(
            fetch_one,
            portfolio,
            accounts,
        )

        previous_date_params = next(
            params for sql, params in calls
            if "WITH market_dates AS" in sql
        )
        self.assertEqual(
            previous_date_params,
            (current_date, current_date),
        )

        invested_capital_params = next(
            params for sql, params in calls
            if "AS invested_capital" in sql
        )
        self.assertEqual(
            invested_capital_params,
            (current_date, current_date),
        )

        portfolio_flow_params = next(
            params for sql, params in calls
            if "AS net_external_flows" in sql
        )
        self.assertEqual(
            portfolio_flow_params,
            (previous_date, current_date, previous_date, current_date),
        )

        account_flow_params = next(
            params for sql, params in calls
            if "AS net_flows" in sql
        )
        self.assertEqual(
            account_flow_params,
            (
                1,
                previous_date,
                current_date,
                1,
                previous_date,
                current_date,
                1,
                1,
                1,
                1,
                previous_date,
                current_date,
            ),
        )

        self.assertEqual(overview["invested_capital"], Decimal("700"))
        self.assertEqual(overview["portfolio_return"], Decimal("300"))
        self.assertEqual(overview["retirement_balance"], Decimal("200"))
        # Emergency Fund uses Kotak only (20) plus debt investments (25).
        self.assertEqual(overview["emergency_fund"], Decimal("45"))
        # Total bank balance continues to include Kotak and SBI (50).
        self.assertEqual(overview["bank_balance"], Decimal("50"))
        self.assertEqual(overview["net_worth"], Decimal("1200"))
        self.assertEqual(overview["liquid_balance"], Decimal("1000"))

        # Portfolio daily movement: 1000 - 900 - 100 external flow.
        self.assertEqual(overview["portfolio_daily_change"], Decimal("0"))

        # Retirement snapshot increased by 50.
        self.assertEqual(overview["retirement_daily_change"], Decimal("50"))
        self.assertEqual(overview["daily_change"], Decimal("50"))

        # Account daily movement also excludes its 100 external flow.
        self.assertEqual(accounts[0]["previous_account_value"], Decimal("400"))
        self.assertEqual(accounts[0]["daily_change"], Decimal("100"))



    def test_direct_bank_trades_are_external_flows_without_wallet_trade_double_counting(self):
        for sql in (
            INVESTED_CAPITAL_SQL,
            PORTFOLIO_EXTERNAL_FLOWS_SQL,
            ACCOUNT_DAILY_FLOWS_SQL,
        ):
            self.assertIn("a.funding_model = 'DIRECT_BANK'", sql)
            self.assertIn("st.transaction_type = 'BUY'", sql)
            self.assertIn("st.transaction_type = 'SELL'", sql)
            self.assertIn(
                "COALESCE(a.funding_model, 'NOT_APPLICABLE') <> 'DIRECT_BANK'",
                sql,
            )

    def test_previous_market_date_handles_weekends_and_market_days(self):
        self.assertIn("WHEN lm.price_date < %s", PREVIOUS_MARKET_DATE_SQL)
        self.assertIn("ELSE pm.price_date", PREVIOUS_MARKET_DATE_SQL)

    def test_invested_capital_is_limited_to_valuation_date(self):
        self.assertIn(
            "AND act.transaction_date <= %s",
            INVESTED_CAPITAL_SQL,
        )

if __name__ == "__main__":
    unittest.main()
