-- Record the actual provider that supplied the latest cached quote.
-- Existing rows remain NULL because their original provider may be unknown.

ALTER TABLE public.security_quotes
    ADD COLUMN IF NOT EXISTS provider TEXT;

DO $$
BEGIN
    IF NOT EXISTS (
        SELECT 1
        FROM pg_constraint
        WHERE conname = 'security_quotes_provider_check'
          AND conrelid = 'public.security_quotes'::regclass
    ) THEN
        ALTER TABLE public.security_quotes
            ADD CONSTRAINT security_quotes_provider_check
            CHECK (
                provider IS NULL
                OR provider IN ('NSE', 'Yahoo Finance', 'MFapi')
            );
    END IF;
END
$$;

COMMENT ON COLUMN public.security_quotes.provider IS
    'Provider that supplied the cached observation; NULL means legacy or unknown provenance.';
