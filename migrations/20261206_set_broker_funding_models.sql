BEGIN;

DO $migration$
DECLARE
    broker_count INTEGER;
BEGIN
    SELECT COUNT(*)
    INTO broker_count
    FROM public.accounts
    WHERE name IN ('Zerodha', 'INDmoney', 'Paytm Money')
      AND account_type = 'BROKER';

    IF broker_count <> 3 THEN
        RAISE EXCEPTION
            'Expected exactly 3 broker accounts; found %',
            broker_count;
    END IF;
END
$migration$;

UPDATE public.accounts
SET funding_model = CASE name
    WHEN 'Zerodha' THEN 'WALLET'
    WHEN 'INDmoney' THEN 'WALLET'
    WHEN 'Paytm Money' THEN 'DIRECT_BANK'
END
WHERE name IN ('Zerodha', 'INDmoney', 'Paytm Money')
  AND account_type = 'BROKER';

COMMIT;
