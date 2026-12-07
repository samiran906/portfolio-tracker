BEGIN;

DO $migration$
DECLARE
    v_definition TEXT;
    v_old TEXT;
    v_new TEXT;
    v_count INTEGER;
BEGIN
    ------------------------------------------------------------------
    -- 1. Account-level valuation
    ------------------------------------------------------------------
    SELECT pg_get_functiondef(
        'public.get_account_valuation_as_of_date(bigint,date)'::regprocedure
    )
    INTO v_definition;

    v_old := 'WHEN a.id IN (1, 2) THEN';

    v_new := $replacement$
WHEN a.account_type = 'BANK' THEN
                    COALESCE(
                        (
                            SELECT b.cash_balance
                            FROM public.get_account_bank_balance_as_of_date(
                                a.id, p_valuation_date
                            ) AS b
                        ),
                        0::numeric
                    )
                WHEN a.id IN (1, 2) THEN
$replacement$;

    v_count := (
        length(v_definition)
        - length(replace(v_definition, v_old, ''))
    ) / length(v_old);

    IF v_count <> 1 THEN
        RAISE EXCEPTION
            'Expected exactly one account valuation insertion point; found %',
            v_count;
    END IF;

    v_definition := replace(v_definition, v_old, v_new);
    EXECUTE v_definition;


    ------------------------------------------------------------------
    -- 2. Consolidated portfolio valuation
    ------------------------------------------------------------------
    SELECT pg_get_functiondef(
        'public.get_total_portfolio_valuation_as_of_date(date)'::regprocedure
    )
    INTO v_definition;

    v_old := 'WHEN pa.id IN (1, 2) THEN';

    v_new := $replacement$
WHEN EXISTS (
                    SELECT 1
                    FROM public.accounts AS bank_account
                    WHERE bank_account.id = pa.id
                      AND bank_account.account_type = 'BANK'
                ) THEN
                    COALESCE(
                        (
                            SELECT b.cash_balance
                            FROM public.get_account_bank_balance_as_of_date(
                                pa.id, p_valuation_date
                            ) AS b
                        ),
                        0::numeric
                    )
                WHEN pa.id IN (1, 2) THEN
$replacement$;

    v_count := (
        length(v_definition)
        - length(replace(v_definition, v_old, ''))
    ) / length(v_old);

    IF v_count <> 1 THEN
        RAISE EXCEPTION
            'Expected exactly one total valuation insertion point; found %',
            v_count;
    END IF;

    v_definition := replace(v_definition, v_old, v_new);
    EXECUTE v_definition;

END;
$migration$;

COMMIT;
