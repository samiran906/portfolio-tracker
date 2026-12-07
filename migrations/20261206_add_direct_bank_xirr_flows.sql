-- Include direct-bank broker BUY/SELL trades in account and portfolio XIRR.
-- Wallet brokers continue to use account cash transactions only.
-- Does not modify any financial records.

BEGIN;

-- Verify the funding-model configuration and guard against Paytm cash-ledger
-- entries being silently ignored or double-counted.
DO $migration$
BEGIN
    IF NOT EXISTS (
        SELECT 1 FROM public.accounts
        WHERE name = 'Zerodha'
          AND account_type = 'BROKER'
          AND funding_model = 'WALLET'
    ) THEN
        RAISE EXCEPTION 'Zerodha must be configured as a WALLET broker';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM public.accounts
        WHERE name = 'INDmoney'
          AND account_type = 'BROKER'
          AND funding_model = 'WALLET'
    ) THEN
        RAISE EXCEPTION 'INDmoney must be configured as a WALLET broker';
    END IF;

    IF NOT EXISTS (
        SELECT 1 FROM public.accounts
        WHERE name = 'Paytm Money'
          AND account_type = 'BROKER'
          AND funding_model = 'DIRECT_BANK'
    ) THEN
        RAISE EXCEPTION 'Paytm Money must be configured as a DIRECT_BANK broker';
    END IF;

    IF EXISTS (
        SELECT 1
        FROM public.account_cash_transactions act
        JOIN public.accounts a ON a.id = act.account_id
        WHERE a.name = 'Paytm Money'
    ) THEN
        RAISE EXCEPTION
            'Paytm Money has account cash transactions. Review them before applying this migration.';
    END IF;
END
$migration$;


-- Account XIRR cash flows, all normalised to INR.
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
STABLE
AS $function$

    -- Cash ledger flows remain the source for WALLET and other accounts.
    -- DIRECT_BANK accounts are excluded; their BUY/SELL flows are below.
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
    FROM public.account_cash_transactions act
    JOIN public.accounts a
        ON a.id = act.account_id
    WHERE act.account_id = p_account_id
      AND COALESCE(a.funding_model, 'NOT_APPLICABLE') <> 'DIRECT_BANK'
      AND act.transaction_date <= p_valuation_date

    UNION ALL

    -- Direct-bank purchases are external investment outflows.
    -- Direct-bank sales/redemptions are external inflows.
    SELECT
        a.id AS account_id,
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
        COALESCE(
            st.reference,
            ('DIRECT-TRADE-' || st.id)::VARCHAR(200)
        )::VARCHAR(200) AS reference,
        (
            st.transaction_type || ' for ' || a.name
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM public.security_transactions st
    JOIN public.account_securities ase
        ON ase.id = st.account_security_id
    JOIN public.accounts a
        ON a.id = ase.account_id
    WHERE a.id = p_account_id
      AND a.funding_model = 'DIRECT_BANK'
      AND st.transaction_type IN ('BUY', 'SELL')
      AND st.transaction_date <= p_valuation_date

    UNION ALL

    -- Terminal account valuation closes the XIRR cash-flow series.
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
    FROM public.get_account_valuation_as_of_date(
        p_account_id,
        p_valuation_date
    ) av;

$function$;


-- Total portfolio XIRR cash flows, all normalised to INR.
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
STABLE
AS $function$

    -- Cash-ledger flows for wallet-funded brokers, banks and other
    -- portfolio accounts. Direct-bank brokers are excluded here.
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
    FROM public.account_cash_transactions act
    JOIN public.accounts a
        ON a.id = act.account_id
    WHERE a.account_role = 'PORTFOLIO'
      AND a.is_active = TRUE
      AND COALESCE(a.funding_model, 'NOT_APPLICABLE') <> 'DIRECT_BANK'
      AND act.transaction_date <= p_valuation_date

    UNION ALL

    -- Direct-bank-funded security purchases and sales are external flows.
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
        COALESCE(
            st.reference,
            ('PORTFOLIO-DIRECT-TRADE-' || st.id)::VARCHAR(200)
        )::VARCHAR(200) AS reference,
        (
            st.transaction_type || ' for ' || a.name
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM public.security_transactions st
    JOIN public.account_securities ase
        ON ase.id = st.account_security_id
    JOIN public.accounts a
        ON a.id = ase.account_id
    WHERE a.account_role = 'PORTFOLIO'
      AND a.is_active = TRUE
      AND a.funding_model = 'DIRECT_BANK'
      AND st.transaction_type IN ('BUY', 'SELL')
      AND st.transaction_date <= p_valuation_date

    UNION ALL

    -- Terminal total portfolio valuation closes the XIRR series.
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
    FROM public.get_total_portfolio_valuation_as_of_date(
        p_valuation_date
    ) v;

$function$;

COMMIT;
