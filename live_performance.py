"""Live performance calculations using the existing XIRR cash-flow ledgers."""

from decimal import Decimal


ZERO = Decimal("0")


def _decimal(value):
    if value is None:
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _calculate_xirr_percent(fetch_all, rows, terminal_date, terminal_value):
    """Calculate XIRR after replacing the historical terminal value.

    Cash flows from the existing SQL functions are already denominated in
    the appropriate currency: INR for portfolio/accounts, native currency
    for individual securities.
    """
    if terminal_value is None:
        return None

    flows = [
        row for row in rows
        if row.get("entry_type") != "VALUATION"
        and row.get("entry_date") is not None
        and row.get("amount") is not None
    ]

    dates = [row["entry_date"] for row in flows]
    amounts = [_decimal(row["amount"]) for row in flows]

    dates.append(terminal_date)
    amounts.append(_decimal(terminal_value))

    if not any(amount > ZERO for amount in amounts):
        return None
    if not any(amount < ZERO for amount in amounts):
        return None

    result = fetch_all(
        """
        SELECT public.calculate_xirr_from_cash_flows(
            %s::date[],
            %s::numeric[]
        ) AS xirr;
        """,
        (dates, amounts),
    )

    if not result or result[0].get("xirr") is None:
        return None

    return _decimal(result[0]["xirr"]) * Decimal("100")


def calculate_live_xirr(
    fetch_all,
    valuation_date,
    portfolio_value_inr,
    accounts,
    securities,
):
    """Return current portfolio, account and security XIRR percentages.

    Account terminal values are reconstructed from current INR cash and
    current INR security values. An account is skipped if any component
    needed for its terminal value is missing.

    Security XIRR uses native-currency cash flows and native terminal value.
    """
    portfolio_xirr = None
    account_xirr = {}
    security_xirr = {}

    if portfolio_value_inr is not None:
        rows = fetch_all(
            """
            SELECT entry_date, amount, entry_type
            FROM public.get_total_portfolio_xirr_cash_flows_as_of_date(%s);
            """,
            (valuation_date,),
        )
        portfolio_xirr = _calculate_xirr_percent(
            fetch_all,
            rows,
            valuation_date,
            portfolio_value_inr,
        )

    securities_by_account = {}
    securities_with_values = []

    for security in securities:
        account_id = security["account_id"]
        securities_by_account.setdefault(account_id, []).append(security)

        account_security_id = security["account_security_id"]
        if security.get("native_value") is None:
            security_xirr[account_security_id] = None
            continue

        securities_with_values.append(security)

    # Fetch historical security cash flows once for all securities.
    # The SQL function preserves the existing BUY/SELL, demerger and
    # ESOP-grant rules. Current terminal values still come from the
    # live valuation data supplied by current_valuation.py.
    security_flows_by_id = {}

    if securities_with_values:
        rows = fetch_all(
            """
            SELECT
                account_security_id,
                entry_date,
                amount,
                entry_type
            FROM public.get_all_security_xirr_cash_flows_as_of_date(%s);
            """,
            (valuation_date,),
        )

        for row in rows:
            security_flows_by_id.setdefault(
                row["account_security_id"], []
            ).append(row)

    for security in securities_with_values:
        account_security_id = security["account_security_id"]

        rows = security_flows_by_id.get(account_security_id, [])

        security_xirr[account_security_id] = _calculate_xirr_percent(
            fetch_all,
            rows,
            valuation_date,
            security["native_value"],
        )

    for account in accounts:
        account_id = account["account_id"]
        cash_value = account.get("cash_value_inr")

        if cash_value is None:
            account_xirr[account_id] = None
            continue

        account_securities = securities_by_account.get(account_id, [])
        if any(item.get("inr_value") is None for item in account_securities):
            account_xirr[account_id] = None
            continue

        terminal_value = _decimal(cash_value) + sum(
            (_decimal(item["inr_value"]) for item in account_securities),
            ZERO,
        )

        rows = fetch_all(
            """
            SELECT entry_date, amount, entry_type
            FROM public.get_account_xirr_cash_flows_as_of_date(%s, %s);
            """,
            (account_id, valuation_date),
        )
        account_xirr[account_id] = _calculate_xirr_percent(
            fetch_all,
            rows,
            valuation_date,
            terminal_value,
        )

    return {
        "portfolio_xirr_percent": portfolio_xirr,
        "account_xirr_percent": account_xirr,
        "security_xirr_percent": security_xirr,
    }
