"""Account-aware provider selection and market-data refresh orchestration."""

import logging
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, timezone
from typing import Literal

from market_data.errors import MarketDataError
from market_data.models import MarketQuote
from market_data.providers.amfi_provider import AMFIProvider
from market_data.providers.mfapi_provider import MFapiProvider
from market_data.providers.nse_provider import NSEProvider
from market_data.providers.yfinance_provider import YahooFinanceProvider
from market_data.storage import MarketDataStorage

logger = logging.getLogger(__name__)

RefreshStatus = Literal["success", "unchanged", "no_data", "failed"]

ZERODHA = "zerodha"
INDMONEY = "indmoney"
PAYTM_MONEY = "paytm money"


@dataclass(frozen=True)
class RefreshResult:
    """Refresh outcome, including the provider used."""

    security_id: int
    operation: str
    status: RefreshStatus
    records_written: int = 0
    error: str | None = None
    provider: str | None = None
    fallback_reason: str | None = None

    @property
    def succeeded(self) -> bool:
        return self.status == "success"


class MarketDataService:
    """Refresh market data using the provider assigned to each account."""

    def __init__(
        self,
        storage: MarketDataStorage,
        yahoo_provider=None,
        mfapi_provider=None,
        nse_provider=None,
        amfi_provider=None,
    ):
        self.storage = storage
        self.yahoo = yahoo_provider or YahooFinanceProvider()
        self.mfapi = mfapi_provider or MFapiProvider()
        self.nse = nse_provider or NSEProvider()
        self.amfi = amfi_provider or AMFIProvider()

    @staticmethod
    def _account_name(security: dict) -> str:
        name = str(security.get("account_name") or "").strip().casefold()
        if not name:
            raise ValueError("Missing portfolio account name")
        return name

    @staticmethod
    def _instrument_type(security: dict) -> str:
        return str(security.get("instrument_type") or "").strip().upper()

    @staticmethod
    def _currency(security: dict) -> str:
        currency = str(security.get("currency") or "").strip().upper()
        if len(currency) != 3:
            raise ValueError("Security currency must be configured")
        return currency

    @staticmethod
    def _symbol(value, description: str) -> str:
        if not isinstance(value, str) or not value.strip():
            raise ValueError(f"Missing {description}")
        return value.strip()

    @staticmethod
    def _zerodha_yahoo_symbol(symbol: str) -> str:
        """Convert an unsuffixed Zerodha symbol to its Yahoo NSE ticker."""
        ticker = MarketDataService._symbol(
            symbol, "Yahoo Finance fallback ticker"
        )
        if ticker.upper().endswith((".NS", ".BO")):
            return ticker
        return f"{ticker}.NS"

    @staticmethod
    def _nse_series(symbol: str) -> str:
        return "GB" if symbol.upper().startswith("SGB") else "EQ"

    def _provider_route(self, security: dict) -> dict:
        """Validate the account/instrument combination and resolve identifiers."""
        account = self._account_name(security)
        instrument = self._instrument_type(security)
        symbol = security.get("symbol")
        broker_symbol = security.get("broker_symbol")

        if account == ZERODHA:
            if instrument not in {"STOCK", "ETF"}:
                raise ValueError(
                    f"Zerodha market-data refresh does not support {instrument}"
                )

            nse_symbol = self._symbol(
                broker_symbol or symbol, "Zerodha NSE symbol"
            )
            yahoo_symbol = self._zerodha_yahoo_symbol(symbol)

            return {
                "provider": "NSE",
                "nse_symbol": nse_symbol,
                "yahoo_symbol": yahoo_symbol,
                "series": self._nse_series(nse_symbol),
                "currency": self._currency(security),
            }

        if account == INDMONEY:
            if instrument not in {"STOCK", "ETF"}:
                raise ValueError(
                    f"INDmoney market-data refresh does not support {instrument}"
                )

            return {
                "provider": "Yahoo Finance",
                "yahoo_symbol": self._symbol(
                    broker_symbol or symbol, "Yahoo Finance ticker"
                ),
                "currency": self._currency(security),
            }

        if account == PAYTM_MONEY:
            if instrument != "MUTUAL_FUND":
                raise ValueError(
                    f"Paytm Money market-data refresh does not support {instrument}"
                )

            if symbol is None or not str(symbol).strip().isdigit():
                raise ValueError("Missing or invalid MFapi scheme code")

            return {
                "provider": "MFapi",
                "scheme_code": str(symbol).strip(),
            }

        raise ValueError(
            f"Unsupported market-data account: {security.get('account_name')!r}"
        )

    def _fetch_history(self, security, start_date, end_date):
        route = self._provider_route(security)

        if route["provider"] == "MFapi":
            bars = self.mfapi.get_history(
                route["scheme_code"], start_date, end_date
            )
            return bars, "MFapi", None

        if route["provider"] == "Yahoo Finance":
            bars = self.yahoo.get_history(
                route["yahoo_symbol"],
                start_date,
                end_date,
                currency=route["currency"],
            )
            return bars, "Yahoo Finance", None

        nse_error = None

        try:
            bars = self.nse.get_history(
                route["nse_symbol"],
                start_date,
                end_date,
                currency=route["currency"],
                series=route["series"],
            )
            if bars:
                return bars, "NSE", None
            nse_error = "NSE returned no historical data"
        except Exception as exc:
            nse_error = str(exc)

        try:
            bars = self.yahoo.get_history(
                route["yahoo_symbol"],
                start_date,
                end_date,
                currency=route["currency"],
            )
            return bars, "Yahoo Finance", nse_error
        except Exception as exc:
            raise MarketDataError(
                f"NSE failed: {nse_error}; Yahoo Finance fallback failed: {exc}"
            ) from exc

    def refresh_amfi_mutual_fund_batch(self, plans):
        """Bulk-refresh incremental Paytm Money mutual-fund NAV history.

        Historical NAVs and the latest NAV snapshot are downloaded in bulk.
        Each security is then filtered to its own planned date range and saved
        independently, so one storage failure does not stop other securities.
        """
        results = {}
        scheme_to_plan = {}

        for item in plans:
            security_id = int(item.security_id)

            try:
                route = self._provider_route(item.security)
                if route["provider"] != "MFapi":
                    raise ValueError(
                        "AMFI batch refresh only supports Paytm Money "
                        "mutual funds"
                    )

                scheme_code = route["scheme_code"]
                if scheme_code in scheme_to_plan:
                    raise ValueError(
                        f"Duplicate AMFI scheme code in batch: {scheme_code}"
                    )

                scheme_to_plan[scheme_code] = item

            except Exception as exc:
                results[security_id] = RefreshResult(
                    security_id=security_id,
                    operation="history",
                    status="failed",
                    provider="AMFI",
                    error=str(exc),
                )

        if not scheme_to_plan:
            return results

        start_date = min(
            item.start_date for item in scheme_to_plan.values()
        )
        end_date = max(
            item.end_date for item in scheme_to_plan.values()
        )
        scheme_codes = list(scheme_to_plan)

        try:
            historical = self.amfi.get_history(
                scheme_codes,
                start_date,
                end_date,
            )
            latest = self.amfi.get_latest_navs(scheme_codes)

        except Exception as exc:
            error = f"AMFI bulk refresh failed: {exc}"
            logger.warning(error)

            for item in scheme_to_plan.values():
                results[item.security_id] = RefreshResult(
                    security_id=item.security_id,
                    operation="history",
                    status="failed",
                    provider="AMFI",
                    error=error,
                )

            return results

        for scheme_code, item in scheme_to_plan.items():
            security_id = int(item.security_id)

            try:
                by_date = {}

                for bar in historical.get(scheme_code, []):
                    if item.start_date <= bar.price_date <= item.end_date:
                        by_date[bar.price_date] = bar

                latest_bar = latest.get(scheme_code)
                if (
                    latest_bar is not None
                    and item.start_date
                    <= latest_bar.price_date
                    <= item.end_date
                ):
                    # Prefer the latest snapshot if both feeds contain
                    # the same NAV date.
                    by_date[latest_bar.price_date] = latest_bar

                bars = [by_date[day] for day in sorted(by_date)]
                count = (
                    self.storage.save_history(security_id, bars)
                    if bars else 0
                )

                results[security_id] = RefreshResult(
                    security_id=security_id,
                    operation="history",
                    status="success" if count else "no_data",
                    records_written=count,
                    provider="AMFI",
                )

            except Exception as exc:
                logger.warning(
                    "AMFI history save failed for security_id=%s: %s",
                    security_id,
                    exc,
                )
                results[security_id] = RefreshResult(
                    security_id=security_id,
                    operation="history",
                    status="failed",
                    provider="AMFI",
                    error=str(exc),
                )

        return results

    def refresh_history(
        self,
        security: dict,
        start_date: date,
        end_date: date | None = None,
    ) -> int:
        """Fetch and store history; return records submitted for upsert."""
        security_id = int(security["security_id"])
        bars, _, _ = self._fetch_history(security, start_date, end_date)

        if not bars:
            logger.info(
                "No historical prices returned for security_id=%s",
                security_id,
            )
            return 0

        return self.storage.save_history(security_id, bars)

    def refresh_history_result(
        self,
        security: dict,
        start_date: date,
        end_date: date | None = None,
    ) -> RefreshResult:
        """Refresh history and return provider and fallback details."""
        security_id = _safe_security_id(security)

        try:
            if security_id <= 0:
                raise ValueError("security_id must be positive")

            bars, provider, fallback_reason = self._fetch_history(
                security, start_date, end_date
            )
            count = (
                self.storage.save_history(security_id, bars)
                if bars else 0
            )

            return RefreshResult(
                security_id=security_id,
                operation="history",
                status="success" if count else "no_data",
                records_written=count,
                provider=provider,
                fallback_reason=fallback_reason,
            )

        except Exception as exc:
            logger.warning(
                "Market-data history refresh failed for security_id=%s: %s",
                security_id,
                exc,
            )
            return RefreshResult(
                security_id=security_id,
                operation="history",
                status="failed",
                error=str(exc),
            )

    def _fetch_quote(self, security):
        route = self._provider_route(security)

        if route["provider"] == "MFapi":
            nav = self.mfapi.get_latest_nav(route["scheme_code"])
            quote = MarketQuote(
                price=nav.close,
                quote_time=datetime.combine(
                    nav.price_date, time.min, tzinfo=timezone.utc
                ),
                currency=nav.currency,
            )
            return quote, "MFapi", None

        if route["provider"] == "Yahoo Finance":
            quote = self.yahoo.get_latest_quote(
                route["yahoo_symbol"],
                currency=route["currency"],
            )
            return quote, "Yahoo Finance", None

        try:
            quote = self.nse.get_latest_quote(
                route["nse_symbol"],
                currency=route["currency"],
                series=route["series"],
            )
            return quote, "NSE", None
        except Exception as exc:
            # SGB quotes are not reliably available from Yahoo Finance. Keep
            # the last successful NSE quote rather than trying an invalid
            # cross-provider fallback.
            if route["series"] == "GB":
                raise MarketDataError(
                    f"NSE quote failed for SGB {route['nse_symbol']}; "
                    "Yahoo Finance fallback is not supported"
                ) from exc
            nse_error = str(exc)

        try:
            quote = self.yahoo.get_latest_quote(
                route["yahoo_symbol"],
                currency=route["currency"],
            )
            return quote, "Yahoo Finance", nse_error
        except Exception as exc:
            raise MarketDataError(
                f"NSE failed: {nse_error}; Yahoo Finance fallback failed: {exc}"
            ) from exc

    def refresh_quote_batch_results(
        self, securities: list[dict]
    ) -> list[RefreshResult]:
        """Refresh a mixed batch using NSE first and one shared Yahoo batch."""
        results = {}
        yahoo_pending = {}
        yahoo_currencies = {}

        def save_result(security_id, quote, provider, fallback_reason=None):
            try:
                saved = self.storage.save_quote(
                    security_id, quote, provider
                )
                results[security_id] = RefreshResult(
                    security_id=security_id,
                    operation="quote",
                    status="success" if saved else "unchanged",
                    records_written=1 if saved else 0,
                    provider=provider,
                    fallback_reason=fallback_reason,
                )
            except Exception as exc:
                results[security_id] = RefreshResult(
                    security_id=security_id,
                    operation="quote",
                    status="failed",
                    error=str(exc),
                    provider=provider,
                    fallback_reason=fallback_reason,
                )

        for security in securities:
            security_id = _safe_security_id(security)
            if security_id <= 0:
                results[security_id] = RefreshResult(
                    security_id=security_id,
                    operation="quote",
                    status="failed",
                    error="security_id must be positive",
                )
                continue

            try:
                route = self._provider_route(security)

                if route["provider"] == "Yahoo Finance":
                    ticker = route["yahoo_symbol"]
                    currency = route["currency"]
                    yahoo_pending.setdefault(ticker, []).append(
                        (security_id, None)
                    )
                    yahoo_currencies[ticker] = currency
                    continue

                if route["provider"] != "NSE":
                    results[security_id] = RefreshResult(
                        security_id=security_id,
                        operation="quote",
                        status="failed",
                        error=(
                            "Batch quote refresh supports only "
                            "NSE and Yahoo Finance securities"
                        ),
                    )
                    continue

                try:
                    quote = self.nse.get_latest_quote(
                        route["nse_symbol"],
                        currency=route["currency"],
                        series=route["series"],
                    )
                except Exception as nse_exc:
                    if route["series"] == "GB":
                        results[security_id] = RefreshResult(
                            security_id=security_id,
                            operation="quote",
                            status="failed",
                            error=(
                                f"NSE quote failed for SGB "
                                f"{route['nse_symbol']}; "
                                "Yahoo Finance fallback is not supported"
                            ),
                        )
                        continue

                    ticker = route["yahoo_symbol"]
                    yahoo_pending.setdefault(ticker, []).append(
                        (security_id, str(nse_exc))
                    )
                    yahoo_currencies[ticker] = route["currency"]
                    continue

                save_result(security_id, quote, "NSE")

            except Exception as exc:
                results[security_id] = RefreshResult(
                    security_id=security_id,
                    operation="quote",
                    status="failed",
                    error=str(exc),
                )

        if yahoo_pending:
            try:
                quotes = self.yahoo.get_latest_quotes(yahoo_currencies)
            except Exception as exc:
                quotes = {
                    ticker: MarketDataError(
                        f"Yahoo Finance batch request failed: {exc}"
                    )
                    for ticker in yahoo_currencies
                }

            for ticker, security_entries in yahoo_pending.items():
                quote_or_error = quotes.get(
                    ticker,
                    MarketDataError(
                        f"Yahoo Finance returned no result for {ticker}"
                    ),
                )

                for security_id, fallback_reason in security_entries:
                    if isinstance(quote_or_error, Exception):
                        error = str(quote_or_error)
                        if fallback_reason:
                            error = (
                                f"NSE failed: {fallback_reason}; "
                                f"Yahoo Finance fallback failed: {error}"
                            )
                        results[security_id] = RefreshResult(
                            security_id=security_id,
                            operation="quote",
                            status="failed",
                            error=error,
                            provider="Yahoo Finance",
                            fallback_reason=fallback_reason,
                        )
                    else:
                        save_result(
                            security_id,
                            quote_or_error,
                            "Yahoo Finance",
                            fallback_reason,
                        )

        return [
            results.get(
                _safe_security_id(security),
                RefreshResult(
                    security_id=_safe_security_id(security),
                    operation="quote",
                    status="failed",
                    error="No batch result was produced",
                ),
            )
            for security in securities
        ]

    def refresh_quote_result(self, security: dict) -> RefreshResult:
        """Refresh a quote without overwriting stored data on provider failure."""
        security_id = _safe_security_id(security)

        try:
            if security_id <= 0:
                raise ValueError("security_id must be positive")

            quote, provider, fallback_reason = self._fetch_quote(security)
            saved = self.storage.save_quote(security_id, quote, provider)

            return RefreshResult(
                security_id=security_id,
                operation="quote",
                status="success" if saved else "unchanged",
                records_written=1 if saved else 0,
                provider=provider,
                fallback_reason=fallback_reason,
            )

        except Exception as exc:
            logger.warning(
                "Market-data quote refresh failed for security_id=%s: %s",
                security_id,
                exc,
            )
            return RefreshResult(
                security_id=security_id,
                operation="quote",
                status="failed",
                error=str(exc),
            )

    def refresh_quote(self, security: dict) -> bool:
        """Backward-compatible boolean result for quote refreshes."""
        return self.refresh_quote_result(security).succeeded

    def refresh_recent_history(
        self,
        security: dict,
        lookback_days: int = 14,
        end_date: date | None = None,
    ) -> int:
        """Refresh a recent history window, including the end date."""
        if lookback_days < 1:
            raise ValueError("lookback_days must be at least 1")

        target_date = end_date or date.today()
        return self.refresh_history(
            security,
            start_date=target_date - timedelta(days=lookback_days - 1),
            end_date=target_date,
        )


def _safe_security_id(security: dict) -> int:
    """Return a usable security ID for reporting malformed input."""
    try:
        return int(security.get("security_id", 0))
    except (TypeError, ValueError, AttributeError):
        return 0
