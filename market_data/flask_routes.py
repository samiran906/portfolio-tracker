"""Flask endpoints for per-security market-data refreshes."""

from datetime import date
import os
import subprocess
import sys
import uuid

from flask import Blueprint, jsonify, request

from market_data.service import MarketDataService
from market_data.storage import MarketDataStorage
from market_data.quote_refresh_state import QuoteRefreshState


SUPPORTED_INSTRUMENT_TYPES = {"STOCK", "ETF", "MUTUAL_FUND"}
QUOTE_REFRESH_LOCK_NAMESPACE = 20261212
QUOTE_REFRESH_LOCK_ID = 601
QUOTE_REFRESH_COOLDOWN_SECONDS = 60
QUOTE_REFRESH_KEY = "dashboard_quotes"

SECURITY_LOOKUP_SQL = """
    SELECT
        s.id AS security_id,
        s.name,
        s.symbol,
        s.instrument_type,
        s.currency,
        ase.id AS account_security_id,
        ase.broker_symbol,
        a.id AS account_id,
        a.name AS account_name
    FROM securities s
    JOIN account_securities ase
        ON ase.security_id = s.id
       AND ase.is_active = TRUE
    JOIN accounts a
        ON a.id = ase.account_id
       AND a.is_active = TRUE
       AND a.account_role = 'PORTFOLIO'
    WHERE s.id = %s
      AND s.is_active = TRUE
    ORDER BY ase.id
"""


def create_market_data_blueprint(
    connection_factory,
    market_data_service=None,
    quote_refresh_state=None,
    worker_launcher=None,
):
    """Create the market-data Blueprint with injectable dependencies."""

    blueprint = Blueprint(
        "market_data",
        __name__,
        url_prefix="/api/market-data",
    )

    storage = MarketDataStorage(connection_factory)
    if market_data_service is None:
        market_data_service = MarketDataService(storage)

    quote_refresh_state = quote_refresh_state or QuoteRefreshState(
        stale_after_seconds=1800,
    )

    def load_security(security_id):
        """Load one unambiguous active security/account association."""

        with connection_factory() as connection:
            with connection.cursor() as cursor:
                cursor.execute(SECURITY_LOOKUP_SQL, (security_id,))
                rows = cursor.fetchall()

        if not rows:
            return None, (
                jsonify({
                    "error": (
                        "No active security with an active portfolio "
                        "account association was found."
                    )
                }),
                404,
            )

        if len(rows) > 1:
            return None, (
                jsonify({
                    "error": (
                        "This security has multiple active portfolio "
                        "account associations. The security-level refresh "
                        "endpoint cannot determine which broker symbol "
                        "to use."
                    )
                }),
                409,
            )

        return rows[0], None

    def validate_security_instrument(security):
        instrument_type = str(
            security.get("instrument_type") or ""
        ).upper()

        if instrument_type not in SUPPORTED_INSTRUMENT_TYPES:
            return (
                jsonify({
                    "error": (
                        f"Market-data refresh is not supported for "
                        f"instrument type '{instrument_type}'."
                    )
                }),
                422,
            )

        return None

    def build_refresh_response(security_id, operation, result):
        payload = {
            "security_id": security_id,
            "operation": operation,
            "status": result.status,
            "records_written": result.records_written,
        }

        if result.provider:
            payload["provider"] = result.provider

        if result.fallback_reason:
            payload["fallback_reason"] = result.fallback_reason

        if result.error:
            payload["error"] = result.error

        http_status = (
            200 if result.status in {"success", "unchanged", "no_data"} else 502
        )

        return jsonify(payload), http_status

    @blueprint.post("/securities/<int:security_id>/history")
    def refresh_security_history(security_id):
        security, error_response = load_security(security_id)

        if error_response:
            return error_response

        instrument_error = validate_security_instrument(security)
        if instrument_error:
            return instrument_error

        data = request.get_json(silent=True)

        if not isinstance(data, dict):
            return jsonify({
                "error": "A JSON request body is required."
            }), 400

        start_value = data.get("start_date")
        end_value = data.get("end_date")

        if not isinstance(start_value, str):
            return jsonify({
                "error": "start_date is required in YYYY-MM-DD format."
            }), 400

        try:
            start_date = date.fromisoformat(start_value)
            if start_date.isoformat() != start_value:
                raise ValueError
        except ValueError:
            return jsonify({
                "error": "start_date must be a valid YYYY-MM-DD date."
            }), 400

        end_date = None

        if end_value is not None:
            if not isinstance(end_value, str):
                return jsonify({
                    "error": "end_date must be a YYYY-MM-DD date."
                }), 400

            try:
                end_date = date.fromisoformat(end_value)
                if end_date.isoformat() != end_value:
                    raise ValueError
            except ValueError:
                return jsonify({
                    "error": "end_date must be a valid YYYY-MM-DD date."
                }), 400

            if end_date < start_date:
                return jsonify({
                    "error": "end_date cannot be earlier than start_date."
                }), 400

        result = market_data_service.refresh_history_result(
            security,
            start_date,
            end_date,
        )

        return build_refresh_response(
            security_id,
            "history",
            result,
        )

    @blueprint.post("/securities/<int:security_id>/quote")
    def refresh_security_quote(security_id):
        security, error_response = load_security(security_id)

        if error_response:
            return error_response

        instrument_error = validate_security_instrument(security)
        if instrument_error:
            return instrument_error

        result = market_data_service.refresh_quote_result(security)

        return build_refresh_response(
            security_id,
            "quote",
            result,
        )



    def launch_quote_refresh_worker(job_id):
        """Launch the quote worker independently of the HTTP request."""
        state_dir = os.path.join(
            os.path.expanduser("~"),
            ".local",
            "state",
            "portfolio-tracker",
        )
        os.makedirs(state_dir, mode=0o700, exist_ok=True)

        log_path = os.path.join(
            state_dir,
            "quote-refresh-worker.log",
        )

        log_file = open(
            log_path,
            "a",
            encoding="utf-8",
            buffering=1,
        )

        try:
            process = subprocess.Popen(
                [
                    sys.executable,
                    "-m",
                    "market_data.quote_refresh_worker",
                    "--job-id",
                    str(job_id),
                ],
                cwd=os.path.dirname(
                    os.path.dirname(os.path.abspath(__file__))
                ),
                stdin=subprocess.DEVNULL,
                stdout=log_file,
                stderr=subprocess.STDOUT,
                start_new_session=True,
                close_fds=True,
            )
        finally:
            log_file.close()

        return process.pid

    launch_worker = worker_launcher or launch_quote_refresh_worker

    @blueprint.post("/quotes/refresh")
    def refresh_active_quotes():
        """Queue a background refresh and return without waiting for providers."""
        job_id = str(uuid.uuid4())

        try:
            job, created = quote_refresh_state.create_job(job_id)

            if not created:
                return jsonify({
                    "status": job["status"],
                    "job_id": job["job_id"],
                    "message": "A quote refresh is already active.",
                }), 202

            try:
                launch_worker(job["job_id"])
            except Exception as exc:
                quote_refresh_state.update_job(
                    job["job_id"],
                    "failed",
                    error=(
                        "Could not launch quote-refresh worker: "
                        f"{type(exc).__name__}: {exc}"
                    ),
                )
                return jsonify({
                    "status": "failed",
                    "job_id": job["job_id"],
                    "error": "Could not launch quote-refresh worker.",
                }), 500


            return jsonify({
                "status": "queued",
                "job_id": job["job_id"],
                "message": "Quote refresh queued.",
            }), 202

        except Exception as exc:
            return jsonify({
                "status": "failed",
                "error": f"{type(exc).__name__}: {exc}",
            }), 500

    @blueprint.get("/quotes/refresh/<job_id>")
    def get_quote_refresh_status(job_id):
        """Return the state of one quote-refresh job."""
        try:
            job = quote_refresh_state.get_job(job_id)

            if job is None:
                return jsonify({
                    "status": "not_found",
                    "job_id": job_id,
                }), 404

            return jsonify(job), 200

        except Exception as exc:
            return jsonify({
                "status": "failed",
                "job_id": job_id,
                "error": f"{type(exc).__name__}: {exc}",
            }), 500

    return blueprint
