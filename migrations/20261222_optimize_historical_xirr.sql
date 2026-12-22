BEGIN;

-- Preserve historical solver semantics:
-- the base date is the earliest non-NULL date, even if that
-- particular cash-flow amount is NULL. NULL amounts are ignored
-- when checking signs and calculating NPV/derivative.
CREATE OR REPLACE FUNCTION public.calculate_xirr_from_cash_flows(
    p_entry_dates date[],
    p_amounts numeric[]
)
RETURNS numeric
LANGUAGE plpgsql
IMMUTABLE
AS $$
DECLARE
    v_rate numeric := 0.10;
    v_new_rate numeric;
    v_npv numeric;
    v_derivative numeric;
    v_days numeric;
    v_min_date date;
    v_has_positive boolean;
    v_has_negative boolean;
    v_iteration integer;
    v_cash_flow record;
BEGIN
    IF p_entry_dates IS NULL OR p_amounts IS NULL THEN
        RETURN NULL;
    END IF;

    IF cardinality(p_entry_dates) IS DISTINCT FROM cardinality(p_amounts) THEN
        RAISE EXCEPTION 'XIRR date and amount arrays must have equal length';
    END IF;

    IF cardinality(p_entry_dates) = 0 THEN
        RETURN NULL;
    END IF;

    SELECT
        MIN(entry_date),
        BOOL_OR(amount > 0),
        BOOL_OR(amount < 0)
    INTO v_min_date, v_has_positive, v_has_negative
    FROM unnest(p_entry_dates, p_amounts) AS flows(entry_date, amount)
    WHERE entry_date IS NOT NULL;

    IF v_min_date IS NULL
       OR NOT COALESCE(v_has_positive, FALSE)
       OR NOT COALESCE(v_has_negative, FALSE) THEN
        RETURN NULL;
    END IF;

    FOR v_iteration IN 1..100 LOOP
        v_npv := 0;
        v_derivative := 0;

        FOR v_cash_flow IN
            SELECT entry_date, amount
            FROM unnest(p_entry_dates, p_amounts)
                AS flows(entry_date, amount)
            WHERE entry_date IS NOT NULL
              AND amount IS NOT NULL
        LOOP
            v_days := (v_cash_flow.entry_date - v_min_date)::numeric;

            v_npv := v_npv
                + v_cash_flow.amount
                  / POWER(1 + v_rate, v_days / 365.0);

            IF v_days <> 0 THEN
                v_derivative := v_derivative
                    - (v_days / 365.0) * v_cash_flow.amount
                      / POWER(1 + v_rate, (v_days / 365.0) + 1);
            END IF;
        END LOOP;

        IF ABS(v_npv) < 0.000001 THEN
            RETURN v_rate;
        END IF;

        IF ABS(v_derivative) < 0.0000000001 THEN
            RAISE EXCEPTION 'XIRR derivative is too small';
        END IF;

        v_new_rate := v_rate - (v_npv / v_derivative);

        IF v_new_rate <= -0.999999 THEN
            v_new_rate := (v_rate - 0.999999) / 2;
        END IF;

        IF ABS(v_new_rate - v_rate) < 0.0000000001 THEN
            RETURN v_new_rate;
        END IF;

        v_rate := v_new_rate;
    END LOOP;

    RAISE EXCEPTION 'XIRR did not converge after 100 iterations';
END;
$$;

-- Account XIRR: generate and convert cash flows only once.
CREATE OR REPLACE FUNCTION public.get_account_xirr_as_of_date(
    p_account_id bigint,
    p_valuation_date date
)
RETURNS numeric
LANGUAGE plpgsql
STABLE
AS $$
DECLARE
    v_entry_dates date[];
    v_amounts numeric[];
BEGIN
    SELECT
        array_agg(cf.entry_date ORDER BY cf.entry_date),
        array_agg(cf.amount ORDER BY cf.entry_date)
    INTO v_entry_dates, v_amounts
    FROM public.get_account_xirr_cash_flows_as_of_date(
        p_account_id,
        p_valuation_date
    ) cf;

    RETURN public.calculate_xirr_from_cash_flows(
        v_entry_dates,
        v_amounts
    );
END;
$$;

-- Classification XIRR: generate and convert cash flows only once.
CREATE OR REPLACE FUNCTION public.get_classification_xirr_as_of_date(
    p_classification_id bigint,
    p_valuation_date date
)
RETURNS numeric
LANGUAGE plpgsql
STABLE
AS $$
DECLARE
    v_entry_dates date[];
    v_amounts numeric[];
BEGIN
    SELECT
        array_agg(cf.entry_date ORDER BY cf.entry_date),
        array_agg(cf.amount ORDER BY cf.entry_date)
    INTO v_entry_dates, v_amounts
    FROM public.get_classification_xirr_cash_flows_as_of_date(
        p_classification_id,
        p_valuation_date
    ) cf;

    RETURN public.calculate_xirr_from_cash_flows(
        v_entry_dates,
        v_amounts
    );
END;
$$;

COMMIT;
