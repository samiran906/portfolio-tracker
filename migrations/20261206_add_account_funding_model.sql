-- Add the funding model to accounts.
-- Existing accounts default to NOT_APPLICABLE.
-- No financial records are modified.

BEGIN;

ALTER TABLE public.accounts
    ADD COLUMN IF NOT EXISTS funding_model VARCHAR(20)
    NOT NULL DEFAULT 'NOT_APPLICABLE';

DO $migration$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'accounts_funding_model_allowed_check'
          AND conrelid = 'public.accounts'::regclass
    ) THEN
        ALTER TABLE public.accounts
            ADD CONSTRAINT accounts_funding_model_allowed_check
            CHECK (
                funding_model IN (
                    'WALLET',
                    'DIRECT_BANK',
                    'NOT_APPLICABLE'
                )
            );
    END IF;
END
$migration$;

COMMIT;
