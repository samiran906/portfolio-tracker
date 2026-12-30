"""AMFI bulk latest and historical mutual-fund NAV provider."""

import time
from datetime import date, datetime, timedelta
from decimal import Decimal, InvalidOperation
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from market_data.errors import MarketDataError
from market_data.models import PriceBar


LATEST_URL = "https://portal.amfiindia.com/spages/NAVAll.txt"
HISTORY_URL = (
    "https://portal.amfiindia.com/DownloadNAVHistoryReport_Po.aspx"
)

MAX_ATTEMPTS = 3
RETRY_DELAYS = (1.0, 2.0)
RETRYABLE_HTTP_CODES = {429, 500, 502, 503, 504}
MAX_HISTORY_DAYS = 90


def _parse_nav(value):
    try:
        nav = Decimal(str(value).strip())
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise MarketDataError("AMFI returned an invalid NAV value") from exc

    if not nav.is_finite() or nav <= 0:
        raise MarketDataError(
            "AMFI returned a non-positive or non-finite NAV"
        )

    return nav


def _parse_date(value):
    try:
        return datetime.strptime(
            str(value).strip(), "%d-%b-%Y"
        ).date()
    except (ValueError, TypeError) as exc:
        raise MarketDataError("AMFI returned an invalid NAV date") from exc


def _validate_scheme_codes(scheme_codes):
    codes = {str(code).strip() for code in scheme_codes}
    if not codes:
        raise ValueError("At least one AMFI scheme code is required")

    if any(not code.isdigit() for code in codes):
        raise ValueError("AMFI scheme codes must contain only digits")

    return codes


class AMFIProvider:
    """Retrieve NAVs in bulk from AMFI's public text reports."""

    def __init__(self, timeout=60.0):
        self.timeout = timeout

    def _download(self, url):
        request = Request(
            url,
            headers={
                "Accept": "text/plain",
                "User-Agent": "PortfolioTracker/1.0",
            },
        )

        for attempt in range(MAX_ATTEMPTS):
            try:
                with urlopen(request, timeout=self.timeout) as response:
                    payload = response.read()

                if not payload:
                    raise MarketDataError("AMFI returned an empty response")

                return payload.decode("utf-8-sig", errors="replace")

            except HTTPError as exc:
                if (
                    exc.code in RETRYABLE_HTTP_CODES
                    and attempt < MAX_ATTEMPTS - 1
                ):
                    time.sleep(RETRY_DELAYS[attempt])
                    continue

                raise MarketDataError(
                    f"AMFI request failed with HTTP {exc.code}"
                ) from exc

            except (URLError, TimeoutError, OSError) as exc:
                if attempt < MAX_ATTEMPTS - 1:
                    time.sleep(RETRY_DELAYS[attempt])
                    continue

                raise MarketDataError(
                    f"AMFI request failed: {exc}"
                ) from exc

        raise MarketDataError("AMFI request attempts exhausted")

    @staticmethod
    def _parse_rows(text, scheme_codes, nav_index, date_index,
                    start_date=None, end_date=None):
        """Parse semicolon-delimited AMFI rows into scheme/date maps."""
        records = {code: {} for code in scheme_codes}

        for line in text.splitlines():
            fields = line.strip().split(";")
            if len(fields) <= max(nav_index, date_index):
                continue

            code = fields[0].strip()
            if code not in scheme_codes:
                continue

            try:
                nav_date = _parse_date(fields[date_index])
                nav = _parse_nav(fields[nav_index])
            except MarketDataError:
                # Headers, section labels and malformed rows are not NAV data.
                continue

            if start_date and nav_date < start_date:
                continue
            if end_date and nav_date > end_date:
                continue

            records[code][nav_date] = PriceBar(
                price_date=nav_date,
                close=nav,
                currency="INR",
            )

        return {
            code: [rows[day] for day in sorted(rows)]
            for code, rows in records.items()
        }

    def get_latest_navs(self, scheme_codes):
        """Download NAVAll.txt once and return latest NAV per requested code."""
        codes = _validate_scheme_codes(scheme_codes)
        text = self._download(LATEST_URL)

        # NAVAll.txt: Scheme Code;...;Net Asset Value;Date
        parsed = self._parse_rows(
            text,
            codes,
            nav_index=6,
            date_index=7,
        )

        return {
            code: bars[-1]
            for code, bars in parsed.items()
            if bars
        }

    def get_history(self, scheme_codes, start_date, end_date):
        """Download historical NAVs in inclusive windows of at most 90 days."""
        codes = _validate_scheme_codes(scheme_codes)

        if not isinstance(start_date, date) or not isinstance(end_date, date):
            raise TypeError("start_date and end_date must be dates")
        if end_date < start_date:
            raise ValueError("end_date must not precede start_date")

        combined = {code: {} for code in codes}
        cursor = start_date

        while cursor <= end_date:
            chunk_end = min(
                cursor + timedelta(days=MAX_HISTORY_DAYS - 1),
                end_date,
            )

            params = (
                f"frmdt={cursor.strftime('%d-%b-%Y')}"
                f"&todt={chunk_end.strftime('%d-%b-%Y')}"
            )
            text = self._download(f"{HISTORY_URL}?{params}")

            # Historical report: Scheme Code;...;Net Asset Value;Date
            parsed = self._parse_rows(
                text,
                codes,
                nav_index=6,
                date_index=7,
                start_date=cursor,
                end_date=chunk_end,
            )

            for code, bars in parsed.items():
                for bar in bars:
                    combined[code][bar.price_date] = bar

            cursor = chunk_end + timedelta(days=1)

        return {
            code: [rows[day] for day in sorted(rows)]
            for code, rows in combined.items()
        }
