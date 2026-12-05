-- Return the exchange rate from one currency to another
-- using the latest available FX close on or before the valuation date.
--
-- Same currency: 1
-- Direct pair: stored close_rate
-- Reverse pair: reciprocal of stored close_rate
-- Missing rate: NULL

CREATE OR REPLACE FUNCTION public.get_fx_rate_as_of_date(
    p_from_currency CHAR(3),
    p_to_currency CHAR(3),
    p_valuation_date DATE
)
RETURNS NUMERIC
LANGUAGE SQL
STABLE
AS $function$
    SELECT CASE
        WHEN upper(btrim(p_from_currency::text))
           = upper(btrim(p_to_currency::text))
        THEN 1::numeric

        ELSE COALESCE(
            (
                SELECT fr.close_rate
                FROM public.fx_rates fr
                WHERE upper(btrim(fr.base_currency)) =
                      upper(btrim(p_from_currency::text))
                  AND upper(btrim(fr.quote_currency)) =
                      upper(btrim(p_to_currency::text))
                  AND fr.rate_date <= p_valuation_date
                  AND fr.close_rate > 0
                ORDER BY fr.rate_date DESC
                LIMIT 1
            ),
            (
                1::numeric / NULLIF(
                    (
                        SELECT fr.close_rate
                        FROM public.fx_rates fr
                        WHERE upper(btrim(fr.base_currency)) =
                              upper(btrim(p_to_currency::text))
                          AND upper(btrim(fr.quote_currency)) =
                              upper(btrim(p_from_currency::text))
                          AND fr.rate_date <= p_valuation_date
                          AND fr.close_rate > 0
                        ORDER BY fr.rate_date DESC
                        LIMIT 1
                    ),
                    0
                )
            )
        )
    END;
$function$;

COMMENT ON FUNCTION public.get_fx_rate_as_of_date(CHAR, CHAR, DATE)
IS 'Returns the historical FX conversion rate using the latest available close on or before the valuation date. Returns 1 for identical currencies and NULL when no rate exists.';
