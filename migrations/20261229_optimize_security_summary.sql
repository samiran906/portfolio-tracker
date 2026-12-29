BEGIN;

CREATE OR REPLACE VIEW public.security_summary AS
WITH
reporting_date AS MATERIALIZED (
    SELECT get_current_portfolio_valuation_date() AS valuation_date
),
portfolio_securities AS MATERIALIZED (
    SELECT
        a.id AS account_id,
        a.name AS account_name,
        ase.id AS account_security_id,
        ase.security_id
    FROM accounts a
    JOIN account_securities ase ON ase.account_id = a.id
    WHERE a.account_role::text = 'PORTFOLIO'
),
calculated AS MATERIALIZED (
    SELECT
        c.account_security_id,
        c.transaction_date,
        c.transaction_id,
        c.quantity_held,
        c.cost_basis
    FROM account_security_transaction_calculations c
    JOIN portfolio_securities ps
      ON ps.account_security_id = c.account_security_id
    CROSS JOIN reporting_date d
    WHERE c.transaction_date <= d.valuation_date
),
latest_holdings AS MATERIALIZED (
    SELECT DISTINCT ON (account_security_id)
        account_security_id,
        quantity_held,
        cost_basis
    FROM calculated
    ORDER BY
        account_security_id,
        transaction_date DESC,
        transaction_id DESC
),
portfolio_security_ids AS MATERIALIZED (
    SELECT DISTINCT security_id
    FROM portfolio_securities
),
latest_prices AS MATERIALIZED (
    SELECT
        psi.security_id,
        p.price_date,
        p.close_price
    FROM portfolio_security_ids psi
    CROSS JOIN reporting_date d
    CROSS JOIN LATERAL (
        SELECT sp.price_date, sp.close_price
        FROM security_prices sp
        WHERE sp.security_id = psi.security_id
          AND sp.price_date <= d.valuation_date
        ORDER BY sp.price_date DESC
        LIMIT 1
    ) p
)
SELECT
    ps.account_id,
    ps.account_name,
    lh.account_security_id,
    ps.security_id,
    s.name::character varying AS security_name,
    d.valuation_date,
    lh.quantity_held,
    lh.cost_basis::numeric(20,4) AS cost_value,
    CASE
        WHEN lh.quantity_held <> 0::numeric
        THEN (lh.cost_basis / lh.quantity_held)::numeric(20,4)
        ELSE NULL::numeric
    END AS average_cost,
    lp.price_date,
    lp.close_price::numeric(20,4) AS current_price,
    (lh.quantity_held * lp.close_price)::numeric(20,4) AS current_value,
    (
        (lh.quantity_held * lp.close_price) - lh.cost_basis
    )::numeric(20,4) AS unrealized_pnl,
    CASE
        WHEN lh.cost_basis <> 0::numeric
        THEN (
            ((lh.quantity_held * lp.close_price) - lh.cost_basis)
            / abs(lh.cost_basis) * 100::numeric
        )
        ELSE NULL::numeric
    END AS unrealized_pnl_percent
FROM portfolio_securities ps
JOIN latest_holdings lh
  ON lh.account_security_id = ps.account_security_id
JOIN securities s
  ON s.id = ps.security_id
JOIN latest_prices lp
  ON lp.security_id = ps.security_id
CROSS JOIN reporting_date d
WHERE lh.quantity_held <> 0::numeric;

COMMIT;
