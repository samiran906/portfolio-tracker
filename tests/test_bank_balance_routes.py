import unittest
from decimal import Decimal
from unittest.mock import patch

import app as app_module


class FakeCursor:
    def __init__(self, row=None):
        self.row = row
        self.sql = None
        self.params = None

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def execute(self, sql, params=None):
        self.sql = sql
        self.params = params

    def fetchone(self):
        return self.row


class FakeConnection:
    def __init__(self, row=None):
        self.fake_cursor = FakeCursor(row)

    def __enter__(self):
        return self

    def __exit__(self, exc_type, exc_value, traceback):
        return False

    def cursor(self):
        return self.fake_cursor


class BankBalanceRouteTests(unittest.TestCase):

    def setUp(self):
        self.app = app_module.create_app()
        self.app.testing = True
        self.client = self.app.test_client()

    @patch("app._fetch_all")
    def test_get_bank_balances_returns_latest_snapshots(self, fetch_all):
        fetch_all.return_value = [
            {
                "account_id": 8,
                "account_name": "Kotak Bank",
                "balance": Decimal("150000.00"),
                "global_market_balance": None,
                "indian_market_balance": None,
                "total_balance": Decimal("150000.00"),
                "currency": "INR",
                "balance_date": None,
                "recorded_at": None,
            },
            {
                "account_id": 9,
                "account_name": "SBI Bank",
                "balance": None,
                "global_market_balance": Decimal("100000.00"),
                "indian_market_balance": Decimal("50000.00"),
                "total_balance": Decimal("150000.00"),
                "currency": "INR",
                "balance_date": None,
                "recorded_at": None,
            },
        ]

        response = self.client.get("/api/manage/bank-balances")

        self.assertEqual(response.status_code, 200)
        items = response.json["items"]
        self.assertEqual(len(items), 2)
        self.assertEqual(
            [item["account_id"] for item in items],
            [8, 9],
        )

        sql = fetch_all.call_args.args[0]
        self.assertIn("account_bank_balance_history", sql)
        self.assertIn("DISTINCT ON (h.account_id)", sql)
        self.assertIn("a.id IN (8, 9)", sql)

    @patch("app.connect")
    @patch("app._database_url", return_value="test-database")
    def test_put_kotak_saves_single_balance(
        self, database_url, connect
    ):
        expected_row = {
            "account_id": 8,
            "account_name": "Kotak Bank",
            "balance": Decimal("123456.78"),
            "global_market_balance": None,
            "indian_market_balance": None,
            "total_balance": Decimal("123456.78"),
            "currency": "INR",
            "balance_date": None,
            "recorded_at": None,
        }

        connection = FakeConnection(expected_row)
        connect.return_value = connection

        response = self.client.put(
            "/api/manage/bank-balances/8",
            json={"balance": "123456.78"},
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json["item"]["account_name"],
            "Kotak Bank",
        )

        cursor = connection.fake_cursor
        self.assertEqual(
            cursor.params,
            (Decimal("123456.78"), None, None, 8),
        )
        self.assertIn(
            "INSERT INTO public.account_bank_balance_history",
            cursor.sql,
        )
        self.assertIn(
            "ON CONFLICT (account_id, balance_date)",
            cursor.sql,
        )
        self.assertIn(
            "AT TIME ZONE 'Asia/Kolkata'",
            cursor.sql,
        )

    @patch("app.connect")
    @patch("app._database_url", return_value="test-database")
    def test_put_sbi_saves_both_allocations(
        self, database_url, connect
    ):
        expected_row = {
            "account_id": 9,
            "account_name": "SBI Bank",
            "balance": None,
            "global_market_balance": Decimal("80000.00"),
            "indian_market_balance": Decimal("45000.00"),
            "total_balance": Decimal("125000.00"),
            "currency": "INR",
            "balance_date": None,
            "recorded_at": None,
        }

        connection = FakeConnection(expected_row)
        connect.return_value = connection

        response = self.client.put(
            "/api/manage/bank-balances/9",
            json={
                "global_market_balance": "80000.00",
                "indian_market_balance": "45000.00",
            },
        )

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            response.json["item"]["account_name"],
            "SBI Bank",
        )

        self.assertEqual(
            connection.fake_cursor.params,
            (
                None,
                Decimal("80000.00"),
                Decimal("45000.00"),
                9,
            ),
        )

    @patch("app.connect")
    def test_put_rejects_unsupported_account(self, connect):
        response = self.client.put(
            "/api/manage/bank-balances/7",
            json={"balance": "100"},
        )

        self.assertEqual(response.status_code, 400)
        connect.assert_not_called()

    @patch("app.connect")
    def test_put_rejects_wrong_kotak_payload(self, connect):
        response = self.client.put(
            "/api/manage/bank-balances/8",
            json={"global_market_balance": "100"},
        )

        self.assertEqual(response.status_code, 400)
        connect.assert_not_called()

    @patch("app.connect")
    def test_put_rejects_missing_sbi_allocation(self, connect):
        response = self.client.put(
            "/api/manage/bank-balances/9",
            json={"global_market_balance": "100"},
        )

        self.assertEqual(response.status_code, 400)
        connect.assert_not_called()

    @patch("app.connect")
    def test_put_rejects_negative_balance(self, connect):
        response = self.client.put(
            "/api/manage/bank-balances/8",
            json={"balance": "-10"},
        )

        self.assertEqual(response.status_code, 400)
        connect.assert_not_called()

    @patch("app.connect")
    def test_put_rejects_more_than_two_decimal_places(self, connect):
        response = self.client.put(
            "/api/manage/bank-balances/9",
            json={
                "global_market_balance": "100.123",
                "indian_market_balance": "200.00",
            },
        )

        self.assertEqual(response.status_code, 400)
        connect.assert_not_called()

    @patch("app.connect")
    @patch("app._database_url", return_value="test-database")
    def test_put_returns_not_found_for_missing_bank(
        self, database_url, connect
    ):
        connection = FakeConnection(row=None)
        connect.return_value = connection

        response = self.client.put(
            "/api/manage/bank-balances/8",
            json={"balance": "1000"},
        )

        self.assertEqual(response.status_code, 404)


if __name__ == "__main__":
    unittest.main()
