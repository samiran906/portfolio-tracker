-- Migration: 20261229_optimize_live_xirr_valuation.sql
--
-- Purpose:
-- 1. Replace repeated per-security holding lookups in total portfolio
--    valuation with one set-based latest-holdings calculation.
-- 2. Add a batched security XIRR cash-flow function. This returns the
--    same per-security cash-flow rows as the existing single-security
--    function, but calculates terminal valuations set-wise.
--
-- Existing cash-balance calculation and XIRR semantics are preserved.
-- No financial data is modified by this migration.

BEGIN;

-- ---------------------------------------------------------------------
-- 1. Set-based total portfolio valuation
-- ---------------------------------------------------------------------

CREATE OR REPLACE FUNCTION public.get_total_portfolio_valuation_as_of_date(
    p_valuation_date date
)
RETURNS TABLE(
    valuation_date date,
    securities_value numeric,
    cash_balance numeric,
    total_value numeric,
    currency character
)
LANGUAGE sql
STABLE
AS $function$
    WITH portfolio_accounts AS MATERIALIZED (
        SELECT id, base_currency
        FROM public.accounts
        WHERE account_role = 'PORTFOLIO'
          AND is_active = TRUE
    ),

    -- Evaluate the recursive holdings view once for all portfolio
    -- account-securities, rather than once per account-security.
    all_holdings AS MATERIALIZED (
        SELECT
            c.account_security_id,
            c.transaction_date,
            c.transaction_id,
            c.quantity_held
        FROM public.account_security_transaction_calculations c
        JOIN public.account_securities ase
          ON ase.id = c.account_security_id
        JOIN portfolio_accounts pa
          ON pa.id = ase.account_id
        WHERE c.transaction_date <= p_valuation_date
    ),

    latest_holdings AS MATERIALIZED (
        SELECT DISTINCT ON (account_security_id)
            account_security_id,
            quantity_held
        FROM all_holdings
        ORDER BY
            account_security_id,
            transaction_date DESC,
            transaction_id DESC
    ),

    security_values AS (
        SELECT COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    h.quantity_held * pv.close_price,
                    pv.currency,
                    'INR',
                    p_valuation_date
                )
            ),
            0
        ) AS securities_value
        FROM latest_holdings h
        JOIN public.account_securities ase
          ON ase.id = h.account_security_id
        JOIN LATERAL public.get_security_price_as_of_date(
            ase.security_id,
            p_valuation_date
        ) pv
          ON pv.security_id = ase.security_id
        WHERE h.quantity_held <> 0
    ),

    -- Keep the existing cash-balance logic unchanged.
    cash_per_account AS (
        SELECT
            pa.id AS account_id,
            pa.base_currency,
            CASE
                WHEN EXISTS (
                    SELECT 1
                    FROM public.accounts AS bank_account
                    WHERE bank_account.id = pa.id
                      AND bank_account.account_type = 'BANK'
                ) THEN
                    COALESCE(
                        (
                            SELECT b.cash_balance
                            FROM public.get_account_bank_balance_as_of_date(
                                pa.id, p_valuation_date
                            ) AS b
                        ),
                        0::numeric
                    )

                WHEN pa.id IN (1, 2) THEN
                    COALESCE(
                        (
                            SELECT
                                public.convert_currency_amount_as_of_date(
                                    w.cash_balance,
                                    w.currency,
                                    pa.base_currency,
                                    p_valuation_date
                                )
                            FROM public.get_account_wallet_cash_as_of_date(
                                pa.id, p_valuation_date
                            ) w
                        ),
                        (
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
                                        pa.base_currency,
                                        act.transaction_date
                                    )
                                    ELSE 0::numeric
                                END
                            )
                            FROM public.account_cash_transactions act
                            WHERE act.account_id = pa.id
                              AND act.transaction_date <= p_valuation_date
                        )
                        - COALESCE((
                            SELECT SUM(
                                public.convert_currency_amount_as_of_date(
                                    tr.amount,
                                    tr.currency,
                                    pa.base_currency,
                                    tr.transfer_date
                                )
                            )
                            FROM public.account_transfers tr
                            WHERE tr.from_account_id = pa.id
                              AND tr.transfer_date <= p_valuation_date
                        ), 0)
                        + COALESCE((
                            SELECT SUM(
                                public.convert_currency_amount_as_of_date(
                                    tr.amount,
                                    tr.currency,
                                    pa.base_currency,
                                    tr.transfer_date
                                )
                            )
                            FROM public.account_transfers tr
                            WHERE tr.to_account_id = pa.id
                              AND tr.transfer_date <= p_valuation_date
                        ), 0)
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
                                    pa.base_currency,
                                    act.transaction_date
                                )
                                ELSE 0::numeric
                            END
                        )
                        FROM public.account_cash_transactions act
                        WHERE act.account_id = pa.id
                          AND act.transaction_date <= p_valuation_date
                    ), 0)
                    - COALESCE((
                        SELECT SUM(
                            public.convert_currency_amount_as_of_date(
                                tr.amount,
                                tr.currency,
                                pa.base_currency,
                                tr.transfer_date
                            )
                        )
                        FROM public.account_transfers tr
                        WHERE tr.from_account_id = pa.id
                          AND tr.transfer_date <= p_valuation_date
                    ), 0)
                    + COALESCE((
                        SELECT SUM(
                            public.convert_currency_amount_as_of_date(
                                tr.amount,
                                tr.currency,
                                pa.base_currency,
                                tr.transfer_date
                            )
                        )
                        FROM public.account_transfers tr
                        WHERE tr.to_account_id = pa.id
                          AND tr.transfer_date <= p_valuation_date
                    ), 0)
            END AS cash_balance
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

COMMENT ON FUNCTION
    public.get_total_portfolio_valuation_as_of_date(date)
IS
    'Set-based portfolio valuation. Calculates latest holdings once across portfolio account-securities; preserves existing cash-balance logic.';


-- ---------------------------------------------------------------------
-- 2. Batched security XIRR cash flows
-- ---------------------------------------------------------------------
--
-- This function returns the per-security cash-flow rows for all
-- account-securities in one call. The existing
-- get_security_xirr_cash_flows_as_of_date(bigint,date) remains unchanged.
--
-- The caller can group rows by account_security_id and pass each
-- security's ordered dates and amounts to the existing XIRR solver.

CREATE OR REPLACE FUNCTION
    public.get_all_security_xirr_cash_flows_as_of_date(
        p_valuation_date date
    )
RETURNS TABLE(
    account_security_id bigint,
    entry_date date,
    amount numeric,
    entry_type character varying,
    origin character varying,
    reference character varying,
    description text,
    currency character
)
LANGUAGE sql
STABLE
AS $function$
    WITH esop_account_securities AS MATERIALIZED (
        SELECT DISTINCT st.account_security_id
        FROM public.security_transactions st
        WHERE st.transaction_type = 'ESOP_GRANT'
          AND st.transaction_date <= p_valuation_date
    ),

    -- Calculate the recursive transaction history once.
    all_holdings AS MATERIALIZED (
        SELECT
            c.account_security_id,
            c.transaction_date,
            c.transaction_id,
            c.quantity_held,
            c.cost_basis
        FROM public.account_security_transaction_calculations c
        WHERE c.transaction_date <= p_valuation_date
    ),

    latest_holdings AS MATERIALIZED (
        SELECT DISTINCT ON (account_security_id)
            account_security_id,
            quantity_held,
            cost_basis
        FROM all_holdings
        ORDER BY
            account_security_id,
            transaction_date DESC,
            transaction_id DESC
    ),

    transaction_flows AS (
        -- BUY and SELL cash flows.
        SELECT
            st.account_security_id,
            st.transaction_date AS entry_date,
            CASE
                WHEN st.transaction_type = 'BUY'
                    THEN -st.settlement_amount
                WHEN st.transaction_type = 'SELL'
                    THEN st.settlement_amount
            END AS amount,
            'INVESTMENT'::varchar(30) AS entry_type,
            'GENERATED'::varchar(20) AS origin,
            ('SECURITY_TXN-' || st.id)::varchar(200) AS reference,
            (
                st.transaction_type || ' transaction for ' || s.name
            )::text AS description,
            st.currency
        FROM public.security_transactions st
        JOIN public.account_securities ase
          ON ase.id = st.account_security_id
        JOIN public.securities s
          ON s.id = ase.security_id
        WHERE st.transaction_date <= p_valuation_date
          AND st.transaction_type IN ('BUY', 'SELL')
          AND NOT EXISTS (
              SELECT 1
              FROM esop_account_securities es
              WHERE es.account_security_id = st.account_security_id
          )

        UNION ALL

        -- Demerger cost-allocation flows.
        SELECT
            st.account_security_id,
            da.transaction_date AS entry_date,
            CASE
                WHEN st.transaction_type = 'DEMERGER_OUT'
                    THEN da.allocated_cost_basis
                WHEN st.transaction_type = 'DEMERGER_IN'
                    THEN -da.allocated_cost_basis
            END AS amount,
            'INVESTMENT'::varchar(30) AS entry_type,
            'GENERATED'::varchar(20) AS origin,
            (
                'DEMERGER-' || da.id ||
                CASE
                    WHEN st.transaction_type = 'DEMERGER_OUT'
                        THEN '-PARENT'
                    ELSE '-RESULTING'
                END
            )::varchar(200) AS reference,
            CASE
                WHEN st.transaction_type = 'DEMERGER_OUT'
                    THEN (
                        'Demerger cost allocation retained by ' || s.name
                    )::text
                ELSE (
                    'Demerger cost allocation received by ' || s.name
                )::text
            END AS description,
            st.currency
        FROM public.security_transactions st
        JOIN public.security_demerger_actions da
          ON da.id = st.demerger_action_id
        JOIN public.account_securities ase
          ON ase.id = st.account_security_id
        JOIN public.securities s
          ON s.id = ase.security_id
        WHERE da.transaction_date <= p_valuation_date
          AND st.transaction_type IN ('DEMERGER_OUT', 'DEMERGER_IN')
          AND NOT EXISTS (
              SELECT 1
              FROM esop_account_securities es
              WHERE es.account_security_id = st.account_security_id
          )
    ),

    valuation_flows AS (
        -- Terminal valuation for each nonzero holding. This replaces
        -- 88 repeated calls to get_security_valuation_as_of_date().
        SELECT
            h.account_security_id,
            p_valuation_date AS entry_date,
            h.quantity_held * p.close_price AS amount,
            'VALUATION'::varchar(30) AS entry_type,
            'GENERATED'::varchar(20) AS origin,
            ('VALUATION-' || p_valuation_date)::varchar(200) AS reference,
            (
                'Market value of ' || s.name ||
                ' as of ' || p_valuation_date
            )::text AS description,
            s.currency
        FROM latest_holdings h
        JOIN public.account_securities ase
          ON ase.id = h.account_security_id
        JOIN public.securities s
          ON s.id = ase.security_id
        JOIN LATERAL public.get_security_price_as_of_date(
            ase.security_id,
            p_valuation_date
        ) p
          ON p.security_id = ase.security_id
        WHERE h.quantity_held <> 0
          AND NOT EXISTS (
              SELECT 1
              FROM esop_account_securities es
              WHERE es.account_security_id = h.account_security_id
          )
    )

    SELECT
        tf.account_security_id,
        tf.entry_date,
        tf.amount,
        tf.entry_type,
        tf.origin,
        tf.reference,
        tf.description,
        tf.currency
    FROM transaction_flows tf

    UNION ALL

    SELECT
        vf.account_security_id,
        vf.entry_date,
        vf.amount,
        vf.entry_type,
        vf.origin,
        vf.reference,
        vf.description,
        vf.currency
    FROM valuation_flows vf;
$function$;

COMMENT ON FUNCTION
    public.get_all_security_xirr_cash_flows_as_of_date(date)
IS
    'Batched security XIRR cash flows for all account-securities. Preserves BUY/SELL, demerger, ESOP exclusion and terminal valuation semantics.';

COMMIT;
