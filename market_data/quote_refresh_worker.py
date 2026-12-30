"""Background worker for dashboard quote refreshes."""

import argparse
import logging

from psycopg import connect
from psycopg.rows import dict_row

from app import _database_url
from market_data.flask_routes import (
    QUOTE_REFRESH_COOLDOWN_SECONDS,
    QUOTE_REFRESH_KEY,
    QUOTE_REFRESH_LOCK_ID,
    QUOTE_REFRESH_LOCK_NAMESPACE,
)
from market_data.quote_batch import QuoteBatchRunner
from market_data.service import MarketDataService
from market_data.storage import MarketDataStorage
from market_data.quote_refresh_state import QuoteRefreshState


logger = logging.getLogger(__name__)


def _default_connection_factory():
    return connect(_database_url(), row_factory=dict_row)


def run_quote_refresh(
    job_id,
    connection_factory=None,
    market_data_service=None,
    state_manager=None,
):
    """Execute one quote batch outside the HTTP request process."""
    connection_factory = connection_factory or _default_connection_factory
    state_manager = state_manager or QuoteRefreshState()

    storage = MarketDataStorage(connection_factory)
    if market_data_service is None:
        market_data_service = MarketDataService(storage)

    runner = QuoteBatchRunner(
        market_data_service,
        delay_seconds=1.0,
    )

    lock_connection = None
    lock_acquired = False

    try:
        if not state_manager.update_job(job_id, "running"):
            logger.warning(
                "Quote-refresh job %s is no longer current; worker exiting.",
                job_id,
            )
            return 0

        lock_connection = connection_factory()

        with lock_connection.cursor() as cursor:
            cursor.execute(
                "SELECT pg_try_advisory_lock(%s, %s) AS acquired",
                (
                    QUOTE_REFRESH_LOCK_NAMESPACE,
                    QUOTE_REFRESH_LOCK_ID,
                ),
            )
            lock_acquired = bool(cursor.fetchone()["acquired"])

        if not lock_acquired:
            state_manager.update_job(
                job_id,
                "already_running",
                message="Another quote refresh holds the database lock.",
            )
            return 0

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

        lock_connection.commit()

        retry_after = (
            cooldown_row["retry_after_seconds"]
            if cooldown_row
            else 0
        )

        if retry_after and retry_after > 0:
            state_manager.update_job(
                job_id,
                "cooldown",
                retry_after_seconds=int(retry_after),
            )
            return 0

        securities = storage.get_active_market_data_securities()
        report = runner.execute(securities)

        # Preserve the existing rule: cooldown starts only after completion.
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

        state_manager.update_job(
            job_id,
            "completed",
            cooldown_seconds=QUOTE_REFRESH_COOLDOWN_SECONDS,
            result=report,
        )
        return 0

    except Exception as exc:
        logger.exception("Quote-refresh worker failed for job %s", job_id)

        try:
            if lock_connection is not None:
                lock_connection.rollback()
        except Exception:
            logger.exception("Rollback failed for quote-refresh job %s", job_id)

        state_manager.update_job(
            job_id,
            "failed",
            error=f"{type(exc).__name__}: {exc}",
        )
        return 1

    finally:
        if lock_connection is not None:
            if lock_acquired:
                try:
                    lock_connection.rollback()
                    with lock_connection.cursor() as cursor:
                        cursor.execute(
                            "SELECT pg_advisory_unlock(%s, %s)",
                            (
                                QUOTE_REFRESH_LOCK_NAMESPACE,
                                QUOTE_REFRESH_LOCK_ID,
                            ),
                        )
                    lock_connection.commit()
                except Exception:
                    logger.exception(
                        "Could not explicitly release quote-refresh lock"
                    )
                    try:
                        lock_connection.rollback()
                    except Exception:
                        pass

            try:
                lock_connection.close()
            except Exception:
                pass


def main():
    parser = argparse.ArgumentParser(
        description="Execute one background dashboard quote refresh."
    )
    parser.add_argument("--job-id", required=True)
    args = parser.parse_args()

    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s %(levelname)s %(message)s",
    )

    return run_quote_refresh(args.job_id)


if __name__ == "__main__":
    raise SystemExit(main())
