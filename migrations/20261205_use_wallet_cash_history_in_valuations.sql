BEGIN;

-- Return an account's cash balance in its base currency as of a date.
-- Broker wallet history takes precedence when an entry exists.
-- Otherwise, retain the existing transaction/transfer ledger calculation.

CREATE OR REPLACE FUNCTION public.get_account_cash_balance_as_of_date(
    p_account_id BIGINT,
    p_valuation_date DATE
)
RETURNS NUMERIC
LANGUAGE SQL
STABLE
AS $function$
    WITH account_context AS (
        SELECT
            a.id,
            a.base_currency,
            wh.cash_balance AS wallet_balance,
            wh.currency AS wallet_currency,
            wh.balance_date AS wallet_balance_date
        FROM accounts a
        LEFT JOIN LATERAL public.get_account_wallet_cash_as_of_date(
            a.id, p_valuation_date
        ) wh ON TRUE
        WHERE a.id = p_account_id
    )
    SELECT
        CASE
            WHEN ac.id IN (1, 2)
                 AND ac.wallet_balance_date IS NOT NULL
            THEN
                public.convert_currency_amount_as_of_date(
                    ac.wallet_balance,
                    ac.wallet_currency,
                    ac.base_currency,
                    p_valuation_date
                )
            ELSE
                COALESCE((
                    SELECT SUM(
                        CASE
                            WHEN act.transaction_type IN (
                                'DEPOSIT', 'WITHDRAWAL', 'DIVIDEND'
                            )
                            THEN public.convert_currency_amount_as_of_date(
                                CASE
                                    WHEN act.transaction_type = 'WITHDRAWAL'
                                    THEN -act.amount
                                    ELSE act.amount
                                END,
                                act.currency,
                                ac.base_currency,
                                act.transaction_date
                            )
                            ELSE 0::numeric
                        END
                    )
                    FROM account_cash_transactions act
                    WHERE act.account_id = ac.id
                      AND act.transaction_date <= p_valuation_date
                ), 0)
                - COALESCE((
                    SELECT SUM(
                        public.convert_currency_amount_as_of_date(
                            tr.amount,
                            tr.currency,
                            ac.base_currency,
                            tr.transfer_date
                        )
                    )
                    FROM account_transfers tr
                    WHERE tr.from_account_id = ac.id
                      AND tr.transfer_date <= p_valuation_date
                ), 0)
                + COALESCE((
                    SELECT SUM(
                        public.convert_currency_amount_as_of_date(
                            tr.amount,
                            tr.currency,
                            ac.base_currency,
                            tr.transfer_date
                        )
                    )
                    FROM account_transfers tr
                    WHERE tr.to_account_id = ac.id
                      AND tr.transfer_date <= p_valuation_date
                ), 0)
        END
    FROM account_context ac;
$function$;

GRANT EXECUTE ON FUNCTION
    public.get_account_cash_balance_as_of_date(BIGINT, DATE)
    TO portfolio_api;


-- Account valuation: security valuation logic is unchanged.
-- Cash is now resolved through the shared as-of-date helper.

CREATE OR REPLACE FUNCTION public.get_account_valuation_as_of_date(
    p_account_id BIGINT,
    p_valuation_date DATE
)
RETURNS TABLE (
    account_id BIGINT,
    account_name VARCHAR,
    valuation_date DATE,
    securities_value NUMERIC,
    cash_balance NUMERIC,
    total_value NUMERIC,
    currency CHARACTER
)
LANGUAGE SQL
STABLE
AS $function$
    WITH account_securities_value AS (
        SELECT
            ase.account_id,
            COALESCE(
                SUM(
                    public.convert_currency_amount_as_of_date(
                        hv.quantity_held * pv.close_price,
                        pv.currency,
                        a.base_currency,
                        p_valuation_date
                    )
                ),
                0
            ) AS securities_value
        FROM account_securities ase
        JOIN accounts a
            ON a.id = ase.account_id
        JOIN get_security_holding_as_of_date(
            ase.id, p_valuation_date
        ) hv
            ON hv.account_security_id = ase.id
           AND hv.quantity_held <> 0
        JOIN get_security_price_as_of_date(
            ase.security_id, p_valuation_date
        ) pv
            ON pv.security_id = ase.security_id
        WHERE ase.account_id = p_account_id
        GROUP BY ase.account_id
    ),
    account_cash AS (
        SELECT
            a.id AS account_id,
            a.name AS account_name,
            a.base_currency AS currency,
            public.get_account_cash_balance_as_of_date(
                a.id, p_valuation_date
            ) AS cash_balance
        FROM accounts a
        WHERE a.id = p_account_id
    )
    SELECT
        ac.account_id,
        ac.account_name,
        p_valuation_date,
        COALESCE(asv.securities_value, 0),
        ac.cash_balance,
        COALESCE(asv.securities_value, 0) + ac.cash_balance,
        ac.currency
    FROM account_cash ac
    LEFT JOIN account_securities_value asv
        ON asv.account_id = ac.account_id;
$function$;


-- Total portfolio valuation: security valuation logic is unchanged.
-- Each portfolio account's cash is resolved using the same helper.

CREATE OR REPLACE FUNCTION public.get_total_portfolio_valuation_as_of_date(
    p_valuation_date DATE
)
RETURNS TABLE (
    valuation_date DATE,
    securities_value NUMERIC,
    cash_balance NUMERIC,
    total_value NUMERIC,
    currency CHARACTER
)
LANGUAGE SQL
STABLE
AS $function$
    WITH portfolio_accounts AS (
        SELECT
            id,
            base_currency
        FROM accounts
        WHERE account_role = 'PORTFOLIO'
          AND is_active = TRUE
    ),
    security_values AS (
        SELECT COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    hv.quantity_held * pv.close_price,
                    pv.currency,
                    'INR',
                    p_valuation_date
                )
            ),
            0
        ) AS securities_value
        FROM account_securities ase
        JOIN portfolio_accounts pa
            ON pa.id = ase.account_id
        JOIN get_security_holding_as_of_date(
            ase.id, p_valuation_date
        ) hv
            ON hv.account_security_id = ase.id
           AND hv.quantity_held <> 0
        JOIN get_security_price_as_of_date(
            ase.security_id, p_valuation_date
        ) pv
            ON pv.security_id = ase.security_id
    ),
    cash_per_account AS (
        SELECT
            pa.id AS account_id,
            pa.base_currency,
            public.get_account_cash_balance_as_of_date(
                pa.id, p_valuation_date
            ) AS cash_balance
        FROM portfolio_accounts pa
    ),
    cash_values AS (
        SELECT COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    cpa.cash_balance,
                    cpa.base_currency,
                    'INR',
                    p_valuation_date
                )
            ),
            0
        ) AS cash_balance
        FROM cash_per_account cpa
    )
    SELECT
        p_valuation_date,
        sv.securities_value,
        cv.cash_balance,
        sv.securities_value + cv.cash_balance,
        'INR'::CHAR(3)
    FROM security_values sv
    CROSS JOIN cash_values cv;
$function$;

COMMIT;
