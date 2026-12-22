"""Daily performance metrics for the current/latest dashboard valuation."""

from decimal import Decimal


ZERO = Decimal("0")
HUNDRED = Decimal("100")


PREVIOUS_MARKET_DATE_SQL = """
WITH market_dates AS (
    SELECT DISTINCT sp.price_date
    FROM security_prices sp
    JOIN account_securities ase
        ON ase.security_id = sp.security_id
    JOIN accounts a
        ON a.id = ase.account_id
    WHERE a.account_role = 'PORTFOLIO'
      AND a.is_active = TRUE
      AND sp.price_date <= %s
),
latest_market_date AS (
    SELECT MAX(price_date) AS price_date
    FROM market_dates
),
prior_market_date AS (
    SELECT MAX(md.price_date) AS price_date
    FROM market_dates md
    CROSS JOIN latest_market_date lm
    WHERE md.price_date < lm.price_date
)
SELECT
    CASE
        WHEN lm.price_date < %s THEN lm.price_date
        ELSE pm.price_date
    END AS previous_valuation_date
FROM latest_market_date lm
CROSS JOIN prior_market_date pm;
"""


FALLBACK_PREVIOUS_DATE_SQL = """
SELECT MAX(event_date) AS previous_valuation_date
FROM (
    SELECT balance_date AS event_date
    FROM account_wallet_cash_history
    WHERE balance_date < %s

    UNION ALL

    SELECT transaction_date
    FROM account_cash_transactions
    WHERE transaction_date < %s

    UNION ALL

    SELECT transfer_date
    FROM account_transfers
    WHERE transfer_date < %s

    UNION ALL

    SELECT balance_date
    FROM account_balance_snapshots
    WHERE balance_date < %s
) events;
"""


PORTFOLIO_EXTERNAL_FLOWS_SQL = """
SELECT COALESCE(SUM(flow), 0) AS net_external_flows
FROM (
    SELECT
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN act.transaction_type = 'DEPOSIT' THEN act.amount
                WHEN act.transaction_type = 'WITHDRAWAL' THEN -act.amount
            END,
            act.currency, 'INR'::CHAR(3), act.transaction_date
        ) AS flow
    FROM account_cash_transactions act
    JOIN accounts a ON a.id = act.account_id
    WHERE a.account_role = 'PORTFOLIO'
      AND a.is_active = TRUE
      AND COALESCE(a.funding_model, 'NOT_APPLICABLE') <> 'DIRECT_BANK'
      AND act.transaction_type IN ('DEPOSIT', 'WITHDRAWAL')
      AND act.transaction_date > %s
      AND act.transaction_date <= %s

    UNION ALL

    SELECT
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN st.transaction_type = 'BUY' THEN st.settlement_amount
                WHEN st.transaction_type = 'SELL' THEN -st.settlement_amount
            END,
            st.currency, 'INR'::CHAR(3), st.transaction_date
        ) AS flow
    FROM security_transactions st
    JOIN account_securities ase ON ase.id = st.account_security_id
    JOIN accounts a ON a.id = ase.account_id
    WHERE a.account_role = 'PORTFOLIO'
      AND a.is_active = TRUE
      AND a.funding_model = 'DIRECT_BANK'
      AND st.transaction_type IN ('BUY', 'SELL')
      AND st.transaction_date > %s
      AND st.transaction_date <= %s
) contributions;
"""


ACCOUNT_DAILY_FLOWS_SQL = """
SELECT COALESCE(SUM(flow), 0) AS net_flows
FROM (
    SELECT
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN act.transaction_type = 'DEPOSIT' THEN act.amount
                WHEN act.transaction_type = 'WITHDRAWAL' THEN -act.amount
            END,
            act.currency, a.base_currency, act.transaction_date
        ) AS flow
    FROM account_cash_transactions act
    JOIN accounts a ON a.id = act.account_id
    WHERE act.account_id = %s
      AND COALESCE(a.funding_model, 'NOT_APPLICABLE') <> 'DIRECT_BANK'
      AND act.transaction_type IN ('DEPOSIT', 'WITHDRAWAL')
      AND act.transaction_date > %s
      AND act.transaction_date <= %s

    UNION ALL

    SELECT
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN st.transaction_type = 'BUY' THEN st.settlement_amount
                WHEN st.transaction_type = 'SELL' THEN -st.settlement_amount
            END,
            st.currency, a.base_currency, st.transaction_date
        ) AS flow
    FROM security_transactions st
    JOIN account_securities ase ON ase.id = st.account_security_id
    JOIN accounts a ON a.id = ase.account_id
    WHERE a.id = %s
      AND a.funding_model = 'DIRECT_BANK'
      AND st.transaction_type IN ('BUY', 'SELL')
      AND st.transaction_date > %s
      AND st.transaction_date <= %s

    UNION ALL

    SELECT
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN tr.from_account_id = %s THEN -tr.amount
                ELSE tr.amount
            END,
            tr.currency, a.base_currency, tr.transfer_date
        ) AS flow
    FROM account_transfers tr
    JOIN accounts a ON a.id = %s
    WHERE (
        tr.from_account_id = %s
        OR tr.to_account_id = %s
    )
      AND tr.transfer_date > %s
      AND tr.transfer_date <= %s
) flows;
"""


def _decimal(value):
    if value is None:
        return None
    return value if isinstance(value, Decimal) else Decimal(str(value))


def _first(fetch_all, sql, params=()):
    rows = fetch_all(sql, params)
    return rows[0] if rows else None


def _percentage(change, base):
    base = _decimal(base)
    if base is None or base <= ZERO:
        return None
    return (_decimal(change) / base) * HUNDRED


def _current_account_value(fetch_all, account, securities, valuation_date):
    """Convert current cash and security values into the account base currency."""

    cash = _decimal(account.get("cash_balance"))
    cash_currency = account.get("currency")
    base_currency = account.get("base_currency")

    if cash is None or not cash_currency or not base_currency:
        return None

    components = [(cash, cash_currency)]

    for security in securities:
        native_value = _decimal(security.get("native_value"))
        currency = security.get("price_currency")

        if native_value is None or not currency:
            return None

        components.append((native_value, currency))

    values_sql = ", ".join(
        ["(%s::numeric, %s::char(3))"] * len(components)
    )
    params = [base_currency, valuation_date]

    for amount, currency in components:
        params.extend((amount, currency))

    row = _first(
        fetch_all,
        f"""
        SELECT COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    component.amount,
                    component.currency,
                    %s::char(3),
                    %s
                )
            ),
            0
        ) AS total_value
        FROM (VALUES {values_sql}) AS component(amount, currency);
        """,
        tuple(params),
    )

    return _decimal(row.get("total_value")) if row else None


def build_live_daily_metrics(
    fetch_all,
    valuation_date,
    portfolio_value_inr,
    accounts,
    securities,
    retirement_accounts,
    portfolio_complete,
):
    """Calculate live daily changes using the historical dashboard definitions."""

    result = {
        "previous_valuation_date": None,
        "portfolio_daily_change": None,
        "portfolio_daily_change_percent": None,
        "retirement_daily_change": None,
        "net_worth_daily_change": None,
        "net_worth_daily_change_percent": None,
        "account_daily_metrics": {},
    }

    previous_row = _first(
        fetch_all,
        PREVIOUS_MARKET_DATE_SQL,
        (valuation_date, valuation_date),
    )
    previous_date = (
        previous_row.get("previous_valuation_date")
        if previous_row else None
    )

    if previous_date is None:
        fallback = _first(
            fetch_all,
            FALLBACK_PREVIOUS_DATE_SQL,
            (valuation_date,) * 4,
        )
        previous_date = (
            fallback.get("previous_valuation_date")
            if fallback else None
        )

    result["previous_valuation_date"] = previous_date

    if previous_date is None:
        return result

    previous_portfolio_value = None

    if portfolio_complete and portfolio_value_inr is not None:
        previous_row = _first(
            fetch_all,
            """
            SELECT total_value
            FROM public.get_total_portfolio_valuation_as_of_date(%s);
            """,
            (previous_date,),
        )
        previous_portfolio_value = _decimal(
            previous_row.get("total_value") if previous_row else ZERO
        )

        flow_row = _first(
            fetch_all,
            PORTFOLIO_EXTERNAL_FLOWS_SQL,
            (
                previous_date,
                valuation_date,
                previous_date,
                valuation_date,
            ),
        )
        external_flows = _decimal(
            flow_row.get("net_external_flows") if flow_row else ZERO
        )

        portfolio_change = (
            _decimal(portfolio_value_inr)
            - previous_portfolio_value
            - external_flows
        )
        result["portfolio_daily_change"] = portfolio_change
        result["portfolio_daily_change_percent"] = _percentage(
            portfolio_change,
            previous_portfolio_value,
        )

    previous_retirement_value = ZERO
    current_retirement_value = ZERO

    for retirement in retirement_accounts:
        current_value = _decimal(retirement.get("inr_value"))
        if current_value is None:
            current_retirement_value = None
            break
        current_retirement_value += current_value

    if current_retirement_value is not None:
        previous_retirement_value = ZERO

        for retirement in retirement_accounts:
            row = _first(
                fetch_all,
                """
                SELECT
                    s.balance,
                    COALESCE(s.currency, a.base_currency) AS currency
                FROM accounts a
                LEFT JOIN LATERAL (
                    SELECT balance, currency
                    FROM account_balance_snapshots
                    WHERE account_id = a.id
                      AND balance_date <= %s
                    ORDER BY balance_date DESC, created_at DESC
                    LIMIT 1
                ) s ON TRUE
                WHERE a.id = %s
                  AND a.account_role = 'BALANCE_ONLY'
                  AND a.is_active = TRUE;
                """,
                (previous_date, retirement["account_id"]),
            )

            if not row or row.get("balance") is None:
                current_retirement_value = None
                break

            converted_row = _first(
                fetch_all,
                """
                SELECT public.convert_currency_amount_as_of_date(
                    %s, %s, 'INR'::CHAR(3), %s
                ) AS value_inr;
                """,
                (row["balance"], row["currency"], previous_date),
            )
            converted = (
                _decimal(converted_row.get("value_inr"))
                if converted_row else None
            )

            if converted is None:
                current_retirement_value = None
                break

            previous_retirement_value += converted

    if current_retirement_value is not None:
        retirement_change = (
            current_retirement_value - previous_retirement_value
        )
        result["retirement_daily_change"] = retirement_change

        if result["portfolio_daily_change"] is not None:
            net_change = (
                result["portfolio_daily_change"] + retirement_change
            )
            previous_net_worth = (
                previous_portfolio_value + previous_retirement_value
            )
            result["net_worth_daily_change"] = net_change
            result["net_worth_daily_change_percent"] = _percentage(
                net_change,
                previous_net_worth,
            )

    securities_by_account = {}
    for security in securities:
        securities_by_account.setdefault(
            security["account_id"], []
        ).append(security)

    for account in accounts:
        account_id = account["account_id"]

        if account.get("account_role") == "BALANCE_ONLY":
            retirement = next(
                (
                    item for item in retirement_accounts
                    if item["account_id"] == account_id
                ),
                None,
            )
            if not retirement or retirement.get("inr_value") is None:
                continue

            previous_row = _first(
                fetch_all,
                """
                SELECT
                    s.balance,
                    COALESCE(s.currency, a.base_currency) AS currency
                FROM accounts a
                LEFT JOIN LATERAL (
                    SELECT balance, currency
                    FROM account_balance_snapshots
                    WHERE account_id = a.id
                      AND balance_date <= %s
                    ORDER BY balance_date DESC, created_at DESC
                    LIMIT 1
                ) s ON TRUE
                WHERE a.id = %s
                  AND a.is_active = TRUE;
                """,
                (previous_date, account_id),
            )

            if not previous_row or previous_row.get("balance") is None:
                continue

            converted_row = _first(
                fetch_all,
                """
                SELECT public.convert_currency_amount_as_of_date(
                    %s, %s, 'INR'::CHAR(3), %s
                ) AS value_inr;
                """,
                (
                    previous_row["balance"],
                    previous_row["currency"],
                    previous_date,
                ),
            )
            previous_value = (
                _decimal(converted_row.get("value_inr"))
                if converted_row else None
            )
            current_value = _decimal(retirement["inr_value"])

        else:
            account_securities = securities_by_account.get(account_id, [])
            current_value = _current_account_value(
                fetch_all,
                account,
                account_securities,
                valuation_date,
            )

            if current_value is None:
                continue

            previous_row = _first(
                fetch_all,
                """
                SELECT total_value
                FROM public.get_account_valuation_as_of_date(%s, %s);
                """,
                (account_id, previous_date),
            )
            previous_value = _decimal(
                previous_row.get("total_value") if previous_row else ZERO
            )

        if previous_value is None:
            continue

        if account.get("account_role") != "BALANCE_ONLY":
            flow_row = _first(
                fetch_all,
                ACCOUNT_DAILY_FLOWS_SQL,
                (
                    account_id,
                    previous_date,
                    valuation_date,
                    account_id,
                    previous_date,
                    valuation_date,
                    account_id,
                    account_id,
                    account_id,
                    account_id,
                    previous_date,
                    valuation_date,
                ),
            )
            net_flows = _decimal(
                flow_row.get("net_flows") if flow_row else ZERO
            )
            daily_change = current_value - previous_value - net_flows
        else:
            daily_change = current_value - previous_value

        result["account_daily_metrics"][account_id] = {
            "daily_change": daily_change,
            "daily_change_percent": _percentage(
                daily_change,
                previous_value,
            ),
        }

    return result
