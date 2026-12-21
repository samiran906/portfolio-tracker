"""Sequential batch refresh of latest stock and ETF quotes."""

from datetime import datetime, timezone
import time

from market_data.market_sessions import MarketSessionCalendar


class QuoteBatchRunner:
    """Refresh eligible stock and ETF securities during exchange sessions."""

    SUPPORTED_INSTRUMENT_TYPES = {"STOCK", "ETF"}

    def __init__(
        self,
        market_data_service,
        delay_seconds=1.0,
        market_sessions=None,
    ):
        if delay_seconds < 0:
            raise ValueError("delay_seconds cannot be negative")

        self.market_data_service = market_data_service
        self.delay_seconds = delay_seconds
        self.market_sessions = market_sessions or MarketSessionCalendar()

    def execute(self, securities):
        """Refresh each eligible security once, excluding closed markets."""
        results = []
        skipped = []
        seen = set()
        eligible_index = 0

        # Use one consistent point in time for the entire batch.
        batch_now = datetime.now(timezone.utc)

        for security in securities:
            try:
                raw_security_id = security["security_id"]
                if isinstance(raw_security_id, bool):
                    raise ValueError("Boolean is not a valid security ID")

                if isinstance(raw_security_id, str):
                    normalized_id = raw_security_id.strip()
                    if not normalized_id.isdigit():
                        raise ValueError("Security ID string must contain digits")
                    security_id = int(normalized_id)
                elif isinstance(raw_security_id, int):
                    security_id = raw_security_id
                else:
                    raise ValueError("Security ID must be an integer")

                if security_id <= 0:
                    raise ValueError("Security ID must be positive")
            except (KeyError, TypeError, ValueError, OverflowError):
                skipped.append({
                    "security_id": None,
                    "status": "skipped",
                    "reason": "Missing or invalid security_id",
                })
                continue

            if security_id in seen:
                continue
            seen.add(security_id)

            instrument_type = str(
                security.get("instrument_type") or ""
            ).strip().upper()

            if instrument_type not in self.SUPPORTED_INSTRUMENT_TYPES:
                skipped.append({
                    "security_id": security_id,
                    "status": "skipped",
                    "reason": (
                        f"Live quote refresh does not support "
                        f"instrument type '{instrument_type}'. "
                        "Only STOCK and ETF are refreshed."
                    ),
                })
                continue

            try:
                association_count = int(
                    security.get("active_association_count") or 0
                )
            except (TypeError, ValueError, OverflowError):
                skipped.append({
                    "security_id": security_id,
                    "status": "skipped",
                    "reason": "Invalid active association count",
                })
                continue

            if association_count != 1:
                skipped.append({
                    "security_id": security_id,
                    "status": "skipped",
                    "reason": (
                        "Multiple active portfolio account associations"
                    ),
                })
                continue

            try:
                market_open, market_reason = self.market_sessions.check(
                    security,
                    now=batch_now,
                )
            except Exception as exc:
                skipped.append({
                    "security_id": security_id,
                    "status": "skipped",
                    "reason": f"Could not determine market session: {exc}",
                })
                continue

            if not market_open:
                skipped.append({
                    "security_id": security_id,
                    "status": "skipped",
                    "reason": f"Market session closed: {market_reason}",
                })
                continue

            if eligible_index and self.delay_seconds:
                time.sleep(self.delay_seconds)

            eligible_index += 1

            try:
                refresh = self.market_data_service.refresh_quote_result(
                    security
                )

                item = {
                    "security_id": security_id,
                    "instrument_type": instrument_type,
                    "account_name": security.get("account_name"),
                    "security_name": security.get("name"),
                    "status": refresh.status,
                    "records_written": refresh.records_written,
                }

                if refresh.provider:
                    item["provider"] = refresh.provider
                if refresh.fallback_reason:
                    item["fallback_reason"] = refresh.fallback_reason
                if refresh.error:
                    item["error"] = refresh.error

            except Exception as exc:
                item = {
                    "security_id": security_id,
                    "instrument_type": instrument_type,
                    "account_name": security.get("account_name"),
                    "security_name": security.get("name"),
                    "status": "failed",
                    "records_written": 0,
                    "error": str(exc),
                }

            results.append(item)

        return {
            "results": results,
            "skipped": skipped,
            "attempted": len(results),
            "succeeded": sum(
                item["status"] == "success" for item in results
            ),
            "unchanged": sum(
                item["status"] == "unchanged" for item in results
            ),
            "no_data": sum(
                item["status"] == "no_data" for item in results
            ),
            "failed": sum(
                item["status"] == "failed" for item in results
            ),
            "skipped_count": len(skipped),
            "records_written": sum(
                item["records_written"] for item in results
            ),
        }
