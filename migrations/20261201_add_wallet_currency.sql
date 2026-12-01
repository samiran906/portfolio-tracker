-- Add an explicit currency to each broker wallet balance.
-- Account base_currency remains the reporting/contribution currency.

BEGIN;

ALTER TABLE public.account_wallet_cash
    ADD COLUMN currency CHAR(3);

-- Preserve existing balances and assign their native currencies.
UPDATE public.account_wallet_cash
SET currency = CASE account_id
    WHEN 1 THEN 'INR'
    WHEN 2 THEN 'USD'
    ELSE (
        SELECT a.base_currency
        FROM public.accounts a
        WHERE a.id = account_wallet_cash.account_id
    )
END;

ALTER TABLE public.account_wallet_cash
    ALTER COLUMN currency SET NOT NULL;

ALTER TABLE public.account_wallet_cash
    ADD CONSTRAINT chk_account_wallet_cash_currency
    CHECK (currency ~ '^[A-Z]{3}$');

COMMENT ON COLUMN public.account_wallet_cash.currency IS
    'Native currency in which this wallet cash balance is denominated';

COMMIT;
