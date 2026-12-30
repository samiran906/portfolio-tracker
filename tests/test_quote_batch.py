"""Tests for sequential dashboard quote refresh batches."""

import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, patch

from market_data.quote_batch import QuoteBatchRunner


class QuoteBatchRunnerTests(unittest.TestCase):

    def setUp(self):
        self.service = MagicMock()
        self.market_sessions = MagicMock()
        self.market_sessions.check.return_value = (True, None)
        self.runner = QuoteBatchRunner(
            self.service,
            delay_seconds=0,
            market_sessions=self.market_sessions,
        )

    @staticmethod
    def security(security_id, **overrides):
        row = {
            "security_id": security_id,
            "name": f"Security {security_id}",
            "account_name": "Zerodha",
            "instrument_type": "STOCK",
            "active_association_count": 1,
        }
        row.update(overrides)
        return row

    @staticmethod
    def result(status="success", **overrides):
        values = {
            "status": status,
            "records_written": 1 if status == "success" else 0,
            "provider": "NSE",
            "fallback_reason": None,
            "error": None,
        }
        values.update(overrides)
        return SimpleNamespace(**values)

    def test_invalid_security_ids_do_not_abort_batch(self):
        securities = [
            {"instrument_type": "STOCK"},
            self.security(None),
            self.security(101),
        ]

        report = self.runner.execute(securities)

        self.assertEqual(report["attempted"], 1)
        self.assertEqual(report["skipped_count"], 2)
        self.assertEqual(report["results"][0]["security_id"], 101)
        self.service.refresh_quote_result.assert_called_once_with(
            securities[2]
        )

    def test_numeric_string_security_id_is_accepted(self):
        security = self.security("102")

        report = self.runner.execute([security])

        self.assertEqual(report["attempted"], 1)
        self.assertEqual(report["results"][0]["security_id"], 102)
        self.service.refresh_quote_result.assert_called_once_with(security)

    def test_invalid_association_count_does_not_abort_batch(self):
        invalid = self.security(10, active_association_count="invalid")
        valid = self.security(11)

        report = self.runner.execute([invalid, valid])

        self.assertEqual(report["attempted"], 1)
        self.assertEqual(report["skipped_count"], 1)
        self.assertIn("Invalid active association count", report["skipped"][0]["reason"])
        self.service.refresh_quote_result.assert_called_once_with(valid)

    def test_refreshes_stock_and_etf(self):
        self.service.refresh_quote_result.side_effect = [
            self.result(),
            self.result(provider="Yahoo Finance"),
        ]

        report = self.runner.execute([
            self.security(1, instrument_type="STOCK"),
            self.security(
                2,
                instrument_type="ETF",
                account_name="INDmoney",
            ),
        ])

        self.assertEqual(report["attempted"], 2)
        self.assertEqual(report["succeeded"], 2)
        self.assertEqual(report["records_written"], 2)
        self.assertEqual(
            self.service.refresh_quote_result.call_count, 2
        )

    def test_mutual_funds_are_excluded(self):
        report = self.runner.execute([
            self.security(
                1,
                instrument_type="MUTUAL_FUND",
                account_name="Paytm Money",
            ),
        ])

        self.assertEqual(report["attempted"], 0)
        self.assertEqual(report["skipped_count"], 1)
        self.assertIn(
            "Only STOCK and ETF",
            report["skipped"][0]["reason"],
        )
        self.service.refresh_quote_result.assert_not_called()

    def test_mixed_batch_never_sends_mutual_funds_to_service(self):
        self.service.refresh_quote_result.return_value = self.result()

        report = self.runner.execute([
            self.security(1, instrument_type="STOCK"),
            self.security(
                2,
                instrument_type="MUTUAL_FUND",
                account_name="Paytm Money",
            ),
            self.security(3, instrument_type="ETF"),
        ])

        self.assertEqual(report["attempted"], 2)
        self.assertEqual(report["skipped_count"], 1)
        self.assertEqual(
            self.service.refresh_quote_result.call_count, 2
        )

        called_ids = [
            call.args[0]["security_id"]
            for call in self.service.refresh_quote_result.call_args_list
        ]
        self.assertEqual(called_ids, [1, 3])

    def test_unsupported_instrument_is_skipped(self):
        report = self.runner.execute([
            self.security(1, instrument_type="PRECIOUS_METAL"),
        ])

        self.assertEqual(report["attempted"], 0)
        self.assertEqual(report["skipped_count"], 1)
        self.service.refresh_quote_result.assert_not_called()

    def test_multiple_associations_are_skipped(self):
        report = self.runner.execute([
            self.security(1, active_association_count=2),
            self.security(
                1,
                account_name="INDmoney",
                active_association_count=2,
            ),
        ])

        self.assertEqual(report["attempted"], 0)
        self.assertEqual(report["skipped_count"], 1)
        self.service.refresh_quote_result.assert_not_called()

    def test_provider_failure_does_not_stop_remaining_securities(self):
        self.service.refresh_quote_result.side_effect = [
            self.result(
                status="failed",
                error="Provider unavailable",
            ),
            self.result(),
        ]

        report = self.runner.execute([
            self.security(1),
            self.security(2),
        ])

        self.assertEqual(report["failed"], 1)
        self.assertEqual(report["succeeded"], 1)
        self.assertEqual(report["attempted"], 2)

    def test_no_data_is_counted_separately(self):
        self.service.refresh_quote_result.return_value = (
            self.result(status="no_data")
        )

        report = self.runner.execute([self.security(1)])

        self.assertEqual(report["no_data"], 1)
        self.assertEqual(report["unchanged"], 0)
        self.assertEqual(report["failed"], 0)

    def test_unchanged_quote_is_counted_separately(self):
        self.service.refresh_quote_result.return_value = (
            self.result(status="unchanged")
        )

        report = self.runner.execute([self.security(1)])

        self.assertEqual(report["unchanged"], 1)
        self.assertEqual(report["succeeded"], 0)
        self.assertEqual(report["records_written"], 0)

    def test_closed_market_skips_provider_request(self):
        self.market_sessions.check.return_value = (
            False,
            "weekend",
        )

        report = self.runner.execute([self.security(1)])

        self.assertEqual(report["attempted"], 0)
        self.assertEqual(report["skipped_count"], 1)
        self.assertIn("weekend", report["skipped"][0]["reason"])
        self.service.refresh_quote_result.assert_not_called()

    def test_unexpected_exception_is_captured(self):
        self.service.refresh_quote_result.side_effect = RuntimeError(
            "Unexpected failure"
        )

        report = self.runner.execute([self.security(1)])

        self.assertEqual(report["failed"], 1)
        self.assertEqual(
            report["results"][0]["error"],
            "Unexpected failure",
        )

    def test_negative_delay_is_rejected(self):
        with self.assertRaises(ValueError):
            QuoteBatchRunner(self.service, delay_seconds=-1)


    def test_nse_batch_session_is_entered_and_exited_once(self):
        session = MagicMock()
        self.service.nse.quote_batch_session.return_value = session
        self.service.refresh_quote_result.return_value = self.result()

        report = self.runner.execute([
            self.security(1),
            self.security(2),
        ])

        self.assertEqual(report["attempted"], 2)
        self.service.nse.quote_batch_session.assert_called_once_with()
        session.__enter__.assert_called_once_with()
        session.__exit__.assert_called_once_with(None, None, None)

    @patch("market_data.quote_batch.time.sleep")
    def test_nse_only_batch_does_not_use_extra_sleep(self, sleep):
        runner = QuoteBatchRunner(
            self.service,
            delay_seconds=1,
            market_sessions=self.market_sessions,
        )
        self.service.refresh_quote_result.return_value = self.result()

        report = runner.execute([
            self.security(1),
            self.security(2),
            self.security(3),
        ])

        self.assertEqual(report["attempted"], 3)
        sleep.assert_not_called()

    @patch("market_data.quote_batch.time.sleep")
    def test_yahoo_batch_retains_existing_pacing(self, sleep):
        runner = QuoteBatchRunner(
            self.service,
            delay_seconds=1,
            market_sessions=self.market_sessions,
        )
        self.service.refresh_quote_result.return_value = self.result()

        report = runner.execute([
            self.security(1, account_name="INDmoney"),
            self.security(2, account_name="INDmoney"),
            self.security(3, account_name="INDmoney"),
        ])

        self.assertEqual(report["attempted"], 3)
        self.assertEqual(sleep.call_count, 2)
        sleep.assert_called_with(1)

    @patch("market_data.quote_batch.time.sleep")
    def test_mixed_batch_only_paces_yahoo_after_first_eligible_security(
        self, sleep
    ):
        runner = QuoteBatchRunner(
            self.service,
            delay_seconds=1,
            market_sessions=self.market_sessions,
        )
        self.service.refresh_quote_result.return_value = self.result()

        report = runner.execute([
            self.security(1, account_name="Zerodha"),
            self.security(2, account_name="INDmoney"),
            self.security(3, account_name="Zerodha"),
            self.security(4, account_name="INDmoney"),
        ])

        self.assertEqual(report["attempted"], 4)
        self.assertEqual(sleep.call_count, 2)
        sleep.assert_called_with(1)


if __name__ == "__main__":
    unittest.main()
