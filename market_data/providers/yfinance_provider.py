"""Yahoo Finance provider for stock and ETF history and latest quotes."""

from datetime import date, timedelta, timezone
from decimal import Decimal, InvalidOperation
from typing import Optional
from zoneinfo import ZoneInfo

import yfinance as yf

from market_data.errors import MarketDataError
from market_data.models import MarketQuote, PriceBar

# Interval used only for dashboard live-quote refreshes.
# Historical daily prices continue to use interval='1d'.
LIVE_QUOTE_INTERVAL = "1m"


def _decimal(value) -> Optional[Decimal]:
    """Convert a finite, non-null provider value to Decimal."""
    if value is None:
        return None

    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError):
        return None

    if not result.is_finite():
        return None

    return result


def _valid_ticker(symbol: str) -> str:
    """Validate a configured Yahoo Finance ticker without guessing suffixes."""
    if not isinstance(symbol, str):
        raise ValueError("Ticker symbol must be a string")

    ticker = symbol.strip()

    if not ticker or len(ticker) > 32:
        raise ValueError("Ticker symbol is empty or too long")

    if any(ch.isspace() for ch in ticker):
        raise ValueError("Ticker symbol must not contain whitespace")

    if not all(ch.isalnum() or ch in ".-^=" for ch in ticker):
        raise ValueError("Ticker symbol contains unsupported characters")

    return ticker


def _market_timezone(ticker) -> timezone:
    """Return the exchange timezone, falling back to UTC if unavailable."""
    try:
        zone_name = ticker.fast_info.get("timezone")
        if zone_name:
            return ZoneInfo(str(zone_name))
    except Exception:
        pass

    return timezone.utc


class YahooFinanceProvider:
    """Retrieve daily bars and the latest available quote using yfinance."""

    @staticmethod
    def _download_ticker_frame(frame, ticker: str, ticker_count: int):
        """Extract one ticker's OHLC frame from yf.download() output."""
        if frame is None or frame.empty:
            return None

        columns = frame.columns
        if getattr(columns, "nlevels", 1) > 1:
            for level in range(columns.nlevels):
                if ticker in columns.get_level_values(level):
                    try:
                        return frame.xs(ticker, axis=1, level=level)
                    except (KeyError, ValueError):
                        pass
            return None

        return frame if ticker_count == 1 else None

    def get_latest_quotes(
        self,
        symbols: dict[str, str],
    ) -> dict[str, MarketQuote | Exception]:
        """
        Fetch multiple latest quotes using two Yahoo batch downloads.

        symbols maps Yahoo ticker symbols to configured currency codes.
        Each result is either a MarketQuote or an exception for that ticker.
        """
        if not isinstance(symbols, dict) or not symbols:
            raise ValueError(
                "symbols must be a non-empty ticker-to-currency mapping"
            )

        normalized = {}
        for symbol, currency in symbols.items():
            ticker = _valid_ticker(symbol)
            code = str(currency or "").strip().upper()
            if len(code) != 3:
                raise ValueError(f"Invalid configured currency for {ticker}")
            if ticker in normalized:
                raise ValueError(f"Duplicate Yahoo ticker: {ticker}")
            normalized[ticker] = code

        tickers = list(normalized)
        results: dict[str, MarketQuote | Exception] = {}
        options = {
            "tickers": tickers,
            "auto_adjust": False,
            "actions": False,
            "threads": True,
            "progress": False,
            "group_by": "ticker",
            "multi_level_index": True,
            "timeout": 20,
        }

        try:
            intraday = yf.download(
                **options,
                period="1d",
                interval=LIVE_QUOTE_INTERVAL,
            )
        except Exception as exc:
            error = MarketDataError(
                f"Yahoo Finance intraday batch request failed: {exc}"
            )
            return {ticker: error for ticker in tickers}

        try:
            daily = yf.download(
                **options,
                period="5d",
                interval="1d",
            )
        except Exception as exc:
            error = MarketDataError(
                f"Yahoo Finance daily batch request failed: {exc}"
            )
            return {ticker: error for ticker in tickers}

        for ticker, currency in normalized.items():
            try:
                intraday_frame = self._download_ticker_frame(
                    intraday, ticker, len(tickers)
                )
                daily_frame = self._download_ticker_frame(
                    daily, ticker, len(tickers)
                )

                if intraday_frame is None or intraday_frame.empty:
                    raise MarketDataError(
                        f"No intraday data returned for {ticker}"
                    )
                if daily_frame is None or daily_frame.empty:
                    raise MarketDataError(
                        f"No daily data returned for {ticker}"
                    )
                if "Close" not in intraday_frame.columns:
                    raise MarketDataError(
                        f"Intraday Close is missing for {ticker}"
                    )
                if "Close" not in daily_frame.columns:
                    raise MarketDataError(
                        f"Daily Close is missing for {ticker}"
                    )

                valid_intraday = intraday_frame[
                    intraday_frame["Close"].notna()
                ]
                valid_daily = daily_frame[
                    daily_frame["Close"].notna()
                ]
                if valid_intraday.empty:
                    raise MarketDataError(
                        f"No valid intraday Close returned for {ticker}"
                    )
                if valid_daily.empty:
                    raise MarketDataError(
                        f"No valid daily candles returned for {ticker}"
                    )

                latest_index = valid_intraday.index[-1]
                latest_row = valid_intraday.iloc[-1]
                price = _decimal(latest_row.get("Close"))
                if price is None or price <= 0:
                    raise MarketDataError(
                        f"Latest intraday Close is invalid for {ticker}"
                    )

                bar_time = latest_index.to_pydatetime()
                if bar_time.tzinfo is None:
                    bar_time = bar_time.replace(tzinfo=timezone.utc)
                quote_time = bar_time.astimezone(timezone.utc)

                daily_index = valid_daily.index[-1]
                daily_date = (
                    daily_index.date()
                    if hasattr(daily_index, "date")
                    else date.fromisoformat(str(daily_index)[:10])
                )
                if daily_date != bar_time.date():
                    raise MarketDataError(
                        f"Today's daily candle is not available for {ticker}"
                    )

                current_day = valid_daily.iloc[-1]
                previous_day = (
                    valid_daily.iloc[-2]
                    if len(valid_daily) >= 2
                    else None
                )
                previous_close = (
                    _decimal(previous_day.get("Close"))
                    if previous_day is not None
                    else None
                )

                results[ticker] = MarketQuote(
                    price=price,
                    quote_time=quote_time,
                    currency=currency,
                    open=_decimal(current_day.get("Open")),
                    high=_decimal(current_day.get("High")),
                    low=_decimal(current_day.get("Low")),
                    previous_close=previous_close,
                )

            except Exception as exc:
                results[ticker] = (
                    exc if isinstance(exc, MarketDataError)
                    else MarketDataError(
                        f"Could not build Yahoo Finance quote for "
                        f"{ticker}: {exc}"
                    )
                )

        return results

    def get_history(
        self,
        symbol: str,
        start_date: date,
        end_date: Optional[date] = None,
        currency: Optional[str] = None,
    ) -> list[PriceBar]:
        """Return daily bars for start_date through end_date, inclusive."""
        ticker_symbol = _valid_ticker(symbol)

        if end_date is not None and end_date < start_date:
            raise ValueError("end_date must not precede start_date")

        # Yahoo's end parameter is exclusive.
        exclusive_end = (end_date or date.today()) + timedelta(days=1)

        try:
            ticker = yf.Ticker(ticker_symbol)
            frame = ticker.history(
                start=start_date.isoformat(),
                end=exclusive_end.isoformat(),
                interval="1d",
                auto_adjust=False,
                actions=False,
                raise_errors=True,
            )
        except Exception as exc:
            raise MarketDataError(
                f"Yahoo Finance history request failed for {ticker_symbol}"
            ) from exc

        if frame is None or frame.empty:
            return []

        resolved_currency = (currency or "").strip().upper()
        if not resolved_currency:
            try:
                resolved_currency = str(ticker.fast_info.get("currency") or "").upper()
            except Exception:
                resolved_currency = ""

        if len(resolved_currency) != 3:
            raise MarketDataError(
                f"Yahoo Finance did not provide a valid currency for {ticker_symbol}; "
                "pass the security's configured currency explicitly"
            )

        bars = []
        for index, row in frame.iterrows():
            try:
                bar_date = index.date()
            except AttributeError:
                bar_date = date.fromisoformat(str(index)[:10])

            close = _decimal(row.get("Close"))
            if close is None or close <= 0:
                continue

            bars.append(
                PriceBar(
                    price_date=bar_date,
                    close=close,
                    currency=resolved_currency,
                    open=_decimal(row.get("Open")),
                    high=_decimal(row.get("High")),
                    low=_decimal(row.get("Low")),
                )
            )

        return sorted(bars, key=lambda bar: bar.price_date)

    def get_latest_quote(
        self,
        symbol: str,
        currency: Optional[str] = None,
    ) -> MarketQuote:
        """Return the latest available intraday bar as the current quote."""
        ticker_symbol = _valid_ticker(symbol)

        try:
            ticker = yf.Ticker(ticker_symbol)
            fast_info = ticker.fast_info
            history = ticker.history(
                period="1d",
                interval=LIVE_QUOTE_INTERVAL,
                auto_adjust=False,
                actions=False,
                raise_errors=True,
            )
        except Exception as exc:
            raise MarketDataError(
                f"Yahoo Finance quote request failed for {ticker_symbol}"
            ) from exc

        if history is None or history.empty:
            raise MarketDataError(
                f"No recent intraday price data returned for {ticker_symbol}"
            )

        latest_index = history.index[-1]
        latest_row = history.iloc[-1]

        price = _decimal(latest_row.get("Close"))
        if price is None or price <= 0:
            raise MarketDataError(
                f"Latest intraday close is invalid for {ticker_symbol}"
            )

        resolved_currency = (currency or "").strip().upper()
        if not resolved_currency:
            try:
                resolved_currency = str(fast_info.get("currency") or "").upper()
            except Exception:
                resolved_currency = ""

        if len(resolved_currency) != 3:
            raise MarketDataError(
                f"Yahoo Finance did not provide a valid currency for {ticker_symbol}; "
                "pass the security's configured currency explicitly"
            )

        try:
            market_tz = _market_timezone(ticker)
            bar_time = latest_index.to_pydatetime()

            # Yahoo normally supplies timezone-aware timestamps. If it
            # supplies a naive timestamp, interpret it in the exchange timezone.
            if bar_time.tzinfo is None:
                bar_time = bar_time.replace(tzinfo=market_tz)

            quote_time = bar_time.astimezone(timezone.utc)
        except Exception as exc:
            raise MarketDataError(
                f"Could not determine quote timestamp for {ticker_symbol}"
            ) from exc

        # previous_close is optional metadata. A provider failure here must
        # not discard an otherwise valid intraday quote.
        try:
            previous_close = _decimal(fast_info.get("previous_close"))
        except Exception:
            previous_close = None

        return MarketQuote(
            price=price,
            quote_time=quote_time,
            currency=resolved_currency,
            # These OHLC values describe the latest intraday bar.
            open=_decimal(latest_row.get("Open")),
            high=_decimal(latest_row.get("High")),
            low=_decimal(latest_row.get("Low")),
            previous_close=previous_close,
        )
