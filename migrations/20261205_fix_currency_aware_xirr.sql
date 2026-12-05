BEGIN;

-- ============================================================
-- 1. Account XIRR cash flows: normalise all amounts to INR.
--    Historical cash flows use the transaction-date FX rate.
--    Terminal valuation uses the valuation-date FX rate.
-- ============================================================

CREATE OR REPLACE FUNCTION public.get_account_xirr_cash_flows_as_of_date(
    p_account_id BIGINT,
    p_valuation_date DATE
)
RETURNS TABLE(
    account_id BIGINT,
    entry_date DATE,
    amount NUMERIC,
    entry_type VARCHAR,
    origin VARCHAR,
    reference VARCHAR,
    description TEXT,
    currency CHAR(3)
)
LANGUAGE SQL
AS $function$
    SELECT
        act.account_id,
        act.transaction_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN act.transaction_type = 'DEPOSIT'
                    THEN -act.amount
                WHEN act.transaction_type = 'WITHDRAWAL'
                    THEN act.amount
                WHEN act.transaction_type = 'DIVIDEND'
                    THEN act.amount
            END,
            act.currency,
            'INR'::CHAR(3),
            act.transaction_date
        ) AS amount,
        CASE
            WHEN act.transaction_type = 'DIVIDEND'
                THEN 'DIVIDEND'
            ELSE 'INVESTMENT'
        END::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('CASH_TXN-' || act.id)::VARCHAR(200) AS reference,
        (
            act.transaction_type || ' for ' || a.name
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM account_cash_transactions act
    JOIN accounts a
        ON a.id = act.account_id
    WHERE act.account_id = p_account_id
      AND act.transaction_date <= p_valuation_date

    UNION ALL

    SELECT
        av.account_id,
        av.valuation_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            av.total_value,
            av.currency,
            'INR'::CHAR(3),
            av.valuation_date
        ) AS amount,
        'VALUATION'::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('ACCOUNT-VALUATION-' || av.valuation_date)::VARCHAR(200)
            AS reference,
        (
            'Account market value of ' ||
            av.account_name ||
            ' as of ' ||
            av.valuation_date
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM get_account_valuation_as_of_date(
        p_account_id,
        p_valuation_date
    ) av;
$function$;


-- ============================================================
-- 2. Classification valuation: convert every holding to INR
--    before aggregating across securities and accounts.
-- ============================================================

CREATE OR REPLACE FUNCTION public.get_classification_valuation_as_of_date(
    p_classification_id BIGINT,
    p_valuation_date DATE
)
RETURNS TABLE(
    classification_id BIGINT,
    classification_name VARCHAR,
    valuation_date DATE,
    cost_value NUMERIC,
    current_value NUMERIC,
    unrealized_pnl NUMERIC,
    currency CHAR(3)
)
LANGUAGE SQL
AS $function$
    SELECT
        c.id AS classification_id,
        c.name AS classification_name,
        p_valuation_date AS valuation_date,

        COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    h.cost_basis,
                    p.currency,
                    'INR'::CHAR(3),
                    p_valuation_date
                )
            ),
            0
        )::NUMERIC(20,4) AS cost_value,

        COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    h.quantity_held * p.close_price,
                    p.currency,
                    'INR'::CHAR(3),
                    p_valuation_date
                )
            ),
            0
        )::NUMERIC(20,4) AS current_value,

        COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    h.quantity_held * p.close_price,
                    p.currency,
                    'INR'::CHAR(3),
                    p_valuation_date
                )
                -
                public.convert_currency_amount_as_of_date(
                    h.cost_basis,
                    p.currency,
                    'INR'::CHAR(3),
                    p_valuation_date
                )
            ),
            0
        )::NUMERIC(20,4) AS unrealized_pnl,

        'INR'::CHAR(3) AS currency

    FROM classifications c
    JOIN security_classifications sc
        ON sc.classification_id = c.id
    JOIN account_securities ase
        ON ase.security_id = sc.security_id
    JOIN get_security_holding_as_of_date(
        ase.id,
        p_valuation_date
    ) h
        ON h.account_security_id = ase.id
       AND h.quantity_held <> 0
    JOIN get_security_price_as_of_date(
        ase.security_id,
        p_valuation_date
    ) p
        ON p.security_id = ase.security_id
    WHERE c.id = p_classification_id
      AND NOT EXISTS (
          SELECT 1
          FROM classifications child
          WHERE child.parent_id = c.id
      )
    GROUP BY c.id, c.name;
$function$;


-- ============================================================
-- 3. Classification XIRR cash flows: normalise transaction
--    flows and terminal classification value to INR.
-- ============================================================

CREATE OR REPLACE FUNCTION public.get_classification_xirr_cash_flows_as_of_date(
    p_classification_id BIGINT,
    p_valuation_date DATE
)
RETURNS TABLE(
    entry_date DATE,
    amount NUMERIC,
    entry_type VARCHAR,
    origin VARCHAR,
    reference VARCHAR,
    description TEXT,
    currency CHAR(3)
)
LANGUAGE SQL
AS $function$
    SELECT
        st.transaction_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN st.transaction_type = 'BUY'
                    THEN -st.settlement_amount
                WHEN st.transaction_type = 'SELL'
                    THEN st.settlement_amount
            END,
            st.currency,
            'INR'::CHAR(3),
            st.transaction_date
        ) AS amount,
        'INVESTMENT'::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('CLASSIFICATION-TXN-' || st.id)::VARCHAR(200) AS reference,
        (
            st.transaction_type || ' transaction for ' ||
            s.name || ' in ' || c.name
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM security_transactions st
    JOIN account_securities ase
        ON ase.id = st.account_security_id
    JOIN securities s
        ON s.id = ase.security_id
    JOIN security_classifications sc
        ON sc.security_id = ase.security_id
    JOIN classifications c
        ON c.id = sc.classification_id
    WHERE c.id = p_classification_id
      AND st.transaction_date <= p_valuation_date
      AND st.transaction_type IN ('BUY', 'SELL')

    UNION ALL

    SELECT
        v.valuation_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            v.current_value,
            v.currency,
            'INR'::CHAR(3),
            v.valuation_date
        ) AS amount,
        'VALUATION'::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('CLASSIFICATION-VALUATION-' ||
         v.valuation_date)::VARCHAR(200) AS reference,
        (
            'Market value of ' ||
            v.classification_name ||
            ' as of ' ||
            v.valuation_date
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM get_classification_valuation_as_of_date(
        p_classification_id,
        p_valuation_date
    ) v;
$function$;


-- ============================================================
-- 4. Total portfolio XIRR cash flows: normalise external
--    account cash flows and terminal portfolio value to INR.
-- ============================================================

CREATE OR REPLACE FUNCTION public.get_total_portfolio_xirr_cash_flows_as_of_date(
    p_valuation_date DATE
)
RETURNS TABLE(
    entry_date DATE,
    amount NUMERIC,
    entry_type VARCHAR,
    origin VARCHAR,
    reference VARCHAR,
    description TEXT,
    currency CHAR(3)
)
LANGUAGE SQL
AS $function$
    SELECT
        act.transaction_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN act.transaction_type = 'DEPOSIT'
                    THEN -act.amount
                WHEN act.transaction_type = 'WITHDRAWAL'
                    THEN act.amount
                WHEN act.transaction_type = 'DIVIDEND'
                    THEN act.amount
            END,
            act.currency,
            'INR'::CHAR(3),
            act.transaction_date
        ) AS amount,
        CASE
            WHEN act.transaction_type = 'DIVIDEND'
                THEN 'DIVIDEND'
            ELSE 'INVESTMENT'
        END::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('PORTFOLIO-CASH-TXN-' || act.id)::VARCHAR(200) AS reference,
        (
            act.transaction_type || ' for ' || a.name
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM account_cash_transactions act
    JOIN accounts a
        ON a.id = act.account_id
    WHERE a.account_role = 'PORTFOLIO'
      AND a.is_active = TRUE
      AND act.transaction_date <= p_valuation_date

    UNION ALL

    SELECT
        v.valuation_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            v.total_value,
            v.currency,
            'INR'::CHAR(3),
            v.valuation_date
        ) AS amount,
        'VALUATION'::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('PORTFOLIO-VALUATION-' || v.valuation_date)::VARCHAR(200)
            AS reference,
        (
            'Total portfolio market value as of ' ||
            v.valuation_date
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM get_total_portfolio_valuation_as_of_date(
        p_valuation_date
    ) v;
$function$;

COMMIT;
