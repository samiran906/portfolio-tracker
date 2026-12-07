"""Calculations for the portfolio dashboard overview."""

from decimal import Decimal


ZERO = Decimal("0")
HUNDRED = Decimal("100")


def _money(value):
    if value is None:
        return ZERO
    if isinstance(value, Decimal):
        return value
    return Decimal(str(value))


def _percentage(change, base):
    base = _money(base)
    if base <= ZERO:
        return None
    return (_money(change) / base) * HUNDRED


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


INVESTED_CAPITAL_SQL = """
SELECT COALESCE(SUM(flow), 0) AS invested_capital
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
      AND st.transaction_date <= %s
) contributions;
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


RETIREMENT_BALANCE_SQL = """
SELECT COALESCE(SUM(s.balance), 0) AS retirement_balance
FROM accounts a
LEFT JOIN LATERAL (
    SELECT balance
    FROM account_balance_snapshots
    WHERE account_id = a.id
      AND balance_date <= %s
    ORDER BY balance_date DESC
    LIMIT 1
) s ON TRUE
WHERE a.account_role = 'BALANCE_ONLY'
  AND a.is_active = TRUE;
"""


BANK_VALUE_SQL = """
SELECT COALESCE(
    SUM(
        public.convert_currency_amount_as_of_date(
            v.total_value,
            v.currency,
            'INR'::CHAR(3),
            %s
        )
    ),
    0
) AS bank_value
FROM accounts a
CROSS JOIN LATERAL public.get_account_valuation_as_of_date(
    a.id, %s
) v
WHERE a.account_role = 'PORTFOLIO'
  AND a.account_type = 'BANK'
  AND a.is_active = TRUE;
"""


# Kotak Bank is the only bank account included in the Emergency Fund.
# SBI remains included in total bank value, Portfolio Value and Net Worth.
KOTAK_BANK_VALUE_SQL = """
SELECT COALESCE(
    SUM(
        public.convert_currency_amount_as_of_date(
            v.total_value,
            v.currency,
            'INR'::CHAR(3),
            %s
        )
    ),
    0
) AS bank_value
FROM accounts a
CROSS JOIN LATERAL public.get_account_valuation_as_of_date(
    a.id, %s
) v
WHERE a.account_role = 'PORTFOLIO'
  AND a.account_type = 'BANK'
  AND a.is_active = TRUE
  AND a.name = 'Kotak Bank';
"""


DEBT_CLASSIFICATION_SQL = """
SELECT id
FROM classifications
WHERE LOWER(name) = 'debt'
  AND is_active = TRUE
LIMIT 1;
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


def build_dashboard_overview(fetch_one, portfolio, accounts):
    """Build INR overview metrics and add daily changes to account rows."""

    valuation_date = portfolio["valuation_date"]
    portfolio_value = _money(portfolio.get("total_portfolio_value"))

    # Find the preceding available market valuation date.
    previous_row = fetch_one(
        PREVIOUS_MARKET_DATE_SQL,
        (valuation_date, valuation_date),
    )
    previous_date = (
        previous_row.get("previous_valuation_date")
        if previous_row else None
    )

    # If market history cannot provide a preceding date, use the
    # preceding dated financial event as a fallback.
    if previous_date is None:
        fallback = fetch_one(
            FALLBACK_PREVIOUS_DATE_SQL,
            (valuation_date,) * 4,
        )
        previous_date = (
            fallback.get("previous_valuation_date")
            if fallback else None
        )

    invested_row = fetch_one(
        INVESTED_CAPITAL_SQL,
        (valuation_date, valuation_date),
    )
    invested_capital = _money(
        invested_row.get("invested_capital") if invested_row else ZERO
    )

    retirement_row = fetch_one(
        RETIREMENT_BALANCE_SQL,
        (valuation_date,),
    )
    retirement_balance = _money(
        retirement_row.get("retirement_balance")
        if retirement_row else ZERO
    )

    bank_row = fetch_one(
        BANK_VALUE_SQL,
        (valuation_date, valuation_date),
    )
    bank_value = _money(
        bank_row.get("bank_value") if bank_row else ZERO
    )

    kotak_bank_row = fetch_one(
        KOTAK_BANK_VALUE_SQL,
        (valuation_date, valuation_date),
    )
    kotak_bank_value = _money(
        kotak_bank_row.get("bank_value") if kotak_bank_row else ZERO
    )

    debt_row = fetch_one(DEBT_CLASSIFICATION_SQL)
    debt_value = ZERO

    if debt_row and debt_row.get("id") is not None:
        debt_valuation = fetch_one(
            """
            SELECT current_value
            FROM public.get_classification_valuation_as_of_date(
                %s, %s
            );
            """,
            (debt_row["id"], valuation_date),
        )
        if debt_valuation:
            debt_value = _money(debt_valuation.get("current_value"))

    emergency_fund = kotak_bank_value + debt_value

    portfolio_return = portfolio_value - invested_capital
    portfolio_return_percent = _percentage(
        portfolio_return,
        invested_capital,
    )

    previous_portfolio_value = None
    previous_retirement_balance = ZERO
    portfolio_daily_change = None
    retirement_daily_change = None
    net_worth_daily_change = None
    portfolio_daily_change_percent = None
    net_worth_daily_change_percent = None
    previous_net_worth = None

    if previous_date is not None:
        previous_portfolio_row = fetch_one(
            """
            SELECT total_value
            FROM public.get_total_portfolio_valuation_as_of_date(%s);
            """,
            (previous_date,),
        )
        previous_portfolio_value = _money(
            previous_portfolio_row.get("total_value")
            if previous_portfolio_row else ZERO
        )

        flow_row = fetch_one(
            PORTFOLIO_EXTERNAL_FLOWS_SQL,
            (previous_date, valuation_date, previous_date, valuation_date),
        )
        net_external_flows = _money(
            flow_row.get("net_external_flows")
            if flow_row else ZERO
        )

        portfolio_daily_change = (
            portfolio_value
            - previous_portfolio_value
            - net_external_flows
        )

        previous_retirement_row = fetch_one(
            RETIREMENT_BALANCE_SQL,
            (previous_date,),
        )
        previous_retirement_balance = _money(
            previous_retirement_row.get("retirement_balance")
            if previous_retirement_row else ZERO
        )

        retirement_daily_change = (
            retirement_balance - previous_retirement_balance
        )

        previous_net_worth = (
            previous_portfolio_value + previous_retirement_balance
        )
        net_worth_daily_change = (
            portfolio_daily_change + retirement_daily_change
        )

        portfolio_daily_change_percent = _percentage(
            portfolio_daily_change,
            previous_portfolio_value,
        )
        net_worth_daily_change_percent = _percentage(
            net_worth_daily_change,
            previous_net_worth,
        )

    # Add daily performance fields to the existing account rows.
    for account in accounts:
        account_id = account["account_id"]
        current_value = _money(account.get("total_account_value"))

        account["previous_account_value"] = None
        account["daily_change"] = None
        account["daily_change_percent"] = None

        if previous_date is None:
            continue

        if account.get("account_role") == "BALANCE_ONLY":
            previous_balance_row = fetch_one(
                """
                SELECT balance
                FROM account_balance_snapshots
                WHERE account_id = %s
                  AND balance_date <= %s
                ORDER BY balance_date DESC
                LIMIT 1;
                """,
                (account_id, previous_date),
            )
            previous_account_value = _money(
                previous_balance_row.get("balance")
                if previous_balance_row else ZERO
            )
            daily_change = current_value - previous_account_value
        else:
            previous_account_row = fetch_one(
                """
                SELECT total_value
                FROM public.get_account_valuation_as_of_date(
                    %s, %s
                );
                """,
                (account_id, previous_date),
            )
            previous_account_value = _money(
                previous_account_row.get("total_value")
                if previous_account_row else ZERO
            )

            flow_row = fetch_one(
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
            net_flows = _money(
                flow_row.get("net_flows") if flow_row else ZERO
            )

            daily_change = (
                current_value - previous_account_value - net_flows
            )

        account["previous_account_value"] = previous_account_value
        account["daily_change"] = daily_change
        account["daily_change_percent"] = _percentage(
            daily_change,
            previous_account_value,
        )

    net_worth = portfolio_value + retirement_balance
    liquid_balance = net_worth - retirement_balance

    return {
        "currency": "INR",
        "valuation_date": valuation_date,
        "previous_valuation_date": previous_date,
        "invested_capital": invested_capital,
        "portfolio_value": portfolio_value,
        "portfolio_return": portfolio_return,
        "portfolio_return_percent": portfolio_return_percent,
        "portfolio_xirr_percent": portfolio.get("portfolio_xirr_percent"),
        "portfolio_daily_change": portfolio_daily_change,
        "portfolio_daily_change_percent": portfolio_daily_change_percent,
        "retirement_balance": retirement_balance,
        "retirement_daily_change": retirement_daily_change,
        "emergency_fund": emergency_fund,
        "bank_balance": bank_value,
        "debt_investments": debt_value,
        "net_worth": net_worth,
        "liquid_balance": liquid_balance,
        "previous_net_worth": previous_net_worth,
        "daily_change": net_worth_daily_change,
        "daily_change_percent": net_worth_daily_change_percent,
    }
