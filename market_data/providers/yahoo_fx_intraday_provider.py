"""Yahoo Finance provider for completed intraday FX candles."""

from datetime import datetime, timedelta, timezone
from decimal import Decimal, InvalidOperation

import yfinance as yf

from market_data.errors import MarketDataError
from market_data.fx_intraday_models import FxIntradayBar
from market_data.providers.yahoo_fx_provider import (
    YAHOO_FX_TICKER,
    BASE_CURRENCY,
    QUOTE_CURRENCY,
)


def _positive_decimal(value):
    if value is None:
        return None

    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None

    if not result.is_finite() or result <= 0:
        return None

    return result


class YahooFinanceFxIntradayProvider:
    """Retrieve the latest completed one-minute USD/INR candle."""

    CANDLE_INTERVAL = timedelta(minutes=1)

    def __init__(self, clock=None):
        self.clock = clock or (lambda: datetime.now(timezone.utc))

    def get_latest(self):
        """Return the latest completed one-minute candle, if available."""

        try:
            ticker = yf.Ticker(YAHOO_FX_TICKER)
            frame = ticker.history(
                period="1d",
                interval="1m",
                auto_adjust=False,
                actions=False,
                prepost=False,
                raise_errors=True,
            )
        except Exception as exc:
            raise MarketDataError(
                f"Yahoo Finance intraday FX request failed for "
                f"{YAHOO_FX_TICKER}"
            ) from exc

        if frame is None or frame.empty:
            return None

        now = self.clock()
        if now.tzinfo is None:
            raise ValueError("Provider clock must return a timezone-aware datetime")
        now = now.astimezone(timezone.utc)

        bars = []

        for index, row in frame.iterrows():
            try:
                timestamp = index.to_pydatetime() if hasattr(
                    index, "to_pydatetime"
                ) else index

                if not isinstance(timestamp, datetime):
                    continue

                # yfinance normally returns timezone-aware timestamps.
                # Treat a naive timestamp as UTC rather than local server time.
                if timestamp.tzinfo is None:
                    timestamp = timestamp.replace(tzinfo=timezone.utc)

                candle_start = timestamp.astimezone(timezone.utc)
                candle_close_time = candle_start + self.CANDLE_INTERVAL

                # Do not use an unfinished candle. Its Close can still change.
                if candle_close_time > now:
                    continue

                close = _positive_decimal(row.get("Close"))
                if close is None:
                    continue

                bars.append(
                    FxIntradayBar(
                        quote_time=candle_close_time,
                        base_currency=BASE_CURRENCY,
                        quote_currency=QUOTE_CURRENCY,
                        open=_positive_decimal(row.get("Open")),
                        high=_positive_decimal(row.get("High")),
                        low=_positive_decimal(row.get("Low")),
                        close=close,
                    )
                )
            except (TypeError, ValueError):
                continue

        if not bars:
            return None

        return max(bars, key=lambda bar: bar.quote_time)
