"""Current/latest portfolio valuation, separate from historical reporting."""

from datetime import date, timedelta, timezone
from decimal import Decimal

from live_performance import calculate_live_xirr
from live_daily_metrics import build_live_daily_metrics


ZERO = Decimal("0")
STALE_AFTER_DAYS = 3
INTRADAY_FX_FRESHNESS = timedelta(minutes=10)


def _decimal(value):
    if value is None:
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _age_days(observed_date, valuation_date):
    if observed_date is None:
        return None
    return (valuation_date - observed_date).days


def _freshness(observed_date, valuation_date):
    if observed_date is None or observed_date > valuation_date:
        return "MISSING"
    age = _age_days(observed_date, valuation_date)
    return "FRESH" if age <= STALE_AFTER_DAYS else "STALE"


def _select_bank_snapshot(rows):
    """Select the newest valid bank snapshot from newest-first rows.

    A valid snapshot contains either a single balance or both split balances.
    A newer incomplete snapshot is returned separately as a warning date.
    """
    selected = None
    selected_index = None
    incomplete = None
    incomplete_index = None

    for index, row in enumerate(rows):
        has_data = any(
            row.get(field) is not None
            for field in (
                "balance",
                "global_market_balance",
                "indian_market_balance",
                "balance_date",
                "recorded_at",
            )
        )
        if not has_data:
            continue

        valid = (
            row.get("balance") is not None
            or (
                row.get("global_market_balance") is not None
                and row.get("indian_market_balance") is not None
            )
        )

        if valid and selected is None:
            selected = row
            selected_index = index
        elif not valid and incomplete is None:
            incomplete = row
            incomplete_index = index

    warning_date = None
    if incomplete is not None and (
        selected is None or incomplete_index < selected_index
    ):
        warning_date = incomplete.get("balance_date")

    return selected, warning_date


def _build_fx_lookup(rows, intraday_rows=None, now=None):
    """Build latest FX lookup, preferring sufficiently fresh intraday rates."""
    result = {}

    for row in rows:
        base = row["base_currency"].strip().upper()
        quote = row["quote_currency"].strip().upper()
        key = (base, quote)

        if key not in result or row["rate_date"] > result[key]["rate_date"]:
            selected = dict(row)
            selected["fx_source"] = "DAILY"
            selected["quote_time"] = None
            result[key] = selected

    if now is None:
        return result

    if now.tzinfo is None or now.utcoffset() is None:
        raise ValueError("FX lookup timestamp must be timezone-aware")

    now = now.astimezone(timezone.utc)

    for row in intraday_rows or []:
        quote_time = row["quote_time"]

        if quote_time.tzinfo is None or quote_time.utcoffset() is None:
            raise ValueError("Intraday FX quote_time must be timezone-aware")

        quote_time = quote_time.astimezone(timezone.utc)
        age = now - quote_time

        if age < timedelta(0) or age > INTRADAY_FX_FRESHNESS:
            continue

        base = row["base_currency"].strip().upper()
        quote = row["quote_currency"].strip().upper()
        key = (base, quote)

        selected = dict(row)
        selected["fx_source"] = "INTRADAY"
        selected["quote_time"] = quote_time
        result[key] = selected

    return result

def _convert_to_inr(amount, currency, valuation_date, fx_lookup):
    amount = _decimal(amount)
    currency = (currency or "").strip().upper()

    if amount is None:
        return None, {
            "status": "MISSING",
            "rate": None,
            "rate_date": None,
            "provider": None,
            "source": None,
            "quote_time": None,
        }

    if currency == "INR":
        return amount, {
            "status": "FRESH",
            "rate": Decimal("1"),
            "rate_date": valuation_date,
            "provider": "IDENTITY",
            "source": "IDENTITY",
            "quote_time": None,
        }

    direct = fx_lookup.get((currency, "INR"))
    inverse = fx_lookup.get(("INR", currency))

    if direct:
        selected = direct
        rate = _decimal(direct["close_rate"])
    elif inverse:
        selected = inverse
        inverse_rate = _decimal(inverse["close_rate"])
        rate = (Decimal("1") / inverse_rate) if inverse_rate else None
    else:
        return None, {
            "status": "MISSING",
            "rate": None,
            "rate_date": None,
            "provider": None,
            "source": None,
            "quote_time": None,
        }

    rate_date = selected.get("rate_date")
    provider = selected.get("provider")
    source = selected.get("fx_source", "DAILY")
    quote_time = selected.get("quote_time")

    if rate is None or rate <= ZERO:
        return None, {
            "status": "MISSING",
            "rate": None,
            "rate_date": rate_date,
            "provider": provider,
            "source": source,
            "quote_time": quote_time,
        }

    status = (
        "FRESH"
        if source == "INTRADAY"
        else _freshness(rate_date, valuation_date)
    )

    return amount * rate, {
        "status": status,
        "rate": rate,
        "rate_date": rate_date,
        "provider": provider,
        "source": source,
        "quote_time": quote_time,
    }

def _valid_security_price(value):
    """Return True only for finite, strictly positive prices."""
    if value is None:
        return False

    price = _decimal(value)
    return price.is_finite() and price > ZERO


def _select_security_price(holding):
    """Select the newest price observation with a matching currency."""

    security_currency = (
        holding["security_currency"] or ""
    ).strip().upper()

    daily_currency = (
        holding["daily_currency"] or ""
    ).strip().upper()

    quote_currency = (
        holding["quote_currency"] or ""
    ).strip().upper()

    daily_price_invalid = (
        holding["daily_close"] is not None
        and not _valid_security_price(holding["daily_close"])
    )

    quote_price_invalid = (
        holding["quote_price"] is not None
        and not _valid_security_price(holding["quote_price"])
    )

    daily_valid = (
        _valid_security_price(holding["daily_close"])
        and holding["daily_price_date"] is not None
        and bool(security_currency)
        and daily_currency == security_currency
    )

    quote_valid = (
        _valid_security_price(holding["quote_price"])
        and holding["quote_date"] is not None
        and bool(security_currency)
        and quote_currency == security_currency
    )

    daily_currency_mismatch = (
        holding["daily_close"] is not None
        and daily_currency != security_currency
    )

    quote_currency_mismatch = (
        holding["quote_price"] is not None
        and quote_currency != security_currency
    )

    use_quote = (
        quote_valid
        and (
            not daily_valid
            or holding["quote_date"] >= holding["daily_price_date"]
        )
    )

    if use_quote:
        return {
            "price": _decimal(holding["quote_price"]),
            "price_date": holding["quote_date"],
            "price_currency": quote_currency,
            "price_source": "LIVE_QUOTE",
            "provider": holding["quote_provider"],
            "observed_at": holding["quote_time"],
            "daily_currency_mismatch": daily_currency_mismatch,
            "quote_currency_mismatch": quote_currency_mismatch,
            "daily_price_invalid": daily_price_invalid,
            "quote_price_invalid": quote_price_invalid,
        }

    if daily_valid:
        return {
            "price": _decimal(holding["daily_close"]),
            "price_date": holding["daily_price_date"],
            "price_currency": daily_currency,
            "price_source": "DAILY_CLOSE",
            "provider": "DAILY_PRICE_HISTORY",
            "observed_at": holding["daily_price_date"],
            "daily_currency_mismatch": daily_currency_mismatch,
            "quote_currency_mismatch": quote_currency_mismatch,
            "daily_price_invalid": daily_price_invalid,
            "quote_price_invalid": quote_price_invalid,
        }

    return {
        "price": None,
        "price_date": None,
        "price_currency": security_currency,
        "price_source": None,
        "provider": None,
        "observed_at": None,
        "daily_currency_mismatch": daily_currency_mismatch,
        "quote_currency_mismatch": quote_currency_mismatch,
        "daily_price_invalid": daily_price_invalid,
        "quote_price_invalid": quote_price_invalid,
    }


def build_current_valuation(fetch_all):
    """Build a current valuation using read-only queries and stored observations."""

    clock = fetch_all("""
        SELECT
            (NOW() AT TIME ZONE 'Asia/Kolkata')::date AS valuation_date,
            NOW() AS generated_at;
    """)[0]
    valuation_date = clock["valuation_date"]

    accounts = fetch_all("""
        SELECT
            id AS account_id,
            name AS account_name,
            account_type,
            account_role,
            funding_model,
            base_currency
        FROM accounts
        WHERE is_active = TRUE
          AND account_role IN ('PORTFOLIO', 'BALANCE_ONLY')
        ORDER BY id;
    """)

    holdings = fetch_all("""
        WITH latest_holding AS (
            SELECT DISTINCT ON (c.account_security_id)
                c.account_security_id,
                c.quantity_held,
                c.cost_basis,
                c.average_cost,
                c.transaction_date,
                c.transaction_sequence
            FROM account_security_transaction_calculations c
            ORDER BY
                c.account_security_id,
                c.transaction_sequence DESC
        )
        SELECT
            a.id AS account_id,
            a.name AS account_name,
            ase.id AS account_security_id,
            ase.closed_on,
            s.id AS security_id,
            s.name AS security_name,
            s.symbol,
            s.instrument_type,
            s.exchange,
            s.currency AS security_currency,
            h.quantity_held,
            h.cost_basis,
            h.average_cost,
            h.transaction_date AS last_transaction_date,
            dp.price_date AS daily_price_date,
            dp.close_price AS daily_close,
            dp.currency AS daily_currency,
            q.price AS quote_price,
            q.quote_time,
            (q.quote_time AT TIME ZONE 'Asia/Kolkata')::date AS quote_date,
            q.currency AS quote_currency,
            q.provider AS quote_provider
        FROM latest_holding h
        JOIN account_securities ase
          ON ase.id = h.account_security_id
        JOIN accounts a
          ON a.id = ase.account_id
        JOIN securities s
          ON s.id = ase.security_id
        LEFT JOIN LATERAL (
            SELECT price_date, close_price, currency
            FROM security_prices
            WHERE security_id = s.id
              AND price_date <= %s
            ORDER BY price_date DESC
            LIMIT 1
        ) dp ON TRUE
        LEFT JOIN LATERAL (
            SELECT price, quote_time, currency, provider
            FROM security_quotes
            WHERE security_id = s.id
              AND s.instrument_type IN ('STOCK', 'ETF')
              AND (
                  provider = 'Yahoo Finance'
                  OR (provider = 'NSE' AND s.exchange = 'NSE')
              )
              AND currency = s.currency
              AND quote_time <= NOW()
            ORDER BY quote_time DESC
            LIMIT 1
        ) q ON TRUE
        WHERE a.is_active = TRUE
          AND a.account_role = 'PORTFOLIO'
          AND h.quantity_held > 0
        ORDER BY a.id, s.name, ase.id;
    """, (valuation_date,))

    fx_rows = fetch_all("""
        SELECT DISTINCT ON (base_currency, quote_currency)
            base_currency,
            quote_currency,
            rate_date,
            close_rate,
            provider
        FROM fx_rates
        WHERE rate_date <= %s
        ORDER BY
            base_currency,
            quote_currency,
            rate_date DESC,
            fetched_at DESC;
    """, (valuation_date,))
    intraday_fx_rows = fetch_all("""
        SELECT DISTINCT ON (base_currency, quote_currency)
            base_currency,
            quote_currency,
            quote_time,
            close_rate,
            provider
        FROM fx_intraday_rates
        WHERE quote_time <= NOW()
        ORDER BY
            base_currency,
            quote_currency,
            quote_time DESC,
            fetched_at DESC;
    """)

    fx_lookup = _build_fx_lookup(
        fx_rows,
        intraday_rows=intraday_fx_rows,
        now=clock["generated_at"],
    )

    wallets = fetch_all("""
        SELECT
            w.account_id,
            w.cash_balance,
            w.currency,
            w.updated_at
        FROM account_wallet_cash w
        JOIN accounts a ON a.id = w.account_id
        WHERE a.is_active = TRUE;
    """)
    wallet_by_id = {row["account_id"]: row for row in wallets}

    banks = fetch_all("""
        SELECT
            a.id AS account_id,
            b.balance,
            b.global_market_balance,
            b.indian_market_balance,
            b.balance_date,
            b.recorded_at,
            a.base_currency AS currency
        FROM accounts a
        LEFT JOIN account_bank_balance_history b
          ON b.account_id = a.id
        WHERE a.is_active = TRUE
          AND a.account_type = 'BANK'
          AND a.account_role = 'PORTFOLIO'
        ORDER BY
            a.id,
            b.balance_date DESC NULLS LAST,
            b.recorded_at DESC NULLS LAST;
    """)
    bank_rows_by_id = {}
    for row in banks:
        bank_rows_by_id.setdefault(row["account_id"], []).append(row)

    ledger_cash = fetch_all("""
        SELECT
            cb.account_id,
            cb.cash_balance,
            cb.currency,
            activity.latest_ledger_date
        FROM account_cash_balances cb
        JOIN accounts a ON a.id = cb.account_id
        LEFT JOIN LATERAL (
            SELECT MAX(event_date) AS latest_ledger_date
            FROM (
                SELECT transaction_date AS event_date
                FROM account_cash_transactions
                WHERE account_id = cb.account_id

                UNION ALL

                SELECT transfer_date AS event_date
                FROM account_transfers
                WHERE from_account_id = cb.account_id
                   OR to_account_id = cb.account_id
            ) events
        ) activity ON TRUE
        WHERE a.is_active = TRUE
          AND a.account_role = 'PORTFOLIO'
          AND a.funding_model = 'DIRECT_BANK';
    """)
    ledger_by_id = {row["account_id"]: row for row in ledger_cash}

    retirement = fetch_all("""
        SELECT
            a.id AS account_id,
            a.name AS account_name,
            a.base_currency AS account_currency,
            s.balance,
            s.currency,
            s.balance_date,
            s.created_at
        FROM accounts a
        LEFT JOIN LATERAL (
            SELECT balance, currency, balance_date, created_at
            FROM account_balance_snapshots
            WHERE account_id = a.id
              AND balance_date <= %s
              AND balance IS NOT NULL
            ORDER BY balance_date DESC, created_at DESC
            LIMIT 1
        ) s ON TRUE
        WHERE a.is_active = TRUE
          AND a.account_role = 'BALANCE_ONLY'
        ORDER BY a.id;
    """, (valuation_date,))

    missing = []
    stale = []
    security_results = []
    account_results = []
    portfolio_inr = ZERO

    for holding in holdings:
        selected_price = _select_security_price(holding)

        price = selected_price["price"]
        price_date = selected_price["price_date"]
        price_currency = selected_price["price_currency"]
        price_source = selected_price["price_source"]
        provider = selected_price["provider"]
        observed_at = selected_price["observed_at"]

        freshness = _freshness(price_date, valuation_date)
        quantity = _decimal(holding["quantity_held"])
        native_value = quantity * price if price is not None else None
        inr_value, fx_info = _convert_to_inr(
            native_value, price_currency, valuation_date, fx_lookup
        )

        key = f"security:{holding['account_security_id']}"
        if freshness == "MISSING":
            missing.append(key)
        elif freshness == "STALE":
            stale.append(key)
        if native_value is not None:
            if fx_info["status"] == "MISSING":
                missing.append(f"fx:{price_currency}/INR")
            elif fx_info["status"] == "STALE":
                stale.append(f"fx:{price_currency}/INR")

        if inr_value is not None:
            portfolio_inr += inr_value

        data_warnings = []

        if holding["closed_on"] is not None:
            data_warnings.append(
                "NONZERO_HOLDING_WITH_CLOSED_DATE"
            )

        if selected_price["daily_currency_mismatch"]:
            data_warnings.append(
                "DAILY_PRICE_CURRENCY_MISMATCH"
            )

        if selected_price["quote_currency_mismatch"]:
            data_warnings.append(
                "QUOTE_CURRENCY_MISMATCH"
            )

        if selected_price["daily_price_invalid"]:
            data_warnings.append(
                "INVALID_DAILY_PRICE"
            )

        if selected_price["quote_price_invalid"]:
            data_warnings.append(
                "INVALID_QUOTE_PRICE"
            )

        security_results.append({
            "account_id": holding["account_id"],
            "account_name": holding["account_name"],
            "account_security_id": holding["account_security_id"],
            "security_id": holding["security_id"],
            "security_name": holding["security_name"],
            "symbol": holding["symbol"],
            "instrument_type": holding["instrument_type"],
            "exchange": holding["exchange"],
            "quantity": quantity,
            "cost_basis": _decimal(holding["cost_basis"]),
            "average_cost": _decimal(holding["average_cost"]),
            "closed_on": holding["closed_on"],
            "data_warning": (
                data_warnings[0] if data_warnings else None
            ),
            "data_warnings": data_warnings,
            "price": price,
            "price_currency": price_currency,
            "price_date": price_date,
            "price_observed_at": observed_at,
            "price_source": price_source,
            "provider": provider,
            "freshness_status": freshness,
            "native_value": native_value,
            "inr_value": inr_value,
            "fx": fx_info,
        })

    for account in accounts:
        if account["account_role"] != "PORTFOLIO":
            continue

        account_id = account["account_id"]
        account_currency = account["base_currency"]
        amount = None
        source = None
        balance_date = None
        recorded_at = None
        incomplete_snapshot_date = None

        if account["account_type"] == "BANK":
            bank, incomplete_snapshot_date = _select_bank_snapshot(
                bank_rows_by_id.get(account_id, [])
            )
            if bank and bank["balance"] is not None:
                amount = _decimal(bank["balance"])
            elif (
                bank
                and bank["global_market_balance"] is not None
                and bank["indian_market_balance"] is not None
            ):
                amount = (
                    _decimal(bank["global_market_balance"])
                    + _decimal(bank["indian_market_balance"])
                )
            source = "BANK_SNAPSHOT"
            if bank:
                balance_date = bank["balance_date"]
                recorded_at = bank["recorded_at"]

        elif account["funding_model"] == "WALLET":
            wallet = wallet_by_id.get(account_id)
            if wallet:
                amount = _decimal(wallet["cash_balance"])
                account_currency = wallet["currency"]
                source = "WALLET_SNAPSHOT"
                recorded_at = wallet["updated_at"]
            else:
                source = "WALLET_SNAPSHOT"

        elif account["funding_model"] == "DIRECT_BANK":
            ledger = ledger_by_id.get(account_id)
            if ledger:
                amount = _decimal(ledger["cash_balance"])
                account_currency = ledger["currency"]
                source = "LEDGER"
                balance_date = ledger["latest_ledger_date"]
            else:
                source = "LEDGER"

        if amount is None:
            cash_status = "MISSING"
        elif source == "LEDGER":
            cash_status = "DERIVED"
        else:
            cash_status = "AVAILABLE"
        cash_inr, cash_fx = _convert_to_inr(
            amount, account_currency, valuation_date, fx_lookup
        )

        if amount is None:
            missing.append(f"cash:{account_id}")
        elif cash_fx["status"] == "MISSING":
            missing.append(f"fx:{account_currency}/INR")
        elif cash_fx["status"] == "STALE":
            stale.append(f"fx:{account_currency}/INR")

        if cash_inr is not None:
            portfolio_inr += cash_inr

        account_results.append({
            "account_id": account_id,
            "account_name": account["account_name"],
            "account_type": account["account_type"],
            "account_role": account["account_role"],
            "funding_model": account["funding_model"],
            "base_currency": account["base_currency"],
            "currency": account_currency,
            "cash_balance": amount,
            "cash_value_inr": cash_inr,
            "cash_source": source,
            "cash_status": cash_status,
            "balance_date": balance_date,
            "recorded_at": recorded_at,
            "incomplete_snapshot_date": incomplete_snapshot_date,
            "data_warning": (
                "NEWER_INCOMPLETE_BANK_SNAPSHOT"
                if incomplete_snapshot_date is not None
                else None
            ),
            "fx": cash_fx,
        })

    retirement_results = []
    retirement_inr = ZERO

    for row in retirement:
        amount = _decimal(row["balance"])
        currency = row["currency"] or row["account_currency"]
        converted, fx_info = _convert_to_inr(
            amount, currency, valuation_date, fx_lookup
        )

        if amount is None:
            missing.append(f"retirement:{row['account_id']}")
        elif fx_info["status"] == "MISSING":
            missing.append(f"fx:{currency}/INR")
        elif fx_info["status"] == "STALE":
            stale.append(f"fx:{currency}/INR")

        if converted is not None:
            retirement_inr += converted

        retirement_results.append({
            "account_id": row["account_id"],
            "account_name": row["account_name"],
            "balance": amount,
            "currency": currency,
            "balance_date": row["balance_date"],
            "recorded_at": row["created_at"],
            "snapshot_status": "AVAILABLE" if amount is not None else "MISSING",
            "inr_value": converted,
            "fx": fx_info,
        })

    net_worth_inr = portfolio_inr + retirement_inr

    has_incomplete_bank_snapshot = any(
        account["incomplete_snapshot_date"] is not None
        for account in account_results
    )
    status = (
        "COMPLETE"
        if not missing and not stale and not has_incomplete_bank_snapshot
        else "INCOMPLETE"
    )

    # Calculate current XIRR from the existing cash-flow ledgers.
    # Do not calculate portfolio XIRR from a partial terminal valuation.
    live_xirr = calculate_live_xirr(
        fetch_all,
        valuation_date,
        portfolio_inr if not missing else None,
        account_results,
        security_results,
    )

    for account in account_results:
        account["account_xirr_percent"] = (
            live_xirr["account_xirr_percent"].get(account["account_id"])
        )

    for security in security_results:
        security["security_xirr_percent"] = (
            live_xirr["security_xirr_percent"].get(
                security["account_security_id"]
            )
        )

    # Include balance-only account metadata for daily-change calculations.
    daily_accounts = account_results + [
        account for account in accounts
        if account["account_role"] == "BALANCE_ONLY"
    ]

    live_daily = build_live_daily_metrics(
        fetch_all,
        valuation_date,
        portfolio_inr if not missing else None,
        daily_accounts,
        security_results,
        retirement_results,
        portfolio_complete=not missing,
    )

    for account in account_results:
        metrics = live_daily["account_daily_metrics"].get(
            account["account_id"]
        )
        if metrics is not None:
            account["daily_change"] = metrics["daily_change"]
            account["daily_change_percent"] = metrics["daily_change_percent"]

    for retirement_account in retirement_results:
        metrics = live_daily["account_daily_metrics"].get(
            retirement_account["account_id"]
        )
        if metrics is not None:
            retirement_account["daily_change"] = metrics["daily_change"]
            retirement_account["daily_change_percent"] = (
                metrics["daily_change_percent"]
            )

    return {
        "valuation_date": valuation_date,
        "generated_at": clock["generated_at"],
        "currency": "INR",
        "status": status,
        "portfolio_value_inr": portfolio_inr,
        "portfolio_xirr_percent": live_xirr["portfolio_xirr_percent"],
        "previous_valuation_date": live_daily["previous_valuation_date"],
        "portfolio_daily_change": live_daily["portfolio_daily_change"],
        "portfolio_daily_change_percent": (
            live_daily["portfolio_daily_change_percent"]
        ),
        "retirement_daily_change": live_daily["retirement_daily_change"],
        "net_worth_daily_change": live_daily["net_worth_daily_change"],
        "net_worth_daily_change_percent": (
            live_daily["net_worth_daily_change_percent"]
        ),
        "retirement_value_inr": retirement_inr,
        "net_worth_inr": net_worth_inr,
        "accounts": account_results,
        "securities": security_results,
        "retirement_accounts": retirement_results,
        "data_quality": {
            "missing_components": sorted(set(missing)),
            "stale_components": sorted(set(stale)),
            "stale_after_calendar_days": STALE_AFTER_DAYS,
        },
    }
