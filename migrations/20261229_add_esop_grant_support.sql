BEGIN;

-- ESOP_GRANT records shares received at zero acquisition cost.
-- It changes holding quantity, but not cost basis or cash flows.
ALTER TABLE public.security_transactions
    DROP CONSTRAINT chk_security_transactions_type,
    DROP CONSTRAINT chk_security_transactions_quantity_by_type,
    DROP CONSTRAINT chk_security_transactions_trade_values,
    DROP CONSTRAINT chk_security_transactions_corporate_action,
    DROP CONSTRAINT chk_security_transactions_demerger_link;

ALTER TABLE public.security_transactions
    ADD CONSTRAINT chk_security_transactions_type
        CHECK (transaction_type IN (
            'BUY', 'SELL', 'BONUS', 'SPLIT',
            'DEMERGER_OUT', 'DEMERGER_IN', 'ESOP_GRANT'
        )),
    ADD CONSTRAINT chk_security_transactions_quantity_by_type
        CHECK (
            (transaction_type IN ('BUY', 'SELL', 'DEMERGER_IN', 'ESOP_GRANT')
                AND quantity IS NOT NULL AND quantity > 0)
            OR (transaction_type IN ('BONUS', 'SPLIT', 'DEMERGER_OUT')
                AND quantity IS NULL)
        ),
    ADD CONSTRAINT chk_security_transactions_trade_values
        CHECK (
            (transaction_type IN ('BUY', 'SELL')
                AND price IS NOT NULL AND settlement_amount IS NOT NULL)
            OR (transaction_type IN (
                'BONUS', 'SPLIT', 'DEMERGER_OUT', 'DEMERGER_IN', 'ESOP_GRANT'
            ) AND price IS NULL AND settlement_amount IS NULL)
        ),
    ADD CONSTRAINT chk_security_transactions_corporate_action
        CHECK (
            (transaction_type IN (
                'BUY', 'SELL', 'DEMERGER_OUT', 'DEMERGER_IN', 'ESOP_GRANT'
            ) AND corporate_action_from IS NULL AND corporate_action_to IS NULL)
            OR (transaction_type IN ('BONUS', 'SPLIT')
                AND corporate_action_from IS NOT NULL
                AND corporate_action_to IS NOT NULL
                AND corporate_action_from > 0
                AND corporate_action_to > 0)
        ),
    ADD CONSTRAINT chk_security_transactions_demerger_link
        CHECK (
            (transaction_type IN ('DEMERGER_OUT', 'DEMERGER_IN')
                AND demerger_action_id IS NOT NULL)
            OR (transaction_type IN (
                'BUY', 'SELL', 'BONUS', 'SPLIT', 'ESOP_GRANT'
            ) AND demerger_action_id IS NULL)
        );

-- Add ESOP_GRANT to the recursive holding calculation.
-- Quantity increases; cost basis remains unchanged.
CREATE OR REPLACE VIEW public.account_security_transaction_calculations AS
WITH RECURSIVE ordered_transactions AS (
    SELECT st.id AS transaction_id, st.account_security_id, st.transaction_date,
           st.transaction_type, st.quantity, st.price, st.settlement_amount,
           st.currency, st.corporate_action_from, st.corporate_action_to,
           st.demerger_action_id, da.allocated_cost_basis AS demerger_cost_basis,
           row_number() OVER (
               PARTITION BY st.account_security_id ORDER BY st.transaction_date, st.id
           ) AS transaction_sequence
    FROM public.security_transactions st
    LEFT JOIN public.security_demerger_actions da ON da.id = st.demerger_action_id
),
calculated AS (
    SELECT ot.transaction_id, ot.account_security_id, ot.transaction_date,
           ot.transaction_type, ot.quantity, ot.price, ot.settlement_amount,
           ot.currency, ot.corporate_action_from, ot.corporate_action_to,
           ot.transaction_sequence,
           CASE
               WHEN ot.transaction_type IN ('BUY','ESOP_GRANT','DEMERGER_IN') THEN ot.quantity
               WHEN ot.transaction_type = 'SELL' THEN -ot.quantity
               WHEN ot.transaction_type IN ('BONUS','SPLIT','DEMERGER_OUT') THEN 0::numeric
               ELSE NULL::numeric
           END AS quantity_change,
           CASE
               WHEN ot.transaction_type = 'BUY' THEN COALESCE(ot.settlement_amount,0::numeric)
               WHEN ot.transaction_type = 'DEMERGER_IN' THEN ot.demerger_cost_basis
               WHEN ot.transaction_type = 'DEMERGER_OUT' THEN -ot.demerger_cost_basis
               WHEN ot.transaction_type IN ('SELL','BONUS','SPLIT','ESOP_GRANT') THEN 0::numeric
               ELSE NULL::numeric
           END AS cost_change,
           CASE
               WHEN ot.transaction_type IN ('BUY','ESOP_GRANT','DEMERGER_IN') THEN ot.quantity
               WHEN ot.transaction_type = 'SELL' THEN -ot.quantity
               WHEN ot.transaction_type IN ('BONUS','SPLIT','DEMERGER_OUT') THEN 0::numeric
               ELSE NULL::numeric
           END AS quantity_held,
           CASE
               WHEN ot.transaction_type = 'BUY' THEN COALESCE(ot.settlement_amount,0::numeric)
               WHEN ot.transaction_type = 'DEMERGER_IN' THEN ot.demerger_cost_basis
               WHEN ot.transaction_type = 'DEMERGER_OUT' THEN -ot.demerger_cost_basis
               WHEN ot.transaction_type IN ('SELL','BONUS','SPLIT','ESOP_GRANT') THEN 0::numeric
               ELSE NULL::numeric
           END AS cost_basis
    FROM ordered_transactions ot
    WHERE ot.transaction_sequence = 1

    UNION ALL

    SELECT ot.transaction_id, ot.account_security_id, ot.transaction_date,
           ot.transaction_type, ot.quantity, ot.price, ot.settlement_amount,
           ot.currency, ot.corporate_action_from, ot.corporate_action_to,
           ot.transaction_sequence,
           CASE
               WHEN ot.transaction_type IN ('BUY','ESOP_GRANT','DEMERGER_IN') THEN ot.quantity
               WHEN ot.transaction_type = 'SELL' THEN -ot.quantity
               WHEN ot.transaction_type IN ('BONUS','SPLIT') THEN
                   ((c.quantity_held * ot.corporate_action_to) / ot.corporate_action_from)
                   - c.quantity_held
               WHEN ot.transaction_type = 'DEMERGER_OUT' THEN 0::numeric
               ELSE NULL::numeric
           END AS quantity_change,
           CASE
               WHEN ot.transaction_type = 'BUY' THEN COALESCE(ot.settlement_amount,0::numeric)
               WHEN ot.transaction_type = 'SELL' THEN -(
                   CASE WHEN c.quantity_held <> 0 THEN c.cost_basis/c.quantity_held
                        ELSE 0::numeric END * ot.quantity)
               WHEN ot.transaction_type = 'DEMERGER_OUT' THEN -ot.demerger_cost_basis
               WHEN ot.transaction_type = 'DEMERGER_IN' THEN ot.demerger_cost_basis
               WHEN ot.transaction_type IN ('BONUS','SPLIT','ESOP_GRANT') THEN 0::numeric
               ELSE NULL::numeric
           END AS cost_change,
           CASE
               WHEN ot.transaction_type = 'BUY' THEN c.quantity_held + ot.quantity
               WHEN ot.transaction_type = 'ESOP_GRANT' THEN c.quantity_held + ot.quantity
               WHEN ot.transaction_type = 'SELL' THEN c.quantity_held - ot.quantity
               WHEN ot.transaction_type = 'BONUS' THEN
                   (c.quantity_held * (ot.corporate_action_from + ot.corporate_action_to))
                   / ot.corporate_action_from
               WHEN ot.transaction_type = 'SPLIT' THEN
                   (c.quantity_held * ot.corporate_action_to) / ot.corporate_action_from
               WHEN ot.transaction_type = 'DEMERGER_IN' THEN c.quantity_held + ot.quantity
               WHEN ot.transaction_type = 'DEMERGER_OUT' THEN c.quantity_held
               ELSE NULL::numeric
           END AS quantity_held,
           CASE
               WHEN ot.transaction_type = 'BUY' THEN
                   c.cost_basis + COALESCE(ot.settlement_amount,0::numeric)
               WHEN ot.transaction_type = 'ESOP_GRANT' THEN c.cost_basis
               WHEN ot.transaction_type = 'SELL' THEN c.cost_basis - (
                   CASE WHEN c.quantity_held <> 0 THEN c.cost_basis/c.quantity_held
                        ELSE 0::numeric END * ot.quantity)
               WHEN ot.transaction_type = 'DEMERGER_OUT' THEN c.cost_basis - ot.demerger_cost_basis
               WHEN ot.transaction_type = 'DEMERGER_IN' THEN c.cost_basis + ot.demerger_cost_basis
               WHEN ot.transaction_type IN ('BONUS','SPLIT') THEN c.cost_basis
               ELSE NULL::numeric
           END AS cost_basis
    FROM calculated c
    JOIN ordered_transactions ot
      ON ot.account_security_id = c.account_security_id
     AND ot.transaction_sequence = c.transaction_sequence + 1
)
SELECT transaction_id, account_security_id, transaction_date, transaction_type,
       quantity, price, settlement_amount, currency, corporate_action_from,
       corporate_action_to, transaction_sequence, quantity_change, cost_change,
       quantity_held, cost_basis,
       CASE WHEN quantity_held <> 0 THEN cost_basis/quantity_held ELSE NULL::numeric END
           AS average_cost
FROM calculated;

-- Exclude the complete security/account-security ledger from security XIRR
-- once an ESOP grant exists by the requested valuation date.
-- Account, classification and portfolio valuation/XIRR sources are untouched.
CREATE OR REPLACE FUNCTION public.get_security_xirr_cash_flows_as_of_date(
    p_account_security_id bigint, p_valuation_date date
)
RETURNS TABLE(account_security_id bigint, entry_date date, amount numeric,
              entry_type character varying, origin character varying,
              reference character varying, description text, currency character)
LANGUAGE sql AS $$
    SELECT st.account_security_id, st.transaction_date,
           CASE WHEN st.transaction_type='BUY' THEN -st.settlement_amount
                WHEN st.transaction_type='SELL' THEN st.settlement_amount END,
           'INVESTMENT'::varchar(30), 'GENERATED'::varchar(20),
           ('SECURITY_TXN-'||st.id)::varchar(200),
           (st.transaction_type||' transaction for '||s.name)::text, st.currency
    FROM public.security_transactions st
    JOIN public.account_securities ase ON ase.id=st.account_security_id
    JOIN public.securities s ON s.id=ase.security_id
    WHERE st.account_security_id=p_account_security_id
      AND st.transaction_date<=p_valuation_date
      AND st.transaction_type IN ('BUY','SELL')
      AND NOT EXISTS (
          SELECT 1 FROM public.security_transactions es
          WHERE es.account_security_id=p_account_security_id
            AND es.transaction_type='ESOP_GRANT'
            AND es.transaction_date<=p_valuation_date
      )
    UNION ALL
    SELECT st.account_security_id, da.transaction_date,
           CASE WHEN st.transaction_type='DEMERGER_OUT' THEN da.allocated_cost_basis
                WHEN st.transaction_type='DEMERGER_IN' THEN -da.allocated_cost_basis END,
           'INVESTMENT'::varchar(30), 'GENERATED'::varchar(20),
           ('DEMERGER-'||da.id||CASE WHEN st.transaction_type='DEMERGER_OUT'
                THEN '-PARENT' ELSE '-RESULTING' END)::varchar(200),
           CASE WHEN st.transaction_type='DEMERGER_OUT'
                THEN ('Demerger cost allocation retained by '||s.name)::text
                ELSE ('Demerger cost allocation received by '||s.name)::text END,
           st.currency
    FROM public.security_transactions st
    JOIN public.security_demerger_actions da ON da.id=st.demerger_action_id
    JOIN public.account_securities ase ON ase.id=st.account_security_id
    JOIN public.securities s ON s.id=ase.security_id
    WHERE st.account_security_id=p_account_security_id
      AND da.transaction_date<=p_valuation_date
      AND st.transaction_type IN ('DEMERGER_OUT','DEMERGER_IN')
      AND NOT EXISTS (
          SELECT 1 FROM public.security_transactions es
          WHERE es.account_security_id=p_account_security_id
            AND es.transaction_type='ESOP_GRANT'
            AND es.transaction_date<=p_valuation_date
      )
    UNION ALL
    SELECT v.account_security_id, v.valuation_date, v.current_value,
           'VALUATION'::varchar(30), 'GENERATED'::varchar(20),
           ('VALUATION-'||v.valuation_date)::varchar(200),
           ('Market value of '||v.security_name||' as of '||v.valuation_date)::text,
           s.currency
    FROM public.get_security_valuation_as_of_date(
        p_account_security_id,p_valuation_date
    ) v
    JOIN public.securities s ON s.id=v.security_id
    WHERE NOT EXISTS (
        SELECT 1 FROM public.security_transactions es
        WHERE es.account_security_id=p_account_security_id
          AND es.transaction_type='ESOP_GRANT'
          AND es.transaction_date<=p_valuation_date
    );
$$;

CREATE OR REPLACE FUNCTION public.get_security_xirr_valuation_flow(
    p_account_security_id bigint, p_valuation_date date
)
RETURNS TABLE(account_security_id bigint, security_id bigint,
              security_name character varying, entry_date date, amount numeric,
              entry_type character varying, origin character varying,
              reference character varying, description text, currency character)
LANGUAGE sql AS $$
    SELECT h.account_security_id, h.security_id, h.security_name,
           p_valuation_date, v.current_value, 'VALUATION'::varchar(30),
           'GENERATED'::varchar(20), ('VALUATION-'||p_valuation_date)::varchar(200),
           ('Market value of '||h.security_name||' as of '||p_valuation_date)::text,
           h.currency
    FROM public.account_security_valuations v
    JOIN public.account_security_holdings h
      ON h.account_security_id=v.account_security_id
    WHERE h.account_security_id=p_account_security_id
      AND h.quantity_held<>0 AND v.current_value IS NOT NULL
      AND NOT EXISTS (
          SELECT 1 FROM public.security_transactions es
          WHERE es.account_security_id=p_account_security_id
            AND es.transaction_type='ESOP_GRANT'
            AND es.transaction_date<=p_valuation_date
      );
$$;

CREATE OR REPLACE VIEW public.security_xirr_transaction_flows AS
SELECT st.id AS transaction_id, st.account_security_id,
       st.transaction_date AS entry_date,
       CASE WHEN st.transaction_type='BUY' THEN -st.settlement_amount
            WHEN st.transaction_type='SELL' THEN st.settlement_amount END AS amount,
       CASE WHEN st.transaction_type IN ('BUY','SELL')
            THEN 'INVESTMENT'::text ELSE NULL::text END AS entry_type,
       'GENERATED'::text AS origin, ('SECURITY_TXN-'||st.id) AS reference,
       (st.transaction_type::text||' transaction for '||s.name::text) AS description,
       st.currency
FROM public.security_transactions st
JOIN public.account_securities ase ON ase.id=st.account_security_id
JOIN public.securities s ON s.id=ase.security_id
WHERE st.transaction_type IN ('BUY','SELL')
  AND NOT EXISTS (
      SELECT 1 FROM public.security_transactions es
      WHERE es.account_security_id=st.account_security_id
        AND es.transaction_type='ESOP_GRANT'
        AND es.transaction_date<=CURRENT_DATE
  )
UNION ALL
SELECT st.id, st.account_security_id, da.transaction_date,
       CASE WHEN st.transaction_type='DEMERGER_OUT' THEN da.allocated_cost_basis
            WHEN st.transaction_type='DEMERGER_IN' THEN -da.allocated_cost_basis END,
       'INVESTMENT'::text, 'GENERATED'::text,
       ('DEMERGER-'||da.id::text||CASE WHEN st.transaction_type='DEMERGER_OUT'
            THEN '-PARENT' ELSE '-RESULTING' END),
       CASE WHEN st.transaction_type='DEMERGER_OUT'
            THEN ('Demerger cost allocation retained by '||s.name::text)
            ELSE ('Demerger cost allocation received by '||s.name::text) END,
       st.currency
FROM public.security_transactions st
JOIN public.security_demerger_actions da ON da.id=st.demerger_action_id
JOIN public.account_securities ase ON ase.id=st.account_security_id
JOIN public.securities s ON s.id=ase.security_id
WHERE st.transaction_type IN ('DEMERGER_OUT','DEMERGER_IN')
  AND NOT EXISTS (
      SELECT 1 FROM public.security_transactions es
      WHERE es.account_security_id=st.account_security_id
        AND es.transaction_type='ESOP_GRANT'
        AND es.transaction_date<=CURRENT_DATE
  );

CREATE OR REPLACE VIEW public.security_xirr_valuation_flows AS
SELECT h.account_security_id, h.security_id, h.security_name,
       CURRENT_DATE AS entry_date, v.current_value AS amount,
       'VALUATION'::text AS entry_type, 'GENERATED'::text AS origin,
       ('VALUATION-'||CURRENT_DATE) AS reference,
       ('Current market value of '||h.security_name::text) AS description,
       h.currency
FROM public.account_security_valuations v
JOIN public.account_security_holdings h
  ON h.account_security_id=v.account_security_id
WHERE h.quantity_held<>0 AND v.current_value IS NOT NULL
  AND NOT EXISTS (
      SELECT 1 FROM public.security_transactions es
      WHERE es.account_security_id=h.account_security_id
        AND es.transaction_type='ESOP_GRANT'
        AND es.transaction_date<=CURRENT_DATE
  );

COMMIT;
