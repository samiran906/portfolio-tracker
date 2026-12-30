"""Normalized models for intraday foreign-exchange rates."""

import re
from dataclasses import dataclass
from datetime import datetime, timezone
from decimal import Decimal


@dataclass(frozen=True)
class FxIntradayBar:
    """One completed intraday FX candle, timestamped at candle close."""

    quote_time: datetime
    base_currency: str
    quote_currency: str
    close: Decimal
    open: Decimal | None = None
    high: Decimal | None = None
    low: Decimal | None = None

    def __post_init__(self):
        if not isinstance(self.quote_time, datetime):
            raise TypeError("quote_time must be a datetime")

        if self.quote_time.tzinfo is None:
            raise ValueError("quote_time must be timezone-aware")

        object.__setattr__(
            self,
            "quote_time",
            self.quote_time.astimezone(timezone.utc),
        )

        for field_name in ("base_currency", "quote_currency"):
            value = getattr(self, field_name)
            if not isinstance(value, str):
                raise TypeError(f"{field_name} must be a string")

            normalized = value.strip().upper()
            if not re.fullmatch(r"[A-Z]{3}", normalized):
                raise ValueError(
                    f"{field_name} must be a three-character currency code"
                )
            object.__setattr__(self, field_name, normalized)

        if self.base_currency == self.quote_currency:
            raise ValueError("Currency pair must contain different currencies")

        for field_name in ("close", "open", "high", "low"):
            value = getattr(self, field_name)
            if value is None and field_name != "close":
                continue

            if (
                not isinstance(value, Decimal)
                or not value.is_finite()
                or value <= 0
            ):
                raise ValueError(
                    f"{field_name} must be a finite positive Decimal"
                )

        if (
            self.high is not None
            and self.low is not None
            and self.high < self.low
        ):
            raise ValueError("high must not be lower than low")
