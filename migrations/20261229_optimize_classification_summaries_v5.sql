BEGIN;

CREATE OR REPLACE VIEW public.classification_return_summary AS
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
        p.currency
    FROM classification_security_ids csi
    CROSS JOIN reporting_date d
    CROSS JOIN LATERAL (
        SELECT
            sp.close_price,
            sp.currency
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
price_currency_rates AS MATERIALIZED (
    SELECT
        pc.currency,
        public.get_fx_rate_as_of_date(
            pc.currency,
            'INR',
            d.valuation_date
        ) AS fx_rate
    FROM distinct_price_currencies pc
    CROSS JOIN reporting_date d
),
converted_positions AS MATERIALIZED (
    SELECT
        cs.classification_id,
        CASE
            WHEN h.cost_basis IS NULL THEN NULL::numeric
            WHEN pcr.fx_rate IS NULL THEN
                public.convert_currency_amount_as_of_date(
                    h.cost_basis,
                    p.currency,
                    'INR',
                    d.valuation_date
                )
            ELSE h.cost_basis * pcr.fx_rate
        END AS cost_value,
        CASE
            WHEN h.quantity_held * p.close_price IS NULL
                THEN NULL::numeric
            WHEN pcr.fx_rate IS NULL THEN
                public.convert_currency_amount_as_of_date(
                    h.quantity_held * p.close_price,
                    p.currency,
                    'INR',
                    d.valuation_date
                )
            ELSE (h.quantity_held * p.close_price) * pcr.fx_rate
        END AS current_value
    FROM classification_securities cs
    JOIN latest_holdings h
      ON h.account_security_id = cs.account_security_id
     AND h.quantity_held <> 0
    JOIN latest_prices p
      ON p.security_id = cs.security_id
    JOIN price_currency_rates pcr
      ON pcr.currency = p.currency
    CROSS JOIN reporting_date d
),
valuation_totals AS MATERIALIZED (
    SELECT
        classification_id,
        SUM(current_value)::numeric(20,4) AS current_value
    FROM converted_positions
    GROUP BY classification_id
),
transaction_base AS MATERIALIZED (
    SELECT
        lc.id AS classification_id,
        st.transaction_date AS entry_date,
        st.currency,
        CASE
            WHEN st.transaction_type::text = 'BUY'
                THEN -st.settlement_amount
            WHEN st.transaction_type::text = 'SELL'
                THEN st.settlement_amount
            ELSE NULL::numeric
        END AS amount_raw
    FROM public.security_transactions st
    JOIN public.account_securities ase
      ON ase.id = st.account_security_id
    JOIN public.security_classifications sc
      ON sc.security_id = ase.security_id
    JOIN leaf_classifications lc
      ON lc.id = sc.classification_id
    CROSS JOIN reporting_date d
    WHERE st.transaction_date <= d.valuation_date
      AND st.transaction_type::text IN ('BUY', 'SELL')
),
distinct_transaction_fx AS MATERIALIZED (
    SELECT DISTINCT
        currency,
        entry_date
    FROM transaction_base
    WHERE amount_raw IS NOT NULL
),
transaction_fx_rates AS MATERIALIZED (
    SELECT
        fx.currency,
        fx.entry_date,
        public.get_fx_rate_as_of_date(
            fx.currency,
            'INR',
            fx.entry_date
        ) AS fx_rate
    FROM distinct_transaction_fx fx
),
transaction_flows AS MATERIALIZED (
    SELECT
        b.classification_id,
        b.entry_date,
        CASE
            WHEN b.amount_raw IS NULL THEN NULL::numeric
            WHEN r.fx_rate IS NULL THEN
                public.convert_currency_amount_as_of_date(
                    b.amount_raw,
                    b.currency,
                    'INR',
                    b.entry_date
                )
            ELSE b.amount_raw * r.fx_rate
        END AS amount
    FROM transaction_base b
    LEFT JOIN transaction_fx_rates r
      ON r.currency = b.currency
     AND r.entry_date = b.entry_date
),
terminal_flows AS MATERIALIZED (
    SELECT
        lc.id AS classification_id,
        d.valuation_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            COALESCE(v.current_value, 0),
            'INR',
            'INR',
            d.valuation_date
        ) AS amount
    FROM leaf_classifications lc
    CROSS JOIN reporting_date d
    LEFT JOIN valuation_totals v
      ON v.classification_id = lc.id
),
all_flows AS MATERIALIZED (
    SELECT
        classification_id,
        entry_date,
        amount
    FROM transaction_flows

    UNION ALL

    SELECT
        classification_id,
        entry_date,
        amount
    FROM terminal_flows
),
classification_cash_flows AS (
    SELECT
        lc.id AS classification_id,
        array_agg(f.entry_date) AS entry_dates,
        array_agg(f.amount) AS amounts
    FROM leaf_classifications lc
    LEFT JOIN all_flows f
      ON f.classification_id = lc.id
    GROUP BY lc.id
)
SELECT
    lc.id AS classification_id,
    lc.name AS classification_name,
    d.valuation_date,
    public.calculate_xirr_from_cash_flows(
        cf.entry_dates,
        cf.amounts
    ) * 100::numeric AS classification_xirr_percent
FROM leaf_classifications lc
CROSS JOIN reporting_date d
JOIN classification_cash_flows cf
  ON cf.classification_id = lc.id;

COMMIT;
