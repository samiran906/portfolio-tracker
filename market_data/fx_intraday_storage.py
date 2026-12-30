"""PostgreSQL persistence for intraday foreign-exchange rates."""

from datetime import datetime, timezone

from market_data.fx_intraday_models import FxIntradayBar


class FxIntradayStorage:
    """Persist completed intraday FX candles."""

    def __init__(self, connection_factory):
        self._connection_factory = connection_factory

    def save_intraday(self, bars):
        if not bars:
            return 0

        if any(not isinstance(bar, FxIntradayBar) for bar in bars):
            raise TypeError("All records must be FxIntradayBar instances")

        pairs = {
            (bar.base_currency, bar.quote_currency)
            for bar in bars
        }
        if len(pairs) != 1:
            raise ValueError("All records must belong to the same currency pair")

        sql = """
            INSERT INTO fx_intraday_rates (
                quote_time,
                base_currency,
                quote_currency,
                open_rate,
                high_rate,
                low_rate,
                close_rate,
                provider,
                fetched_at
            )
            VALUES (%s, %s, %s, %s, %s, %s, %s, %s, NOW())
            ON CONFLICT (base_currency, quote_currency, quote_time)
            DO UPDATE SET
                open_rate = EXCLUDED.open_rate,
                high_rate = EXCLUDED.high_rate,
                low_rate = EXCLUDED.low_rate,
                close_rate = EXCLUDED.close_rate,
                provider = EXCLUDED.provider,
                fetched_at = NOW()
        """

        values = [
            (
                bar.quote_time,
                bar.base_currency,
                bar.quote_currency,
                bar.open,
                bar.high,
                bar.low,
                bar.close,
                "YAHOO_1M",
            )
            for bar in bars
        ]

        with self._connection_factory() as connection:
            with connection.cursor() as cursor:
                cursor.executemany(sql, values)

        return len(values)

    def get_latest_intraday_rate(
        self,
        base_currency="USD",
        quote_currency="INR",
    ):
        base_currency = base_currency.strip().upper()
        quote_currency = quote_currency.strip().upper()

        if len(base_currency) != 3 or len(quote_currency) != 3:
            raise ValueError("Currency codes must contain three characters")
        if base_currency == quote_currency:
            raise ValueError("Currency pair must contain different currencies")

        sql = """
            SELECT
                quote_time,
                close_rate,
                provider,
                fetched_at
            FROM fx_intraday_rates
            WHERE base_currency = %s
              AND quote_currency = %s
              AND quote_time <= NOW()
            ORDER BY quote_time DESC
            LIMIT 1
        """

        with self._connection_factory() as connection:
            with connection.cursor() as cursor:
                cursor.execute(sql, (base_currency, quote_currency))
                return cursor.fetchone()
