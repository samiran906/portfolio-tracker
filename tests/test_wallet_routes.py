import unittest
from decimal import Decimal
from unittest.mock import Mock, patch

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


class WalletRouteTests(unittest.TestCase):

    def setUp(self):
        self.app = app_module.create_app()
        self.app.testing = True
        self.client = self.app.test_client()

    @patch("app._fetch_all")
    def test_get_wallet_cash_returns_native_currency(self, fetch_all):
        fetch_all.return_value = [
            {
                "account_id": 1,
                "account_name": "Zerodha",
                "cash_balance": Decimal("1000.00"),
                "currency": "INR",
                "updated_at": None,
            },
            {
                "account_id": 2,
                "account_name": "INDmoney",
                "cash_balance": Decimal("100.00"),
                "currency": "USD",
                "updated_at": None,
            },
        ]

        response = self.client.get("/api/manage/wallet-cash")

        self.assertEqual(response.status_code, 200)
        self.assertEqual(
            [item["currency"] for item in response.json["items"]],
            ["INR", "USD"],
        )

        sql = fetch_all.call_args.args[0]
        self.assertIn("w.currency", sql)
        self.assertNotIn("a.base_currency AS currency", sql)

    @patch("app.connect")
    @patch("app._database_url", return_value="test-database")
    def test_put_wallet_cash_uses_correct_currency(
        self, database_url, connect
    ):
        for account_id, expected_currency in (
            (1, "INR"),
            (2, "USD"),
        ):
            with self.subTest(account_id=account_id):
                expected_row = {
                    "account_id": account_id,
                    "account_name": (
                        "Zerodha" if account_id == 1 else "INDmoney"
                    ),
                    "cash_balance": Decimal("123.45"),
                    "currency": expected_currency,
                    "updated_at": None,
                }

                connection = FakeConnection(expected_row)
                connect.return_value = connection

                response = self.client.put(
                    f"/api/manage/wallet-cash/{account_id}",
                    json={"cash_balance": "123.45"},
                )

                self.assertEqual(response.status_code, 200)
                self.assertEqual(
                    response.json["item"]["currency"],
                    expected_currency,
                )

                cursor = connection.fake_cursor
                self.assertEqual(
                    cursor.params,
                    (Decimal("123.45"), expected_currency, account_id),
                )
                self.assertIn(
                    "currency = EXCLUDED.currency",
                    cursor.sql,
                )
                self.assertIn("w.currency", cursor.sql)
                self.assertIn(
                    "INSERT INTO account_wallet_cash_history",
                    cursor.sql,
                )
                self.assertIn(
                    "ON CONFLICT (account_id, balance_date) DO UPDATE",
                    cursor.sql,
                )
                self.assertIn(
                    "AT TIME ZONE 'Asia/Kolkata'",
                    cursor.sql,
                )

    @patch("app.connect")
    def test_put_rejects_unsupported_account(self, connect):
        response = self.client.put(
            "/api/manage/wallet-cash/3",
            json={"cash_balance": "100"},
        )

        self.assertEqual(response.status_code, 400)
        connect.assert_not_called()

    @patch("app.connect")
    def test_put_rejects_negative_balance(self, connect):
        response = self.client.put(
            "/api/manage/wallet-cash/1",
            json={"cash_balance": "-10"},
        )

        self.assertEqual(response.status_code, 400)
        connect.assert_not_called()

    @patch("app.connect")
    def test_put_rejects_more_than_two_decimal_places(self, connect):
        response = self.client.put(
            "/api/manage/wallet-cash/2",
            json={"cash_balance": "10.123"},
        )

        self.assertEqual(response.status_code, 400)
        connect.assert_not_called()


if __name__ == "__main__":
    unittest.main()
