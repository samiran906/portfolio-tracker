BEGIN;

ALTER TABLE public.security_demerger_actions
    ADD COLUMN resulting_quantity_override NUMERIC(20,6);

ALTER TABLE public.security_demerger_actions
    ADD CONSTRAINT chk_security_demerger_resulting_quantity_override
    CHECK (
        resulting_quantity_override IS NULL
        OR resulting_quantity_override > 0
    );

COMMENT ON COLUMN public.security_demerger_actions.resulting_quantity_override IS
    'Optional actual resulting quantity credited when fractional entitlement is excluded. '
    'Must be positive and must not exceed the ratio-derived entitlement.';

COMMIT;
