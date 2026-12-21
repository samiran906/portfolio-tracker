"""Exchange trading-session checks for dashboard quote refreshes."""

from datetime import datetime, time, timezone
from functools import lru_cache
from zoneinfo import ZoneInfo

import holidays


MARKETS = {
    "INR": {
        "code": "XNSE",
        "name": "NSE",
        "timezone": "Asia/Kolkata",
        "opens": time(9, 15),
        "closes": time(15, 30),
    },
    "USD": {
        "code": "XNYS",
        "name": "US equities",
        "timezone": "America/New_York",
        "opens": time(9, 30),
        "closes": time(16, 0),
        "half_day_close": time(13, 0),
    },
}


@lru_cache(maxsize=64)
def _holiday_calendar(market: str, year: int, category: str | None):
    """Cache one exchange calendar per market, year and category."""
    options = {
        "years": year,
        "language": "en",
    }
    if category is not None:
        options["categories"] = category

    return holidays.financial_holidays(market, **options)


class MarketSessionCalendar:
    """Determine whether a security's exchange is in its regular session."""

    def check(self, security: dict, now: datetime | None = None):
        """Return (is_open, reason); fail closed for unsupported currencies."""
        currency = str(security.get("currency") or "").strip().upper()
        config = MARKETS.get(currency)

        if config is None:
            return False, f"Unsupported market currency '{currency or 'missing'}'"

        now = now or datetime.now(timezone.utc)

        if now.tzinfo is None or now.utcoffset() is None:
            raise ValueError("Market-session time must be timezone-aware")

        local_now = now.astimezone(ZoneInfo(config["timezone"]))
        session_date = local_now.date()
        local_time = local_now.time().replace(tzinfo=None)

        if session_date.weekday() >= 5:
            return False, "weekend"

        full_holidays = _holiday_calendar(
            config["code"], session_date.year, None
        )
        holiday_name = full_holidays.get(session_date)

        if holiday_name:
            return False, f"exchange holiday: {holiday_name}"

        closing_time = config["closes"]

        if currency == "USD":
            half_days = _holiday_calendar(
                config["code"], session_date.year, "half_day"
            )
            if session_date in half_days:
                closing_time = config["half_day_close"]

        if local_time < config["opens"]:
            return False, (
                f"before {config['name']} opening time "
                f"{config['opens'].strftime('%H:%M')}"
            )

        if local_time >= closing_time:
            return False, (
                f"at or after {config['name']} closing time "
                f"{closing_time.strftime('%H:%M')}"
            )

        return True, None
