BEGIN;

-- ============================================================
-- 1. Portfolio XIRR: generate cash flows once and cache arrays.
-- Preserve the original NULL behaviour on derivative failure
-- and failure to converge.
-- ============================================================

CREATE OR REPLACE FUNCTION public.get_total_portfolio_xirr_as_of_date(
    p_valuation_date date
)
RETURNS numeric
LANGUAGE plpgsql
AS $function$
DECLARE
    v_entry_dates date[];
    v_amounts numeric[];
    v_base_date date;
    v_has_positive boolean;
    v_has_negative boolean;
    v_rate numeric := 0.10;
    v_new_rate numeric;
    v_npv numeric;
    v_derivative numeric;
    v_iteration integer;
BEGIN
    SELECT
        array_agg(cf.entry_date),
        array_agg(cf.amount)
    INTO
        v_entry_dates,
        v_amounts
    FROM public.get_total_portfolio_xirr_cash_flows_as_of_date(
        p_valuation_date
    ) cf;

    SELECT
        MIN(f.entry_date),
        BOOL_OR(f.amount > 0),
        BOOL_OR(f.amount < 0)
    INTO
        v_base_date,
        v_has_positive,
        v_has_negative
    FROM unnest(v_entry_dates, v_amounts)
        AS f(entry_date, amount);

    IF v_base_date IS NULL
       OR NOT COALESCE(v_has_positive, FALSE)
       OR NOT COALESCE(v_has_negative, FALSE)
    THEN
        RETURN NULL;
    END IF;

    FOR v_iteration IN 1..100 LOOP
        SELECT
            SUM(
                f.amount /
                POWER(
                    1 + v_rate,
                    (f.entry_date - v_base_date) / 365.0
                )
            ),
            SUM(
                -((f.entry_date - v_base_date) / 365.0) *
                f.amount /
                POWER(
                    1 + v_rate,
                    ((f.entry_date - v_base_date) / 365.0) + 1
                )
            )
        INTO v_npv, v_derivative
        FROM unnest(v_entry_dates, v_amounts)
            AS f(entry_date, amount);

        IF v_npv IS NULL THEN
            RETURN NULL;
        END IF;

        IF ABS(v_npv) < 0.000001 THEN
            RETURN v_rate;
        END IF;

        IF v_derivative IS NULL
           OR ABS(v_derivative) < 0.0000000001
        THEN
            RETURN NULL;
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

    RETURN NULL;
END;
$function$;


-- ============================================================
-- 2. Security XIRR: generate cash flows once and cache arrays.
-- Preserve the existing security-specific exception behaviour.
-- ============================================================

CREATE OR REPLACE FUNCTION public.calculate_security_xirr_from_cash_flows(
    p_entry_dates date[],
    p_amounts numeric[]
)
RETURNS numeric
LANGUAGE plpgsql
IMMUTABLE
AS $function$
DECLARE
    v_rate numeric := 0.10;
    v_new_rate numeric;
    v_npv numeric;
    v_derivative numeric;
    v_base_date date;
    v_iteration integer;
    v_has_positive boolean;
    v_has_negative boolean;
BEGIN
    IF p_entry_dates IS NULL OR p_amounts IS NULL THEN
        RETURN NULL;
    END IF;

    IF cardinality(p_entry_dates) IS DISTINCT FROM cardinality(p_amounts) THEN
        RAISE EXCEPTION 'XIRR date and amount arrays must have equal length';
    END IF;

    SELECT
        MIN(f.entry_date),
        BOOL_OR(f.amount > 0),
        BOOL_OR(f.amount < 0)
    INTO
        v_base_date,
        v_has_positive,
        v_has_negative
    FROM unnest(p_entry_dates, p_amounts)
        AS f(entry_date, amount);

    IF v_base_date IS NULL
       OR NOT COALESCE(v_has_positive, FALSE)
       OR NOT COALESCE(v_has_negative, FALSE)
    THEN
        RETURN NULL;
    END IF;

    FOR v_iteration IN 1..100 LOOP
        SELECT
            SUM(
                f.amount /
                POWER(
                    1 + v_rate,
                    (f.entry_date - v_base_date) / 365.0
                )
            ),
            SUM(
                -((f.entry_date - v_base_date) / 365.0) *
                f.amount /
                POWER(
                    1 + v_rate,
                    ((f.entry_date - v_base_date) / 365.0) + 1
                )
            )
        INTO v_npv, v_derivative
        FROM unnest(p_entry_dates, p_amounts)
            AS f(entry_date, amount);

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


CREATE OR REPLACE FUNCTION public.get_security_xirr_as_of_date(
    p_account_security_id bigint,
    p_valuation_date date
)
RETURNS numeric
LANGUAGE plpgsql
AS $function$
DECLARE
    v_entry_dates date[];
    v_amounts numeric[];
BEGIN
    SELECT
        array_agg(cf.entry_date),
        array_agg(cf.amount)
    INTO
        v_entry_dates,
        v_amounts
    FROM public.get_security_xirr_cash_flows_as_of_date(
        p_account_security_id,
        p_valuation_date
    ) cf;

    RETURN public.calculate_security_xirr_from_cash_flows(
        v_entry_dates,
        v_amounts
    );
END;
$function$;


-- ============================================================
-- 3. Account return summary: aggregate each account's cash
-- flows once, then calculate XIRR from the cached arrays.
-- ============================================================

CREATE OR REPLACE VIEW public.account_return_summary AS
SELECT
    a.id AS account_id,
    a.name AS account_name,
    d.valuation_date,
    public.calculate_xirr_from_cash_flows(
        cf.entry_dates,
        cf.amounts
    ) * 100::numeric AS account_xirr_percent
FROM public.accounts a
CROSS JOIN LATERAL (
    SELECT public.get_current_portfolio_valuation_date() AS valuation_date
) d
CROSS JOIN LATERAL (
    SELECT
        array_agg(x.entry_date) AS entry_dates,
        array_agg(x.amount) AS amounts
    FROM public.get_account_xirr_cash_flows_as_of_date(
        a.id,
        d.valuation_date
    ) x
) cf
WHERE a.account_role::text = 'PORTFOLIO'::text;


-- ============================================================
-- 4. Classification return summary: aggregate each leaf
-- classification's cash flows once.
-- ============================================================

CREATE OR REPLACE VIEW public.classification_return_summary AS
SELECT
    c.id AS classification_id,
    c.name AS classification_name,
    d.valuation_date,
    public.calculate_xirr_from_cash_flows(
        cf.entry_dates,
        cf.amounts
    ) * 100::numeric AS classification_xirr_percent
FROM public.classifications c
CROSS JOIN LATERAL (
    SELECT public.get_current_portfolio_valuation_date() AS valuation_date
) d
CROSS JOIN LATERAL (
    SELECT
        array_agg(x.entry_date) AS entry_dates,
        array_agg(x.amount) AS amounts
    FROM public.get_classification_xirr_cash_flows_as_of_date(
        c.id,
        d.valuation_date
    ) x
) cf
WHERE c.is_active = TRUE
  AND NOT EXISTS (
      SELECT 1
      FROM public.classifications child
      WHERE child.parent_id = c.id
  );


-- ============================================================
-- 5. Security return summary: aggregate each security's cash
-- flows once, retaining the existing security_summary scope.
-- ============================================================

CREATE OR REPLACE VIEW public.security_return_summary AS
SELECT
    ss.account_id,
    ss.account_name,
    ss.account_security_id,
    ss.security_id,
    ss.security_name,
    ss.valuation_date,
    public.calculate_security_xirr_from_cash_flows(
        cf.entry_dates,
        cf.amounts
    ) * 100::numeric AS security_xirr_percent
FROM public.security_summary ss
CROSS JOIN LATERAL (
    SELECT
        array_agg(x.entry_date) AS entry_dates,
        array_agg(x.amount) AS amounts
    FROM public.get_security_xirr_cash_flows_as_of_date(
        ss.account_security_id,
        ss.valuation_date
    ) x
) cf;


COMMIT;
