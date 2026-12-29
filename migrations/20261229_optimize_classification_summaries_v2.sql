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
    SELECT DISTINCT ON (sp.security_id)
        sp.security_id,
        sp.close_price,
        sp.currency
    FROM public.security_prices sp
    JOIN classification_security_ids csi
        ON csi.security_id = sp.security_id
    CROSS JOIN reporting_date d
    WHERE sp.price_date <= d.valuation_date
    ORDER BY
        sp.security_id,
        sp.price_date DESC
),
converted_positions AS MATERIALIZED (
    SELECT
        cs.classification_id,
        cs.classification_name,
        public.convert_currency_amount_as_of_date(
            h.cost_basis,
            p.currency,
            'INR'::CHAR(3),
            d.valuation_date
        ) AS cost_value,
        public.convert_currency_amount_as_of_date(
            h.quantity_held * p.close_price,
            p.currency,
            'INR'::CHAR(3),
            d.valuation_date
        ) AS current_value
    FROM classification_securities cs
    JOIN latest_holdings h
        ON h.account_security_id = cs.account_security_id
       AND h.quantity_held <> 0::numeric
    JOIN latest_prices p
        ON p.security_id = cs.security_id
    CROSS JOIN reporting_date d
),
valuation_totals AS MATERIALIZED (
    SELECT
        cp.classification_id,
        cp.classification_name,
        SUM(cp.cost_value)::numeric(20,4) AS cost_value,
        SUM(cp.current_value)::numeric(20,4) AS current_value,
        SUM(cp.current_value - cp.cost_value)::numeric(20,4) AS unrealized_pnl
    FROM converted_positions cp
    GROUP BY cp.classification_id, cp.classification_name
)
SELECT
    lc.id AS classification_id,
    lc.name AS classification_name,
    d.valuation_date,
    COALESCE(v.cost_value, 0::numeric)::numeric(20,4) AS total_cost_value,
    COALESCE(v.current_value, 0::numeric)::numeric(20,4) AS total_securities_value,
    COALESCE(v.unrealized_pnl, 0::numeric)::numeric(20,4) AS total_unrealized_pnl,
    CASE
        WHEN COALESCE(v.cost_value, 0::numeric) <> 0::numeric
            THEN COALESCE(v.unrealized_pnl, 0::numeric)
                 / ABS(COALESCE(v.cost_value, 0::numeric)) * 100::numeric
        ELSE NULL::numeric
    END AS unrealized_pnl_percent,
    'INR'::bpchar AS currency
FROM leaf_classifications lc
CROSS JOIN reporting_date d
LEFT JOIN valuation_totals v
    ON v.classification_id = lc.id;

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
    SELECT DISTINCT ON (sp.security_id)
        sp.security_id,
        sp.close_price,
        sp.currency
    FROM public.security_prices sp
    JOIN classification_security_ids csi
        ON csi.security_id = sp.security_id
    CROSS JOIN reporting_date d
    WHERE sp.price_date <= d.valuation_date
    ORDER BY
        sp.security_id,
        sp.price_date DESC
),
converted_positions AS MATERIALIZED (
    SELECT
        cs.classification_id,
        public.convert_currency_amount_as_of_date(
            h.cost_basis,
            p.currency,
            'INR'::CHAR(3),
            d.valuation_date
        ) AS cost_value,
        public.convert_currency_amount_as_of_date(
            h.quantity_held * p.close_price,
            p.currency,
            'INR'::CHAR(3),
            d.valuation_date
        ) AS current_value
    FROM classification_securities cs
    JOIN latest_holdings h
        ON h.account_security_id = cs.account_security_id
       AND h.quantity_held <> 0::numeric
    JOIN latest_prices p
        ON p.security_id = cs.security_id
    CROSS JOIN reporting_date d
),
valuation_totals AS MATERIALIZED (
    SELECT
        cp.classification_id,
        SUM(cp.current_value)::numeric(20,4) AS current_value
    FROM converted_positions cp
    GROUP BY cp.classification_id
),
transaction_flows AS MATERIALIZED (
    SELECT
        lc.id AS classification_id,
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
        ) AS amount
    FROM public.security_transactions st
    JOIN public.account_securities ase
        ON ase.id = st.account_security_id
    JOIN public.security_classifications sc
        ON sc.security_id = ase.security_id
    JOIN leaf_classifications lc
        ON lc.id = sc.classification_id
    CROSS JOIN reporting_date d
    WHERE st.transaction_date <= d.valuation_date
      AND st.transaction_type IN ('BUY', 'SELL')
),
terminal_flows AS MATERIALIZED (
    SELECT
        lc.id AS classification_id,
        d.valuation_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            COALESCE(v.current_value, 0::numeric),
            'INR'::CHAR(3),
            'INR'::CHAR(3),
            d.valuation_date
        ) AS amount
    FROM leaf_classifications lc
    CROSS JOIN reporting_date d
    LEFT JOIN valuation_totals v
        ON v.classification_id = lc.id
),
all_flows AS MATERIALIZED (
    SELECT classification_id, entry_date, amount
    FROM transaction_flows
    UNION ALL
    SELECT classification_id, entry_date, amount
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
