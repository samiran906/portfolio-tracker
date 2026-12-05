BEGIN;

CREATE TABLE IF NOT EXISTS public.account_wallet_cash_history (
    account_id BIGINT NOT NULL
        REFERENCES public.accounts(id) ON DELETE CASCADE,
    balance_date DATE NOT NULL,
    cash_balance NUMERIC(20, 2) NOT NULL DEFAULT 0.00
        CHECK (cash_balance >= 0),
    currency CHAR(3) NOT NULL,
    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    PRIMARY KEY (account_id, balance_date)
);

-- Preserve the current balances as the starting point of the history.
-- Use India local date, regardless of the database session timezone.
INSERT INTO public.account_wallet_cash_history (
    account_id,
    balance_date,
    cash_balance,
    currency,
    recorded_at
)
SELECT
    account_id,
    (updated_at AT TIME ZONE 'Asia/Kolkata')::DATE,
    cash_balance,
    currency,
    updated_at
FROM public.account_wallet_cash
ON CONFLICT (account_id, balance_date) DO NOTHING;

CREATE OR REPLACE FUNCTION public.get_account_wallet_cash_as_of_date(
    p_account_id BIGINT,
    p_valuation_date DATE
)
RETURNS TABLE (
    cash_balance NUMERIC,
    currency CHAR(3),
    balance_date DATE
)
LANGUAGE SQL
STABLE
AS $function$
    SELECT
        h.cash_balance,
        h.currency,
        h.balance_date
    FROM public.account_wallet_cash_history AS h
    WHERE h.account_id = p_account_id
      AND h.balance_date <= p_valuation_date
    ORDER BY h.balance_date DESC
    LIMIT 1;
$function$;

GRANT SELECT, INSERT, UPDATE
    ON public.account_wallet_cash_history TO portfolio_api;

GRANT EXECUTE
    ON FUNCTION public.get_account_wallet_cash_as_of_date(BIGINT, DATE)
    TO portfolio_api;

COMMIT;
