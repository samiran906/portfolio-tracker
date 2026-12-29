BEGIN;

-- ============================================================
-- Optimize account-level security valuation
--
-- Replace repeated per-account-security holding lookups with
-- one set-based calculation using the recursive transaction view.
--
-- Preserve the existing account_cash CTE verbatim by retrieving
-- the current function definition and replacing only the
-- account_securities_value CTE.
-- ============================================================

DO $migration$
DECLARE
    v_definition TEXT;
    v_with_pos INTEGER;
    v_cash_pos INTEGER;
    v_replacement TEXT;
BEGIN
    SELECT pg_get_functiondef(
        'public.get_account_valuation_as_of_date(bigint,date)'::regprocedure
    )
    INTO v_definition;

    IF v_definition IS NULL THEN
        RAISE EXCEPTION
            'Could not retrieve get_account_valuation_as_of_date definition';
    END IF;

    v_with_pos := strpos(
        v_definition,
        'WITH account_securities_value AS ('
    );

    v_cash_pos := strpos(
        v_definition,
        'account_cash AS ('
    );

    IF v_with_pos = 0 OR v_cash_pos = 0 OR v_cash_pos <= v_with_pos THEN
        RAISE EXCEPTION
            'Unexpected get_account_valuation_as_of_date structure. '
            'Expected account_securities_value followed by account_cash.';
    END IF;

    v_replacement := $replacement$
WITH latest_holdings AS MATERIALIZED (
    SELECT DISTINCT ON (c.account_security_id)
        c.account_security_id,
        c.quantity_held,
        c.cost_basis
    FROM public.account_security_transaction_calculations c
    JOIN public.account_securities filter_ase
        ON filter_ase.id = c.account_security_id
    WHERE filter_ase.account_id = p_account_id
      AND c.transaction_date <= p_valuation_date
    ORDER BY
        c.account_security_id,
        c.transaction_date DESC,
        c.transaction_id DESC
),
account_securities_value AS (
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
    FROM public.account_securities ase
    JOIN public.accounts a
        ON a.id = ase.account_id
    JOIN latest_holdings hv
        ON hv.account_security_id = ase.id
       AND hv.quantity_held <> 0
    JOIN LATERAL public.get_security_price_as_of_date(
        ase.security_id,
        p_valuation_date
    ) pv
        ON pv.security_id = ase.security_id
    WHERE ase.account_id = p_account_id
    GROUP BY ase.account_id
),
$replacement$;

    v_definition :=
        left(v_definition, v_with_pos - 1)
        || v_replacement
        || substring(v_definition FROM v_cash_pos);

    EXECUTE v_definition;

    RAISE NOTICE
        'Optimized get_account_valuation_as_of_date successfully';
END;
$migration$;


-- ============================================================
-- Optimize account_summary
--
-- Calculate latest holdings and security valuations once for
-- the view. Keep account valuation and cash calculation in the
-- existing get_account_valuation_as_of_date function.
-- ============================================================

CREATE OR REPLACE VIEW public.account_summary AS
WITH reporting_date AS MATERIALIZED (
    SELECT public.get_current_portfolio_valuation_date() AS valuation_date
),
latest_holdings AS MATERIALIZED (
    SELECT DISTINCT ON (c.account_security_id)
        c.account_security_id,
        c.quantity_held,
        c.cost_basis
    FROM public.account_security_transaction_calculations c
    CROSS JOIN reporting_date d
    WHERE c.transaction_date <= d.valuation_date
    ORDER BY
        c.account_security_id,
        c.transaction_date DESC,
        c.transaction_id DESC
),
security_valuations AS MATERIALIZED (
    SELECT
        ase.account_id,
        ase.id AS account_security_id,
        h.cost_basis,
        h.quantity_held * p.close_price AS current_value,
        (h.quantity_held * p.close_price) - h.cost_basis AS unrealized_pnl
    FROM public.account_securities ase
    JOIN public.securities s
        ON s.id = ase.security_id
    JOIN latest_holdings h
        ON h.account_security_id = ase.id
    CROSS JOIN reporting_date d
    JOIN LATERAL public.get_security_price_as_of_date(
        ase.security_id,
        d.valuation_date
    ) p
        ON p.security_id = ase.security_id
    WHERE h.quantity_held <> 0
),
security_totals AS (
    SELECT
        account_id,
        SUM(cost_basis) AS total_cost_value,
        SUM(unrealized_pnl) AS total_unrealized_pnl
    FROM security_valuations
    GROUP BY account_id
)
SELECT
    a.id AS account_id,
    a.name AS account_name,
    d.valuation_date,

    COALESCE(st.total_cost_value, 0::numeric)::numeric(20,4)
        AS total_cost_value,

    av.securities_value::numeric(20,4)
        AS total_securities_value,

    av.cash_balance::numeric(20,4)
        AS total_cash,

    av.total_value::numeric(20,4)
        AS total_account_value,

    COALESCE(st.total_unrealized_pnl, 0::numeric)::numeric(20,4)
        AS total_unrealized_pnl,

    CASE
        WHEN COALESCE(st.total_cost_value, 0::numeric) <> 0::numeric
        THEN
            COALESCE(st.total_unrealized_pnl, 0::numeric)
            / abs(COALESCE(st.total_cost_value, 0::numeric))
            * 100::numeric
        ELSE NULL::numeric
    END AS unrealized_pnl_percent,

    av.currency

FROM public.accounts a
CROSS JOIN reporting_date d
CROSS JOIN LATERAL public.get_account_valuation_as_of_date(
    a.id,
    d.valuation_date
) av
LEFT JOIN security_totals st
    ON st.account_id = a.id
WHERE a.account_role::text = 'PORTFOLIO'::text
  AND a.is_active = TRUE;

COMMIT;
