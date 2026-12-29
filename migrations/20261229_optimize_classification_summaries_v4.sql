-- Classification summary V4:
-- Resolve FX rates once per distinct latest-price currency instead of
-- performing two FX lookups per position.
--
-- Preserves:
--   * V3 latest-price backward index lookup.
--   * Existing classification and holdings selection.
--   * Existing valuation aggregation and rounding.
--   * Existing NULL amount behaviour.
--   * Existing missing-FX-rate exception behaviour via fallback.
--   * Original eight output columns and types.
--
-- No transaction or financial data is modified.

BEGIN;

CREATE OR REPLACE VIEW public.classification_summary AS
WITH
reporting_date AS MATERIALIZED (
    SELECT public.get_current_portfolio_valuation_date() AS valuation_date
),
leaf_classifications AS MATERIALIZED (
    SELECT c.id, c.name
    FROM public.classifications c
    WHERE c.is_active = TRUE
      AND NOT EXISTS (
          SELECT 1
          FROM public.classifications child
          WHERE child.parent_id = c.id
      )
),
classification_securities AS MATERIALIZED (
    SELECT
        lc.id AS classification_id,
        lc.name AS classification_name,
        sc.security_id,
        ase.id AS account_security_id
    FROM leaf_classifications lc
    JOIN public.security_classifications sc
      ON sc.classification_id = lc.id
    JOIN public.account_securities ase
      ON ase.security_id = sc.security_id
),
classification_account_securities AS MATERIALIZED (
    SELECT DISTINCT account_security_id
    FROM classification_securities
),
latest_holdings AS MATERIALIZED (
    SELECT DISTINCT ON (h.account_security_id)
        h.account_security_id,
        h.quantity_held,
        h.cost_basis
    FROM public.account_security_transaction_calculations h
    JOIN classification_account_securities cas
      ON cas.account_security_id = h.account_security_id
    CROSS JOIN reporting_date d
    WHERE h.transaction_date <= d.valuation_date
    ORDER BY
        h.account_security_id,
        h.transaction_date DESC,
        h.transaction_id DESC
),
classification_security_ids AS MATERIALIZED (
    SELECT DISTINCT security_id
    FROM classification_securities
),
latest_prices AS MATERIALIZED (
    SELECT
        csi.security_id,
        p.close_price,
        p.currency,
        p.price_date
    FROM classification_security_ids csi
    CROSS JOIN reporting_date d
    CROSS JOIN LATERAL (
        SELECT
            sp.close_price,
            sp.currency,
            sp.price_date
        FROM public.security_prices sp
        WHERE sp.security_id = csi.security_id
          AND sp.price_date <= d.valuation_date
        ORDER BY sp.price_date DESC
        LIMIT 1
    ) p
),
distinct_price_currencies AS MATERIALIZED (
    SELECT DISTINCT currency
    FROM latest_prices
),
currency_rates AS MATERIALIZED (
    SELECT
        pc.currency,
        public.get_fx_rate_as_of_date(
            pc.currency,
            'INR'::character(3),
            d.valuation_date
        ) AS fx_rate
    FROM distinct_price_currencies pc
    CROSS JOIN reporting_date d
),
converted_positions AS MATERIALIZED (
    SELECT
        cs.classification_id,
        cs.classification_name,

        CASE
            WHEN h.cost_basis IS NULL THEN NULL
            WHEN cr.fx_rate IS NULL THEN
                public.convert_currency_amount_as_of_date(
                    h.cost_basis,
                    p.currency,
                    'INR'::character(3),
                    d.valuation_date
                )
            ELSE h.cost_basis * cr.fx_rate
        END AS cost_value,

        CASE
            WHEN h.quantity_held * p.close_price IS NULL THEN NULL
            WHEN cr.fx_rate IS NULL THEN
                public.convert_currency_amount_as_of_date(
                    h.quantity_held * p.close_price,
                    p.currency,
                    'INR'::character(3),
                    d.valuation_date
                )
            ELSE (h.quantity_held * p.close_price) * cr.fx_rate
        END AS current_value

    FROM classification_securities cs
    JOIN latest_holdings h
      ON h.account_security_id = cs.account_security_id
     AND h.quantity_held <> 0::numeric
    JOIN latest_prices p
      ON p.security_id = cs.security_id
    JOIN currency_rates cr
      ON cr.currency = p.currency
    CROSS JOIN reporting_date d
),
valuation_totals AS MATERIALIZED (
    SELECT
        classification_id,
        classification_name,
        sum(cost_value)::numeric(20,4) AS cost_value,
        sum(current_value)::numeric(20,4) AS current_value,
        sum(current_value - cost_value)::numeric(20,4) AS unrealized_pnl
    FROM converted_positions
    GROUP BY classification_id, classification_name
)
SELECT
    lc.id AS classification_id,
    lc.name AS classification_name,
    d.valuation_date,
    COALESCE(v.cost_value, 0::numeric)::numeric(20,4)
        AS total_cost_value,
    COALESCE(v.current_value, 0::numeric)::numeric(20,4)
        AS total_securities_value,
    COALESCE(v.unrealized_pnl, 0::numeric)::numeric(20,4)
        AS total_unrealized_pnl,
    CASE
        WHEN COALESCE(v.cost_value, 0::numeric) <> 0::numeric
        THEN COALESCE(v.unrealized_pnl, 0::numeric)
             / abs(COALESCE(v.cost_value, 0::numeric)) * 100::numeric
        ELSE NULL::numeric
    END AS unrealized_pnl_percent,
    'INR'::bpchar AS currency
FROM leaf_classifications lc
CROSS JOIN reporting_date d
LEFT JOIN valuation_totals v
  ON v.classification_id = lc.id;

COMMIT;
