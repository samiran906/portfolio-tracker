-- Optimize security_return_summary by batching latest-holding lookup.
--
-- The previous view selected from security_summary, which invokes
-- get_security_valuation_as_of_date() once per account-security. The
-- dashboard query also reads security_summary directly, causing a second
-- set of valuation calls for the return-summary branch.
--
-- This replacement derives the eligible account-securities directly and
-- materializes their latest transaction-calculated holdings once. The
-- existing security XIRR cash-flow function and solver remain unchanged.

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
)
SELECT
    ps.account_id,
    ps.account_name,
    ps.account_security_id,
    ps.security_id,
    ps.security_name,
    d.valuation_date,
    public.calculate_security_xirr_from_cash_flows(
        cf.entry_dates,
        cf.amounts
    ) * 100::numeric AS security_xirr_percent
FROM portfolio_securities ps
JOIN latest_holdings h
    ON h.account_security_id = ps.account_security_id
   AND h.quantity_held <> 0::numeric
CROSS JOIN reporting_date d
CROSS JOIN LATERAL (
    SELECT
        array_agg(x.entry_date) AS entry_dates,
        array_agg(x.amount) AS amounts
    FROM public.get_security_xirr_cash_flows_as_of_date(
        ps.account_security_id,
        d.valuation_date
    ) AS x
) cf;

COMMIT;
