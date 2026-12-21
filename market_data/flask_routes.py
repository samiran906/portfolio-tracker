"""Flask endpoints for per-security market-data refreshes."""

from datetime import date

from flask import Blueprint, jsonify, request

from market_data.service import MarketDataService
from market_data.storage import MarketDataStorage
from market_data.quote_batch import QuoteBatchRunner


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

    quote_batch_runner = QuoteBatchRunner(
        market_data_service,
        delay_seconds=1.0,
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


    @blueprint.post("/quotes/refresh")
    def refresh_active_quotes():
        """Refresh active portfolio quotes with a shared cooldown."""
        with connection_factory() as lock_connection:
            lock_acquired = False

            try:
                with lock_connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT pg_try_advisory_lock(%s, %s) AS acquired
                        """,
                        (
                            QUOTE_REFRESH_LOCK_NAMESPACE,
                            QUOTE_REFRESH_LOCK_ID,
                        ),
                    )
                    lock_acquired = cursor.fetchone()["acquired"]

                if not lock_acquired:
                    return jsonify({
                        "status": "already_running",
                        "message": "A quote refresh is already running.",
                    }), 202

                # Session-level advisory locks survive transaction commits.
                lock_connection.commit()

                with lock_connection.cursor() as cursor:
                    cursor.execute(
                        """
                        SELECT GREATEST(
                            0,
                            CEIL(EXTRACT(EPOCH FROM (
                                last_completed_at
                                + (%s * INTERVAL '1 second')
                                - NOW()
                            )))::int
                        ) AS retry_after_seconds
                        FROM market_data_refresh_state
                        WHERE refresh_key = %s
                        """,
                        (
                            QUOTE_REFRESH_COOLDOWN_SECONDS,
                            QUOTE_REFRESH_KEY,
                        ),
                    )
                    cooldown_row = cursor.fetchone()

                # Finish the cooldown-read transaction before provider calls.
                lock_connection.commit()

                if (
                    cooldown_row
                    and cooldown_row["retry_after_seconds"] > 0
                ):
                    return jsonify({
                        "status": "cooldown",
                        "retry_after_seconds": (
                            cooldown_row["retry_after_seconds"]
                        ),
                    }), 429

                securities = storage.get_active_market_data_securities()
                report = quote_batch_runner.execute(securities)

                # Persist cooldown only after the batch completes.
                with lock_connection.cursor() as cursor:
                    cursor.execute(
                        """
                        INSERT INTO market_data_refresh_state (
                            refresh_key,
                            last_completed_at
                        )
                        VALUES (%s, NOW())
                        ON CONFLICT (refresh_key)
                        DO UPDATE SET
                            last_completed_at = EXCLUDED.last_completed_at
                        """,
                        (QUOTE_REFRESH_KEY,),
                    )

                lock_connection.commit()

                return jsonify({
                    "status": "completed",
                    "cooldown_seconds": QUOTE_REFRESH_COOLDOWN_SECONDS,
                    **report,
                }), 200

            except Exception as exc:
                lock_connection.rollback()
                return jsonify({
                    "status": "failed",
                    "error": str(exc),
                }), 500

            finally:
                if lock_acquired:
                    try:
                        # Recover from any unfinished or failed transaction.
                        lock_connection.rollback()

                        with lock_connection.cursor() as cursor:
                            cursor.execute(
                                """
                                SELECT pg_advisory_unlock(%s, %s)
                                """,
                                (
                                    QUOTE_REFRESH_LOCK_NAMESPACE,
                                    QUOTE_REFRESH_LOCK_ID,
                                ),
                            )

                        lock_connection.commit()

                    except Exception:
                        # Closing the connection releases any remaining
                        # session-level advisory lock.
                        lock_connection.rollback()

    return blueprint
