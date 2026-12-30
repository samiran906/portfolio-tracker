"""Tests for asynchronous dashboard quote-refresh endpoints."""

import tempfile
import unittest
from unittest.mock import MagicMock

from flask import Flask

from market_data.flask_routes import create_market_data_blueprint
from market_data.quote_refresh_state import QuoteRefreshState


class QuoteRefreshRouteTests(unittest.TestCase):

    def setUp(self):
        self.temp_dir = tempfile.TemporaryDirectory()
        self.state = QuoteRefreshState(state_dir=self.temp_dir.name)
        self.connection_factory = MagicMock()
        self.service = MagicMock()
        self.launcher = MagicMock(return_value=12345)

        app = Flask(__name__)
        app.register_blueprint(
            create_market_data_blueprint(
                self.connection_factory,
                self.service,
                quote_refresh_state=self.state,
                worker_launcher=self.launcher,
            )
        )
        app.testing = True
        self.client = app.test_client()

    def tearDown(self):
        self.temp_dir.cleanup()

    def test_refresh_returns_202_and_job_id(self):
        response = self.client.post("/api/market-data/quotes/refresh")

        self.assertEqual(response.status_code, 202)
        self.assertEqual(response.json["status"], "queued")
        self.assertTrue(response.json["job_id"])

        self.launcher.assert_called_once_with(response.json["job_id"])
        # The route must not overwrite a worker's status after launch.
        job = self.state.get_job(response.json["job_id"])
        self.assertEqual(job["status"], "queued")

        # The HTTP request must not access PostgreSQL or provider services.
        self.connection_factory.assert_not_called()
        self.service.refresh_quote_result.assert_not_called()

    def test_second_request_reuses_active_job(self):
        first = self.client.post("/api/market-data/quotes/refresh")
        second = self.client.post("/api/market-data/quotes/refresh")

        self.assertEqual(first.status_code, 202)
        self.assertEqual(second.status_code, 202)
        self.assertEqual(second.json["job_id"], first.json["job_id"])
        self.assertEqual(second.json["status"], "queued")
        self.launcher.assert_called_once()

    def test_status_endpoint_returns_job(self):
        response = self.client.post("/api/market-data/quotes/refresh")
        job_id = response.json["job_id"]

        self.state.update_job(
            job_id,
            "completed",
            result={"attempted": 3, "records_written": 2},
        )

        status = self.client.get(
            f"/api/market-data/quotes/refresh/{job_id}"
        )

        self.assertEqual(status.status_code, 200)
        self.assertEqual(status.json["status"], "completed")
        self.assertEqual(status.json["result"]["attempted"], 3)

    def test_unknown_job_returns_404(self):
        response = self.client.get(
            "/api/market-data/quotes/refresh/unknown-job"
        )

        self.assertEqual(response.status_code, 404)
        self.assertEqual(response.json["status"], "not_found")

    def test_worker_launch_failure_marks_job_failed(self):
        self.launcher.side_effect = OSError("simulated spawn failure")

        response = self.client.post("/api/market-data/quotes/refresh")

        self.assertEqual(response.status_code, 500)
        self.assertEqual(response.json["status"], "failed")

        job = self.state.get_job(response.json["job_id"])
        self.assertEqual(job["status"], "failed")
        self.assertIn("simulated spawn failure", job["error"])


if __name__ == "__main__":
    unittest.main()
