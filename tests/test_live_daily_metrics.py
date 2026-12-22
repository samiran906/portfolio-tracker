import unittest
from datetime import date
from decimal import Decimal

from live_daily_metrics import build_live_daily_metrics


PREVIOUS_DATE = date(2026, 12, 21)
CURRENT_DATE = date(2026, 12, 22)


class FakeFetchAll:
    def __init__(self, no_previous_date=False):
        self.no_previous_date = no_previous_date

    def __call__(self, sql, params=()):
        if "WITH market_dates AS" in sql:
            return [{
                "previous_valuation_date": (
                    None if self.no_previous_date else PREVIOUS_DATE
                )
            }]

        if "FROM account_wallet_cash_history" in sql:
            return [{"previous_valuation_date": None}]

        if "get_total_portfolio_valuation_as_of_date" in sql:
            return [{"total_value": Decimal("1000")}]

        if "net_external_flows" in sql:
            return [{"net_external_flows": Decimal("100")}]

        if "FROM (VALUES" in sql:
            return [{"total_value": Decimal("600")}]

        if "get_account_valuation_as_of_date" in sql:
            return [{"total_value": Decimal("500")}]

        if "AS net_flows" in sql:
            return [{"net_flows": Decimal("50")}]

        raise AssertionError(
            "Unexpected SQL in test: " + sql[:160]
        )


class LiveDailyMetricsTests(unittest.TestCase):

    def setUp(self):
        self.accounts = [{
            "account_id": 10,
            "account_role": "PORTFOLIO",
            "cash_balance": Decimal("600"),
            "currency": "INR",
            "base_currency": "INR",
            "funding_model": "CASH_FUNDED",
        }]

    def test_portfolio_and_account_daily_changes_adjust_external_flows(self):
        result = build_live_daily_metrics(
            fetch_all=FakeFetchAll(),
            valuation_date=CURRENT_DATE,
            portfolio_value_inr=Decimal("1200"),
            accounts=self.accounts,
            securities=[],
            retirement_accounts=[],
            portfolio_complete=True,
        )

        # Portfolio: 1200 current - 1000 previous - 100 external flows.
        self.assertEqual(
            result["portfolio_daily_change"],
            Decimal("100"),
        )
        self.assertEqual(
            result["portfolio_daily_change_percent"],
            Decimal("10"),
        )

        # Account: 600 current - 500 previous - 50 net flows.
        account_metrics = result["account_daily_metrics"][10]
        self.assertEqual(
            account_metrics["daily_change"],
            Decimal("50"),
        )
        self.assertEqual(
            account_metrics["daily_change_percent"],
            Decimal("10"),
        )

    def test_no_previous_date_returns_unavailable_metrics(self):
        result = build_live_daily_metrics(
            fetch_all=FakeFetchAll(no_previous_date=True),
            valuation_date=CURRENT_DATE,
            portfolio_value_inr=Decimal("1200"),
            accounts=self.accounts,
            securities=[],
            retirement_accounts=[],
            portfolio_complete=True,
        )

        self.assertIsNone(result["previous_valuation_date"])
        self.assertIsNone(result["portfolio_daily_change"])
        self.assertIsNone(result["portfolio_daily_change_percent"])
        self.assertEqual(result["account_daily_metrics"], {})

    def test_account_daily_change_skipped_when_security_value_is_missing(self):
        securities = [{
            "account_id": 10,
            "native_value": None,
            "price_currency": "INR",
        }]

        result = build_live_daily_metrics(
            fetch_all=FakeFetchAll(),
            valuation_date=CURRENT_DATE,
            portfolio_value_inr=Decimal("1200"),
            accounts=self.accounts,
            securities=securities,
            retirement_accounts=[],
            portfolio_complete=True,
        )

        self.assertNotIn(10, result["account_daily_metrics"])


if __name__ == "__main__":
    unittest.main()
