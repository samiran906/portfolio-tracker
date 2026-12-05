BEGIN;

-- Account XIRR: require at least one investment outflow
-- and one positive inflow or terminal valuation.

CREATE OR REPLACE FUNCTION public.get_account_xirr_as_of_date(
    p_account_id BIGINT,
    p_valuation_date DATE
)
RETURNS NUMERIC
LANGUAGE plpgsql
AS $function$
DECLARE
    v_rate NUMERIC := 0.10;
    v_new_rate NUMERIC;
    v_npv NUMERIC;
    v_derivative NUMERIC;
    v_base_date DATE;
    v_iteration INTEGER;
    v_has_positive BOOLEAN;
    v_has_negative BOOLEAN;
BEGIN
    SELECT
        MIN(entry_date),
        BOOL_OR(amount > 0),
        BOOL_OR(amount < 0)
    INTO
        v_base_date,
        v_has_positive,
        v_has_negative
    FROM get_account_xirr_cash_flows_as_of_date(
        p_account_id,
        p_valuation_date
    );

    IF v_base_date IS NULL
       OR COALESCE(v_has_positive, FALSE) = FALSE
       OR COALESCE(v_has_negative, FALSE) = FALSE
    THEN
        RETURN NULL;
    END IF;

    FOR v_iteration IN 1..100 LOOP
        SELECT
            SUM(
                amount /
                POWER(
                    1 + v_rate,
                    (entry_date - v_base_date) / 365.0
                )
            ),
            SUM(
                -(
                    (entry_date - v_base_date) / 365.0
                ) *
                amount /
                POWER(
                    1 + v_rate,
                    ((entry_date - v_base_date) / 365.0) + 1
                )
            )
        INTO v_npv, v_derivative
        FROM get_account_xirr_cash_flows_as_of_date(
            p_account_id,
            p_valuation_date
        );

        IF ABS(v_npv) < 0.000001 THEN
            RETURN v_rate;
        END IF;

        IF ABS(v_derivative) < 0.0000000001 THEN
            RAISE EXCEPTION
                'Account XIRR calculation failed: derivative too close to zero';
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

    RAISE EXCEPTION
        'Account XIRR calculation did not converge after 100 iterations';
END;
$function$;


-- Classification XIRR: apply the same cash-flow validity check.

CREATE OR REPLACE FUNCTION public.get_classification_xirr_as_of_date(
    p_classification_id BIGINT,
    p_valuation_date DATE
)
RETURNS NUMERIC
LANGUAGE plpgsql
AS $function$
DECLARE
    v_rate NUMERIC := 0.10;
    v_new_rate NUMERIC;
    v_npv NUMERIC;
    v_derivative NUMERIC;
    v_base_date DATE;
    v_iteration INTEGER;
    v_has_positive BOOLEAN;
    v_has_negative BOOLEAN;
BEGIN
    SELECT
        MIN(entry_date),
        BOOL_OR(amount > 0),
        BOOL_OR(amount < 0)
    INTO
        v_base_date,
        v_has_positive,
        v_has_negative
    FROM get_classification_xirr_cash_flows_as_of_date(
        p_classification_id,
        p_valuation_date
    );

    IF v_base_date IS NULL
       OR COALESCE(v_has_positive, FALSE) = FALSE
       OR COALESCE(v_has_negative, FALSE) = FALSE
    THEN
        RETURN NULL;
    END IF;

    FOR v_iteration IN 1..100 LOOP
        SELECT
            SUM(
                amount /
                POWER(
                    1 + v_rate,
                    (entry_date - v_base_date) / 365.0
                )
            ),
            SUM(
                -(
                    (entry_date - v_base_date) / 365.0
                ) *
                amount /
                POWER(
                    1 + v_rate,
                    ((entry_date - v_base_date) / 365.0) + 1
                )
            )
        INTO v_npv, v_derivative
        FROM get_classification_xirr_cash_flows_as_of_date(
            p_classification_id,
            p_valuation_date
        );

        IF ABS(v_npv) < 0.000001 THEN
            RETURN v_rate;
        END IF;

        IF ABS(v_derivative) < 0.0000000001 THEN
            RAISE EXCEPTION
                'Classification XIRR calculation failed: derivative too close to zero';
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

    RAISE EXCEPTION
        'Classification XIRR calculation did not converge after 100 iterations';
END;
$function$;


-- Security XIRR: retain native currency, but require valid
-- positive and negative cash flows before solving.

CREATE OR REPLACE FUNCTION public.get_security_xirr_as_of_date(
    p_account_security_id BIGINT,
    p_valuation_date DATE
)
RETURNS NUMERIC
LANGUAGE plpgsql
AS $function$
DECLARE
    v_rate NUMERIC := 0.10;
    v_new_rate NUMERIC;
    v_npv NUMERIC;
    v_derivative NUMERIC;
    v_days NUMERIC;
    v_base_date DATE;
    v_iteration INTEGER;
    v_has_positive BOOLEAN;
    v_has_negative BOOLEAN;
BEGIN
    SELECT
        MIN(entry_date),
        BOOL_OR(amount > 0),
        BOOL_OR(amount < 0)
    INTO
        v_base_date,
        v_has_positive,
        v_has_negative
    FROM get_security_xirr_cash_flows_as_of_date(
        p_account_security_id,
        p_valuation_date
    );

    IF v_base_date IS NULL
       OR COALESCE(v_has_positive, FALSE) = FALSE
       OR COALESCE(v_has_negative, FALSE) = FALSE
    THEN
        RETURN NULL;
    END IF;

    FOR v_iteration IN 1..100 LOOP
        SELECT
            SUM(
                amount /
                POWER(
                    1 + v_rate,
                    (entry_date - v_base_date) / 365.0
                )
            ),
            SUM(
                -(
                    (entry_date - v_base_date) / 365.0
                ) *
                amount /
                POWER(
                    1 + v_rate,
                    ((entry_date - v_base_date) / 365.0) + 1
                )
            )
        INTO v_npv, v_derivative
        FROM get_security_xirr_cash_flows_as_of_date(
            p_account_security_id,
            p_valuation_date
        );

        IF ABS(v_npv) < 0.000001 THEN
            RETURN v_rate;
        END IF;

        IF ABS(v_derivative) < 0.0000000001 THEN
            RAISE EXCEPTION
                'XIRR calculation failed: derivative too close to zero';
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

    RAISE EXCEPTION
        'XIRR calculation did not converge after 100 iterations';
END;
$function$;

COMMIT;
