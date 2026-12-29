-- Migration: 20261229_batch_security_return_summary.sql
--
-- Purpose:
-- Replace repeated per-security XIRR cash-flow extraction with the
-- existing set-based batch function.
--
-- The existing XIRR solver and financial calculation semantics remain
-- unchanged. Only the method of retrieving cash flows is changed.
--
-- The view retains all nonzero portfolio holdings, including securities
-- for which the XIRR is NULL (for example, ESOP grant securities).
--
-- No financial data or transaction rows are modified.

BEGIN;

CREATE OR REPLACE VIEW public.security_return_summary AS
WITH reporting_date AS MATERIALIZED (
    SELECT public.get_current_portfolio_valuation_date() AS valuation_date
),
portfolio_securities AS MATERIALIZED (
    SELECT
        a.id AS account_id,
        a.name AS account_name,
        ase.id AS account_security_id,
        ase.security_id,
        s.name::character varying AS security_name
    FROM public.accounts a
    JOIN public.account_securities ase
        ON ase.account_id = a.id
    JOIN public.securities s
        ON s.id = ase.security_id
    WHERE a.account_role::text = 'PORTFOLIO'::text
),
latest_holdings AS MATERIALIZED (
    SELECT DISTINCT ON (c.account_security_id)
        c.account_security_id,
        c.quantity_held,
        c.cost_basis
    FROM public.account_security_transaction_calculations c
    JOIN portfolio_securities ps
        ON ps.account_security_id = c.account_security_id
    CROSS JOIN reporting_date d
    WHERE c.transaction_date <= d.valuation_date
    ORDER BY
        c.account_security_id,
        c.transaction_date DESC,
        c.transaction_id DESC
),
batch_flows AS MATERIALIZED (
    SELECT
        f.account_security_id,
        f.entry_date,
        f.amount,
        f.reference
    FROM reporting_date d
    CROSS JOIN LATERAL
        public.get_all_security_xirr_cash_flows_as_of_date(
            d.valuation_date
        ) AS f
    JOIN portfolio_securities ps
        ON ps.account_security_id = f.account_security_id
),
batch_xirr AS MATERIALIZED (
    SELECT
        account_security_id,
        public.calculate_security_xirr_from_cash_flows(
            array_agg(entry_date ORDER BY entry_date, reference),
            array_agg(amount ORDER BY entry_date, reference)
        ) * 100::numeric AS security_xirr_percent
    FROM batch_flows
    GROUP BY account_security_id
)
SELECT
    ps.account_id,
    ps.account_name,
    ps.account_security_id,
    ps.security_id,
    ps.security_name,
    d.valuation_date,
    bx.security_xirr_percent
FROM portfolio_securities ps
JOIN latest_holdings h
    ON h.account_security_id = ps.account_security_id
   AND h.quantity_held <> 0::numeric
CROSS JOIN reporting_date d
LEFT JOIN batch_xirr bx
    ON bx.account_security_id = ps.account_security_id;

COMMIT;
