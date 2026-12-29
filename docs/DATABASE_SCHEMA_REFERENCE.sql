--
-- PostgreSQL database dump
--

\restrict fYsEslO6zjFmMcYYrimAMtZes4eeupcukiDcwP1S7VEPpPh7ONIwVDu9l4GL1F3

-- Dumped from database version 16.16 (Ubuntu 16.16-0ubuntu0.24.04.1)
-- Dumped by pg_dump version 16.16 (Ubuntu 16.16-0ubuntu0.24.04.1)

SET statement_timeout = 0;
SET lock_timeout = 0;
SET idle_in_transaction_session_timeout = 0;
SET client_encoding = 'UTF8';
SET standard_conforming_strings = on;
SELECT pg_catalog.set_config('search_path', '', false);
SET check_function_bodies = false;
SET xmloption = content;
SET client_min_messages = warning;
SET row_security = off;

--
-- Name: public; Type: SCHEMA; Schema: -; Owner: -
--

CREATE SCHEMA public;


--
-- Name: SCHEMA public; Type: COMMENT; Schema: -; Owner: -
--

COMMENT ON SCHEMA public IS 'standard public schema';


--
-- Name: calculate_xirr_from_cash_flows(date[], numeric[]); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.calculate_xirr_from_cash_flows(p_entry_dates date[], p_amounts numeric[]) RETURNS numeric
    LANGUAGE plpgsql IMMUTABLE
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


--
-- Name: FUNCTION calculate_xirr_from_cash_flows(p_entry_dates date[], p_amounts numeric[]); Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON FUNCTION public.calculate_xirr_from_cash_flows(p_entry_dates date[], p_amounts numeric[]) IS 'Newton-Raphson XIRR solver for explicitly supplied cash flows; shared by live valuation and historical account/classification XIRR calculations.';


--
-- Name: convert_currency_amount_as_of_date(numeric, character, character, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.convert_currency_amount_as_of_date(p_amount numeric, p_from_currency character, p_to_currency character, p_valuation_date date) RETURNS numeric
    LANGUAGE plpgsql STABLE
    AS $$
DECLARE
    v_rate NUMERIC;
BEGIN
    IF p_amount IS NULL THEN
        RETURN NULL;
    END IF;

    v_rate := public.get_fx_rate_as_of_date(
        p_from_currency,
        p_to_currency,
        p_valuation_date
    );

    IF v_rate IS NULL THEN
        RAISE EXCEPTION
            'Missing FX rate from % to % on or before %',
            btrim(p_from_currency::text),
            btrim(p_to_currency::text),
            p_valuation_date
            USING ERRCODE = '22023';
    END IF;

    RETURN p_amount * v_rate;
END;
$$;


--
-- Name: FUNCTION convert_currency_amount_as_of_date(p_amount numeric, p_from_currency character, p_to_currency character, p_valuation_date date); Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON FUNCTION public.convert_currency_amount_as_of_date(p_amount numeric, p_from_currency character, p_to_currency character, p_valuation_date date) IS 'Converts an amount using the historical FX rate on or before the valuation date. Raises an exception when the required rate is unavailable.';


--
-- Name: get_account_bank_balance_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_account_bank_balance_as_of_date(p_account_id bigint, p_valuation_date date) RETURNS TABLE(cash_balance numeric, currency character, balance_date date)
    LANGUAGE sql STABLE
    AS $$

    WITH bank_account AS (
        SELECT
            a.id,
            a.base_currency
        FROM public.accounts AS a
        WHERE a.id = p_account_id
          AND a.account_type = 'BANK'
    ),

    snapshot AS (
        SELECT
            h.balance_date,
            COALESCE(
                h.balance,
                h.global_market_balance + h.indian_market_balance,
                0::numeric
            ) AS snapshot_balance
        FROM public.account_bank_balance_history AS h
        WHERE h.account_id = p_account_id
          AND h.balance_date <= p_valuation_date
        ORDER BY h.balance_date DESC
        LIMIT 1
    ),

    movements AS (
        SELECT
            a.id,
            a.base_currency,
            s.balance_date,
            s.snapshot_balance,

            -- Deposits and dividends increase the balance.
            -- Withdrawals decrease it.
            COALESCE((
                SELECT SUM(
                    public.convert_currency_amount_as_of_date(
                        CASE
                            WHEN act.transaction_type = 'WITHDRAWAL'
                                THEN -act.amount
                            ELSE act.amount
                        END,
                        act.currency,
                        a.base_currency,
                        act.transaction_date
                    )
                )
                FROM public.account_cash_transactions AS act
                WHERE act.account_id = a.id
                  AND act.transaction_type IN (
                      'DEPOSIT',
                      'WITHDRAWAL',
                      'DIVIDEND'
                  )
                  AND act.transaction_date >
                      COALESCE(s.balance_date, '-infinity'::date)
                  AND act.transaction_date <= p_valuation_date
            ), 0::numeric) AS transaction_delta,

            -- Transfers leaving this bank.
            COALESCE((
                SELECT SUM(
                    public.convert_currency_amount_as_of_date(
                        tr.amount,
                        tr.currency,
                        a.base_currency,
                        tr.transfer_date
                    )
                )
                FROM public.account_transfers AS tr
                WHERE tr.from_account_id = a.id
                  AND tr.transfer_date >
                      COALESCE(s.balance_date, '-infinity'::date)
                  AND tr.transfer_date <= p_valuation_date
            ), 0::numeric) AS transfer_out_delta,

            -- Transfers entering this bank.
            COALESCE((
                SELECT SUM(
                    public.convert_currency_amount_as_of_date(
                        tr.amount,
                        tr.currency,
                        a.base_currency,
                        tr.transfer_date
                    )
                )
                FROM public.account_transfers AS tr
                WHERE tr.to_account_id = a.id
                  AND tr.transfer_date >
                      COALESCE(s.balance_date, '-infinity'::date)
                  AND tr.transfer_date <= p_valuation_date
            ), 0::numeric) AS transfer_in_delta

        FROM bank_account AS a
        LEFT JOIN snapshot AS s ON TRUE
    )

    SELECT
        COALESCE(m.snapshot_balance, 0::numeric)
            + m.transaction_delta
            - m.transfer_out_delta
            + m.transfer_in_delta AS cash_balance,

        m.base_currency::character(3) AS currency,
        m.balance_date

    FROM movements AS m;

$$;


--
-- Name: FUNCTION get_account_bank_balance_as_of_date(p_account_id bigint, p_valuation_date date); Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON FUNCTION public.get_account_bank_balance_as_of_date(p_account_id bigint, p_valuation_date date) IS 'Returns bank cash as of a date using the latest saved balance snapshot plus later dated cash transactions and transfers. Falls back to ledger history before the first snapshot.';


--
-- Name: get_account_cash_balance_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_account_cash_balance_as_of_date(p_account_id bigint, p_valuation_date date) RETURNS numeric
    LANGUAGE sql STABLE
    AS $$
    WITH account_context AS (
        SELECT
            a.id,
            a.base_currency,
            wh.cash_balance AS wallet_balance,
            wh.currency AS wallet_currency,
            wh.balance_date AS wallet_balance_date
        FROM accounts a
        LEFT JOIN LATERAL public.get_account_wallet_cash_as_of_date(
            a.id, p_valuation_date
        ) wh ON TRUE
        WHERE a.id = p_account_id
    )
    SELECT
        CASE
            WHEN ac.id IN (1, 2)
                 AND ac.wallet_balance_date IS NOT NULL
            THEN
                public.convert_currency_amount_as_of_date(
                    ac.wallet_balance,
                    ac.wallet_currency,
                    ac.base_currency,
                    p_valuation_date
                )
            ELSE
                COALESCE((
                    SELECT SUM(
                        CASE
                            WHEN act.transaction_type IN (
                                'DEPOSIT', 'WITHDRAWAL', 'DIVIDEND'
                            )
                            THEN public.convert_currency_amount_as_of_date(
                                CASE
                                    WHEN act.transaction_type = 'WITHDRAWAL'
                                    THEN -act.amount
                                    ELSE act.amount
                                END,
                                act.currency,
                                ac.base_currency,
                                act.transaction_date
                            )
                            ELSE 0::numeric
                        END
                    )
                    FROM account_cash_transactions act
                    WHERE act.account_id = ac.id
                      AND act.transaction_date <= p_valuation_date
                ), 0)
                - COALESCE((
                    SELECT SUM(
                        public.convert_currency_amount_as_of_date(
                            tr.amount,
                            tr.currency,
                            ac.base_currency,
                            tr.transfer_date
                        )
                    )
                    FROM account_transfers tr
                    WHERE tr.from_account_id = ac.id
                      AND tr.transfer_date <= p_valuation_date
                ), 0)
                + COALESCE((
                    SELECT SUM(
                        public.convert_currency_amount_as_of_date(
                            tr.amount,
                            tr.currency,
                            ac.base_currency,
                            tr.transfer_date
                        )
                    )
                    FROM account_transfers tr
                    WHERE tr.to_account_id = ac.id
                      AND tr.transfer_date <= p_valuation_date
                ), 0)
        END
    FROM account_context ac;
$$;


--
-- Name: get_account_valuation_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_account_valuation_as_of_date(p_account_id bigint, p_valuation_date date) RETURNS TABLE(account_id bigint, account_name character varying, valuation_date date, securities_value numeric, cash_balance numeric, total_value numeric, currency character)
    LANGUAGE sql STABLE
    AS $$
    WITH account_securities_value AS (
        SELECT
            ase.account_id,
            COALESCE(
                SUM(
                    public.convert_currency_amount_as_of_date(
                        hv.quantity_held * pv.close_price,
                        pv.currency,
                        a.base_currency,
                        p_valuation_date
                    )
                ),
                0
            ) AS securities_value
        FROM account_securities ase
        JOIN accounts a ON a.id = ase.account_id
        JOIN get_security_holding_as_of_date(
            ase.id, p_valuation_date
        ) hv
            ON hv.account_security_id = ase.id
           AND hv.quantity_held <> 0
        JOIN get_security_price_as_of_date(
            ase.security_id, p_valuation_date
        ) pv
            ON pv.security_id = ase.security_id
        WHERE ase.account_id = p_account_id
        GROUP BY ase.account_id
    ),
    account_cash AS (
        SELECT
            a.id AS account_id,
            a.name AS account_name,
            a.base_currency AS currency,
            CASE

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

                    COALESCE(
                        (
                            SELECT
                                public.convert_currency_amount_as_of_date(
                                    w.cash_balance,
                                    w.currency,
                                    a.base_currency,
                                    p_valuation_date
                                )
                            FROM public.get_account_wallet_cash_as_of_date(
                                a.id, p_valuation_date
                            ) w
                        ),
                        (
                            SELECT SUM(
                                CASE
                                    WHEN act.transaction_type IN (
                                        'DEPOSIT', 'WITHDRAWAL', 'DIVIDEND'
                                    )
                                    THEN public.convert_currency_amount_as_of_date(
                                        CASE
                                            WHEN act.transaction_type = 'WITHDRAWAL'
                                                THEN -act.amount
                                            ELSE act.amount
                                        END,
                                        act.currency,
                                        a.base_currency,
                                        act.transaction_date
                                    )
                                    ELSE 0::numeric
                                END
                            )
                            FROM account_cash_transactions act
                            WHERE act.account_id = a.id
                              AND act.transaction_date <= p_valuation_date
                        )
                        - COALESCE((
                            SELECT SUM(
                                public.convert_currency_amount_as_of_date(
                                    tr.amount,
                                    tr.currency,
                                    a.base_currency,
                                    tr.transfer_date
                                )
                            )
                            FROM account_transfers tr
                            WHERE tr.from_account_id = a.id
                              AND tr.transfer_date <= p_valuation_date
                        ), 0)
                        + COALESCE((
                            SELECT SUM(
                                public.convert_currency_amount_as_of_date(
                                    tr.amount,
                                    tr.currency,
                                    a.base_currency,
                                    tr.transfer_date
                                )
                            )
                            FROM account_transfers tr
                            WHERE tr.to_account_id = a.id
                              AND tr.transfer_date <= p_valuation_date
                        ), 0)
                    )
                ELSE
                    COALESCE((
                        SELECT SUM(
                            CASE
                                WHEN act.transaction_type IN (
                                    'DEPOSIT', 'WITHDRAWAL', 'DIVIDEND'
                                )
                                THEN public.convert_currency_amount_as_of_date(
                                    CASE
                                        WHEN act.transaction_type = 'WITHDRAWAL'
                                            THEN -act.amount
                                        ELSE act.amount
                                    END,
                                    act.currency,
                                    a.base_currency,
                                    act.transaction_date
                                )
                                ELSE 0::numeric
                            END
                        )
                        FROM account_cash_transactions act
                        WHERE act.account_id = a.id
                          AND act.transaction_date <= p_valuation_date
                    ), 0)
                    - COALESCE((
                        SELECT SUM(
                            public.convert_currency_amount_as_of_date(
                                tr.amount,
                                tr.currency,
                                a.base_currency,
                                tr.transfer_date
                            )
                        )
                        FROM account_transfers tr
                        WHERE tr.from_account_id = a.id
                          AND tr.transfer_date <= p_valuation_date
                    ), 0)
                    + COALESCE((
                        SELECT SUM(
                            public.convert_currency_amount_as_of_date(
                                tr.amount,
                                tr.currency,
                                a.base_currency,
                                tr.transfer_date
                            )
                        )
                        FROM account_transfers tr
                        WHERE tr.to_account_id = a.id
                          AND tr.transfer_date <= p_valuation_date
                    ), 0)
            END AS cash_balance
        FROM accounts a
        WHERE a.id = p_account_id
    )
    SELECT
        ac.account_id,
        ac.account_name,
        p_valuation_date,
        COALESCE(asv.securities_value, 0),
        ac.cash_balance,
        COALESCE(asv.securities_value, 0) + ac.cash_balance,
        ac.currency
    FROM account_cash ac
    LEFT JOIN account_securities_value asv
        ON asv.account_id = ac.account_id;
$$;


--
-- Name: get_account_wallet_cash_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_account_wallet_cash_as_of_date(p_account_id bigint, p_valuation_date date) RETURNS TABLE(cash_balance numeric, currency character, balance_date date)
    LANGUAGE sql STABLE
    AS $$
    SELECT
        h.cash_balance,
        h.currency,
        h.balance_date
    FROM public.account_wallet_cash_history AS h
    WHERE h.account_id = p_account_id
      AND h.balance_date <= p_valuation_date
    ORDER BY h.balance_date DESC
    LIMIT 1;
$$;


--
-- Name: get_account_xirr_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_account_xirr_as_of_date(p_account_id bigint, p_valuation_date date) RETURNS numeric
    LANGUAGE plpgsql STABLE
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


--
-- Name: get_account_xirr_cash_flows_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_account_xirr_cash_flows_as_of_date(p_account_id bigint, p_valuation_date date) RETURNS TABLE(account_id bigint, entry_date date, amount numeric, entry_type character varying, origin character varying, reference character varying, description text, currency character)
    LANGUAGE sql STABLE
    AS $$

    -- Cash ledger flows remain the source for WALLET and other accounts.
    -- DIRECT_BANK accounts are excluded; their BUY/SELL flows are below.
    SELECT
        act.account_id,
        act.transaction_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN act.transaction_type = 'DEPOSIT'
                    THEN -act.amount
                WHEN act.transaction_type = 'WITHDRAWAL'
                    THEN act.amount
                WHEN act.transaction_type = 'DIVIDEND'
                    THEN act.amount
            END,
            act.currency,
            'INR'::CHAR(3),
            act.transaction_date
        ) AS amount,
        CASE
            WHEN act.transaction_type = 'DIVIDEND'
                THEN 'DIVIDEND'
            ELSE 'INVESTMENT'
        END::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('CASH_TXN-' || act.id)::VARCHAR(200) AS reference,
        (
            act.transaction_type || ' for ' || a.name
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM public.account_cash_transactions act
    JOIN public.accounts a
        ON a.id = act.account_id
    WHERE act.account_id = p_account_id
      AND COALESCE(a.funding_model, 'NOT_APPLICABLE') <> 'DIRECT_BANK'
      AND act.transaction_date <= p_valuation_date

    UNION ALL

    -- Direct-bank purchases are external investment outflows.
    -- Direct-bank sales/redemptions are external inflows.
    SELECT
        a.id AS account_id,
        st.transaction_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN st.transaction_type = 'BUY'
                    THEN -st.settlement_amount
                WHEN st.transaction_type = 'SELL'
                    THEN st.settlement_amount
            END,
            st.currency,
            'INR'::CHAR(3),
            st.transaction_date
        ) AS amount,
        'INVESTMENT'::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        COALESCE(
            st.reference,
            ('DIRECT-TRADE-' || st.id)::VARCHAR(200)
        )::VARCHAR(200) AS reference,
        (
            st.transaction_type || ' for ' || a.name
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM public.security_transactions st
    JOIN public.account_securities ase
        ON ase.id = st.account_security_id
    JOIN public.accounts a
        ON a.id = ase.account_id
    WHERE a.id = p_account_id
      AND a.funding_model = 'DIRECT_BANK'
      AND st.transaction_type IN ('BUY', 'SELL')
      AND st.transaction_date <= p_valuation_date

    UNION ALL

    -- Terminal account valuation closes the XIRR cash-flow series.
    SELECT
        av.account_id,
        av.valuation_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            av.total_value,
            av.currency,
            'INR'::CHAR(3),
            av.valuation_date
        ) AS amount,
        'VALUATION'::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('ACCOUNT-VALUATION-' || av.valuation_date)::VARCHAR(200)
            AS reference,
        (
            'Account market value of ' ||
            av.account_name ||
            ' as of ' ||
            av.valuation_date
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM public.get_account_valuation_as_of_date(
        p_account_id,
        p_valuation_date
    ) av;

$$;


--
-- Name: get_classification_valuation_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_classification_valuation_as_of_date(p_classification_id bigint, p_valuation_date date) RETURNS TABLE(classification_id bigint, classification_name character varying, valuation_date date, cost_value numeric, current_value numeric, unrealized_pnl numeric, currency character)
    LANGUAGE sql
    AS $$
    SELECT
        c.id AS classification_id,
        c.name AS classification_name,
        p_valuation_date AS valuation_date,

        COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    h.cost_basis,
                    p.currency,
                    'INR'::CHAR(3),
                    p_valuation_date
                )
            ),
            0
        )::NUMERIC(20,4) AS cost_value,

        COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    h.quantity_held * p.close_price,
                    p.currency,
                    'INR'::CHAR(3),
                    p_valuation_date
                )
            ),
            0
        )::NUMERIC(20,4) AS current_value,

        COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    h.quantity_held * p.close_price,
                    p.currency,
                    'INR'::CHAR(3),
                    p_valuation_date
                )
                -
                public.convert_currency_amount_as_of_date(
                    h.cost_basis,
                    p.currency,
                    'INR'::CHAR(3),
                    p_valuation_date
                )
            ),
            0
        )::NUMERIC(20,4) AS unrealized_pnl,

        'INR'::CHAR(3) AS currency

    FROM classifications c
    JOIN security_classifications sc
        ON sc.classification_id = c.id
    JOIN account_securities ase
        ON ase.security_id = sc.security_id
    JOIN get_security_holding_as_of_date(
        ase.id,
        p_valuation_date
    ) h
        ON h.account_security_id = ase.id
       AND h.quantity_held <> 0
    JOIN get_security_price_as_of_date(
        ase.security_id,
        p_valuation_date
    ) p
        ON p.security_id = ase.security_id
    WHERE c.id = p_classification_id
      AND NOT EXISTS (
          SELECT 1
          FROM classifications child
          WHERE child.parent_id = c.id
      )
    GROUP BY c.id, c.name;
$$;


--
-- Name: get_classification_xirr_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_classification_xirr_as_of_date(p_classification_id bigint, p_valuation_date date) RETURNS numeric
    LANGUAGE plpgsql STABLE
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


--
-- Name: get_classification_xirr_cash_flows_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_classification_xirr_cash_flows_as_of_date(p_classification_id bigint, p_valuation_date date) RETURNS TABLE(entry_date date, amount numeric, entry_type character varying, origin character varying, reference character varying, description text, currency character)
    LANGUAGE sql
    AS $$
    SELECT
        st.transaction_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN st.transaction_type = 'BUY'
                    THEN -st.settlement_amount
                WHEN st.transaction_type = 'SELL'
                    THEN st.settlement_amount
            END,
            st.currency,
            'INR'::CHAR(3),
            st.transaction_date
        ) AS amount,
        'INVESTMENT'::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('CLASSIFICATION-TXN-' || st.id)::VARCHAR(200) AS reference,
        (
            st.transaction_type || ' transaction for ' ||
            s.name || ' in ' || c.name
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM security_transactions st
    JOIN account_securities ase
        ON ase.id = st.account_security_id
    JOIN securities s
        ON s.id = ase.security_id
    JOIN security_classifications sc
        ON sc.security_id = ase.security_id
    JOIN classifications c
        ON c.id = sc.classification_id
    WHERE c.id = p_classification_id
      AND st.transaction_date <= p_valuation_date
      AND st.transaction_type IN ('BUY', 'SELL')

    UNION ALL

    SELECT
        v.valuation_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            v.current_value,
            v.currency,
            'INR'::CHAR(3),
            v.valuation_date
        ) AS amount,
        'VALUATION'::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('CLASSIFICATION-VALUATION-' ||
         v.valuation_date)::VARCHAR(200) AS reference,
        (
            'Market value of ' ||
            v.classification_name ||
            ' as of ' ||
            v.valuation_date
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM get_classification_valuation_as_of_date(
        p_classification_id,
        p_valuation_date
    ) v;
$$;


--
-- Name: get_current_portfolio_valuation_date(); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_current_portfolio_valuation_date() RETURNS date
    LANGUAGE sql
    AS $$
    SELECT COALESCE(
        MAX(sp.price_date),
        CURRENT_DATE
    )
    FROM security_prices sp
    JOIN account_securities ase
        ON ase.security_id = sp.security_id
    JOIN account_security_holdings h
        ON h.account_security_id = ase.id
    JOIN accounts a
        ON a.id = ase.account_id
    WHERE a.account_role = 'PORTFOLIO'
      AND h.quantity_held <> 0;
$$;


--
-- Name: get_fx_rate_as_of_date(character, character, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_fx_rate_as_of_date(p_from_currency character, p_to_currency character, p_valuation_date date) RETURNS numeric
    LANGUAGE sql STABLE
    AS $$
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
$$;


--
-- Name: FUNCTION get_fx_rate_as_of_date(p_from_currency character, p_to_currency character, p_valuation_date date); Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON FUNCTION public.get_fx_rate_as_of_date(p_from_currency character, p_to_currency character, p_valuation_date date) IS 'Returns the historical FX conversion rate using the latest available close on or before the valuation date. Returns 1 for identical currencies and NULL when no rate exists.';


--
-- Name: get_security_holding_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_security_holding_as_of_date(p_account_security_id bigint, p_valuation_date date) RETURNS TABLE(account_security_id bigint, quantity_held numeric, cost_basis numeric, average_cost numeric)
    LANGUAGE sql
    AS $$
    SELECT
        c.account_security_id,
        c.quantity_held,
        c.cost_basis,
        CASE
            WHEN c.quantity_held <> 0
            THEN c.cost_basis / c.quantity_held
            ELSE NULL
        END AS average_cost
    FROM account_security_transaction_calculations c
    WHERE c.account_security_id = p_account_security_id
      AND c.transaction_date <= p_valuation_date
    ORDER BY c.transaction_date DESC, c.transaction_id DESC
    LIMIT 1;
$$;


--
-- Name: get_security_price_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_security_price_as_of_date(p_security_id bigint, p_valuation_date date) RETURNS TABLE(security_id bigint, price_date date, close_price numeric, currency character)
    LANGUAGE sql
    AS $$
    SELECT
        sp.security_id,
        sp.price_date,
        sp.close_price,
        sp.currency
    FROM security_prices sp
    WHERE sp.security_id = p_security_id
      AND sp.price_date <= p_valuation_date
    ORDER BY sp.price_date DESC
    LIMIT 1;
$$;


--
-- Name: get_security_valuation_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_security_valuation_as_of_date(p_account_security_id bigint, p_valuation_date date) RETURNS TABLE(account_security_id bigint, security_id bigint, security_name character varying, valuation_date date, quantity_held numeric, cost_basis numeric, price_date date, price numeric, current_value numeric, unrealized_pnl numeric)
    LANGUAGE sql
    AS $$
    SELECT
        h.account_security_id,
        ase.security_id,
        s.name AS security_name,
        p_valuation_date AS valuation_date,
        h.quantity_held,
        h.cost_basis,
        p.price_date,
        p.close_price AS price,
        h.quantity_held * p.close_price AS current_value,
        (h.quantity_held * p.close_price) - h.cost_basis AS unrealized_pnl
    FROM get_security_holding_as_of_date(
        p_account_security_id,
        p_valuation_date
    ) h
    JOIN account_securities ase
        ON ase.id = h.account_security_id
    JOIN securities s
        ON s.id = ase.security_id
    JOIN get_security_price_as_of_date(
        ase.security_id,
        p_valuation_date
    ) p
        ON p.security_id = ase.security_id
    WHERE h.quantity_held <> 0;
$$;


--
-- Name: get_security_xirr_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_security_xirr_as_of_date(p_account_security_id bigint, p_valuation_date date) RETURNS numeric
    LANGUAGE plpgsql
    AS $$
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
$$;


--
-- Name: get_security_xirr_cash_flows_as_of_date(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_security_xirr_cash_flows_as_of_date(p_account_security_id bigint, p_valuation_date date) RETURNS TABLE(account_security_id bigint, entry_date date, amount numeric, entry_type character varying, origin character varying, reference character varying, description text, currency character)
    LANGUAGE sql
    AS $$
    SELECT st.account_security_id, st.transaction_date,
           CASE WHEN st.transaction_type='BUY' THEN -st.settlement_amount
                WHEN st.transaction_type='SELL' THEN st.settlement_amount END,
           'INVESTMENT'::varchar(30), 'GENERATED'::varchar(20),
           ('SECURITY_TXN-'||st.id)::varchar(200),
           (st.transaction_type||' transaction for '||s.name)::text, st.currency
    FROM public.security_transactions st
    JOIN public.account_securities ase ON ase.id=st.account_security_id
    JOIN public.securities s ON s.id=ase.security_id
    WHERE st.account_security_id=p_account_security_id
      AND st.transaction_date<=p_valuation_date
      AND st.transaction_type IN ('BUY','SELL')
      AND NOT EXISTS (
          SELECT 1 FROM public.security_transactions es
          WHERE es.account_security_id=p_account_security_id
            AND es.transaction_type='ESOP_GRANT'
            AND es.transaction_date<=p_valuation_date
      )
    UNION ALL
    SELECT st.account_security_id, da.transaction_date,
           CASE WHEN st.transaction_type='DEMERGER_OUT' THEN da.allocated_cost_basis
                WHEN st.transaction_type='DEMERGER_IN' THEN -da.allocated_cost_basis END,
           'INVESTMENT'::varchar(30), 'GENERATED'::varchar(20),
           ('DEMERGER-'||da.id||CASE WHEN st.transaction_type='DEMERGER_OUT'
                THEN '-PARENT' ELSE '-RESULTING' END)::varchar(200),
           CASE WHEN st.transaction_type='DEMERGER_OUT'
                THEN ('Demerger cost allocation retained by '||s.name)::text
                ELSE ('Demerger cost allocation received by '||s.name)::text END,
           st.currency
    FROM public.security_transactions st
    JOIN public.security_demerger_actions da ON da.id=st.demerger_action_id
    JOIN public.account_securities ase ON ase.id=st.account_security_id
    JOIN public.securities s ON s.id=ase.security_id
    WHERE st.account_security_id=p_account_security_id
      AND da.transaction_date<=p_valuation_date
      AND st.transaction_type IN ('DEMERGER_OUT','DEMERGER_IN')
      AND NOT EXISTS (
          SELECT 1 FROM public.security_transactions es
          WHERE es.account_security_id=p_account_security_id
            AND es.transaction_type='ESOP_GRANT'
            AND es.transaction_date<=p_valuation_date
      )
    UNION ALL
    SELECT v.account_security_id, v.valuation_date, v.current_value,
           'VALUATION'::varchar(30), 'GENERATED'::varchar(20),
           ('VALUATION-'||v.valuation_date)::varchar(200),
           ('Market value of '||v.security_name||' as of '||v.valuation_date)::text,
           s.currency
    FROM public.get_security_valuation_as_of_date(
        p_account_security_id,p_valuation_date
    ) v
    JOIN public.securities s ON s.id=v.security_id
    WHERE NOT EXISTS (
        SELECT 1 FROM public.security_transactions es
        WHERE es.account_security_id=p_account_security_id
          AND es.transaction_type='ESOP_GRANT'
          AND es.transaction_date<=p_valuation_date
    );
$$;


--
-- Name: get_security_xirr_valuation_flow(bigint, date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_security_xirr_valuation_flow(p_account_security_id bigint, p_valuation_date date) RETURNS TABLE(account_security_id bigint, security_id bigint, security_name character varying, entry_date date, amount numeric, entry_type character varying, origin character varying, reference character varying, description text, currency character)
    LANGUAGE sql
    AS $$
    SELECT h.account_security_id, h.security_id, h.security_name,
           p_valuation_date, v.current_value, 'VALUATION'::varchar(30),
           'GENERATED'::varchar(20), ('VALUATION-'||p_valuation_date)::varchar(200),
           ('Market value of '||h.security_name||' as of '||p_valuation_date)::text,
           h.currency
    FROM public.account_security_valuations v
    JOIN public.account_security_holdings h
      ON h.account_security_id=v.account_security_id
    WHERE h.account_security_id=p_account_security_id
      AND h.quantity_held<>0 AND v.current_value IS NOT NULL
      AND NOT EXISTS (
          SELECT 1 FROM public.security_transactions es
          WHERE es.account_security_id=p_account_security_id
            AND es.transaction_type='ESOP_GRANT'
            AND es.transaction_date<=p_valuation_date
      );
$$;


--
-- Name: get_total_portfolio_valuation_as_of_date(date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_total_portfolio_valuation_as_of_date(p_valuation_date date) RETURNS TABLE(valuation_date date, securities_value numeric, cash_balance numeric, total_value numeric, currency character)
    LANGUAGE sql STABLE
    AS $$
    WITH portfolio_accounts AS (
        SELECT id, base_currency
        FROM accounts
        WHERE account_role = 'PORTFOLIO'
          AND is_active = TRUE
    ),
    security_values AS (
        SELECT COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    hv.quantity_held * pv.close_price,
                    pv.currency,
                    'INR',
                    p_valuation_date
                )
            ),
            0
        ) AS securities_value
        FROM account_securities ase
        JOIN portfolio_accounts pa ON pa.id = ase.account_id
        JOIN get_security_holding_as_of_date(
            ase.id, p_valuation_date
        ) hv
            ON hv.account_security_id = ase.id
           AND hv.quantity_held <> 0
        JOIN get_security_price_as_of_date(
            ase.security_id, p_valuation_date
        ) pv
            ON pv.security_id = ase.security_id
    ),
    cash_per_account AS (
        SELECT
            pa.id AS account_id,
            pa.base_currency,
            CASE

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

                    COALESCE(
                        (
                            SELECT
                                public.convert_currency_amount_as_of_date(
                                    w.cash_balance,
                                    w.currency,
                                    pa.base_currency,
                                    p_valuation_date
                                )
                            FROM public.get_account_wallet_cash_as_of_date(
                                pa.id, p_valuation_date
                            ) w
                        ),
                        (
                            SELECT SUM(
                                CASE
                                    WHEN act.transaction_type IN (
                                        'DEPOSIT', 'WITHDRAWAL', 'DIVIDEND'
                                    )
                                    THEN public.convert_currency_amount_as_of_date(
                                        CASE
                                            WHEN act.transaction_type = 'WITHDRAWAL'
                                                THEN -act.amount
                                            ELSE act.amount
                                        END,
                                        act.currency,
                                        pa.base_currency,
                                        act.transaction_date
                                    )
                                    ELSE 0::numeric
                                END
                            )
                            FROM account_cash_transactions act
                            WHERE act.account_id = pa.id
                              AND act.transaction_date <= p_valuation_date
                        )
                        - COALESCE((
                            SELECT SUM(
                                public.convert_currency_amount_as_of_date(
                                    tr.amount,
                                    tr.currency,
                                    pa.base_currency,
                                    tr.transfer_date
                                )
                            )
                            FROM account_transfers tr
                            WHERE tr.from_account_id = pa.id
                              AND tr.transfer_date <= p_valuation_date
                        ), 0)
                        + COALESCE((
                            SELECT SUM(
                                public.convert_currency_amount_as_of_date(
                                    tr.amount,
                                    tr.currency,
                                    pa.base_currency,
                                    tr.transfer_date
                                )
                            )
                            FROM account_transfers tr
                            WHERE tr.to_account_id = pa.id
                              AND tr.transfer_date <= p_valuation_date
                        ), 0)
                    )
                ELSE
                    COALESCE((
                        SELECT SUM(
                            CASE
                                WHEN act.transaction_type IN (
                                    'DEPOSIT', 'WITHDRAWAL', 'DIVIDEND'
                                )
                                THEN public.convert_currency_amount_as_of_date(
                                    CASE
                                        WHEN act.transaction_type = 'WITHDRAWAL'
                                            THEN -act.amount
                                        ELSE act.amount
                                    END,
                                    act.currency,
                                    pa.base_currency,
                                    act.transaction_date
                                )
                                ELSE 0::numeric
                            END
                        )
                        FROM account_cash_transactions act
                        WHERE act.account_id = pa.id
                          AND act.transaction_date <= p_valuation_date
                    ), 0)
                    - COALESCE((
                        SELECT SUM(
                            public.convert_currency_amount_as_of_date(
                                tr.amount,
                                tr.currency,
                                pa.base_currency,
                                tr.transfer_date
                            )
                        )
                        FROM account_transfers tr
                        WHERE tr.from_account_id = pa.id
                          AND tr.transfer_date <= p_valuation_date
                    ), 0)
                    + COALESCE((
                        SELECT SUM(
                            public.convert_currency_amount_as_of_date(
                                tr.amount,
                                tr.currency,
                                pa.base_currency,
                                tr.transfer_date
                            )
                        )
                        FROM account_transfers tr
                        WHERE tr.to_account_id = pa.id
                          AND tr.transfer_date <= p_valuation_date
                    ), 0)
            END AS cash_balance
        FROM portfolio_accounts pa
    ),
    cash_values AS (
        SELECT COALESCE(
            SUM(
                public.convert_currency_amount_as_of_date(
                    cpa.cash_balance,
                    cpa.base_currency,
                    'INR',
                    p_valuation_date
                )
            ),
            0
        ) AS cash_balance
        FROM cash_per_account cpa
    )
    SELECT
        p_valuation_date,
        sv.securities_value,
        cv.cash_balance,
        sv.securities_value + cv.cash_balance,
        'INR'::CHAR(3)
    FROM security_values sv
    CROSS JOIN cash_values cv;
$$;


--
-- Name: get_total_portfolio_xirr_as_of_date(date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_total_portfolio_xirr_as_of_date(p_valuation_date date) RETURNS numeric
    LANGUAGE plpgsql
    AS $$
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
    FROM get_total_portfolio_xirr_cash_flows_as_of_date(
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
                -((entry_date - v_base_date) / 365.0) *
                amount /
                POWER(
                    1 + v_rate,
                    ((entry_date - v_base_date) / 365.0) + 1
                )
            )
        INTO v_npv, v_derivative
        FROM get_total_portfolio_xirr_cash_flows_as_of_date(
            p_valuation_date
        );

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
$$;


--
-- Name: get_total_portfolio_xirr_cash_flows_as_of_date(date); Type: FUNCTION; Schema: public; Owner: -
--

CREATE FUNCTION public.get_total_portfolio_xirr_cash_flows_as_of_date(p_valuation_date date) RETURNS TABLE(entry_date date, amount numeric, entry_type character varying, origin character varying, reference character varying, description text, currency character)
    LANGUAGE sql STABLE
    AS $$

    -- Cash-ledger flows for wallet-funded brokers, banks and other
    -- portfolio accounts. Direct-bank brokers are excluded here.
    SELECT
        act.transaction_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN act.transaction_type = 'DEPOSIT'
                    THEN -act.amount
                WHEN act.transaction_type = 'WITHDRAWAL'
                    THEN act.amount
                WHEN act.transaction_type = 'DIVIDEND'
                    THEN act.amount
            END,
            act.currency,
            'INR'::CHAR(3),
            act.transaction_date
        ) AS amount,
        CASE
            WHEN act.transaction_type = 'DIVIDEND'
                THEN 'DIVIDEND'
            ELSE 'INVESTMENT'
        END::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('PORTFOLIO-CASH-TXN-' || act.id)::VARCHAR(200) AS reference,
        (
            act.transaction_type || ' for ' || a.name
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM public.account_cash_transactions act
    JOIN public.accounts a
        ON a.id = act.account_id
    WHERE a.account_role = 'PORTFOLIO'
      AND a.is_active = TRUE
      AND COALESCE(a.funding_model, 'NOT_APPLICABLE') <> 'DIRECT_BANK'
      AND act.transaction_date <= p_valuation_date

    UNION ALL

    -- Direct-bank-funded security purchases and sales are external flows.
    SELECT
        st.transaction_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            CASE
                WHEN st.transaction_type = 'BUY'
                    THEN -st.settlement_amount
                WHEN st.transaction_type = 'SELL'
                    THEN st.settlement_amount
            END,
            st.currency,
            'INR'::CHAR(3),
            st.transaction_date
        ) AS amount,
        'INVESTMENT'::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        COALESCE(
            st.reference,
            ('PORTFOLIO-DIRECT-TRADE-' || st.id)::VARCHAR(200)
        )::VARCHAR(200) AS reference,
        (
            st.transaction_type || ' for ' || a.name
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM public.security_transactions st
    JOIN public.account_securities ase
        ON ase.id = st.account_security_id
    JOIN public.accounts a
        ON a.id = ase.account_id
    WHERE a.account_role = 'PORTFOLIO'
      AND a.is_active = TRUE
      AND a.funding_model = 'DIRECT_BANK'
      AND st.transaction_type IN ('BUY', 'SELL')
      AND st.transaction_date <= p_valuation_date

    UNION ALL

    -- Terminal total portfolio valuation closes the XIRR series.
    SELECT
        v.valuation_date AS entry_date,
        public.convert_currency_amount_as_of_date(
            v.total_value,
            v.currency,
            'INR'::CHAR(3),
            v.valuation_date
        ) AS amount,
        'VALUATION'::VARCHAR(30) AS entry_type,
        'GENERATED'::VARCHAR(20) AS origin,
        ('PORTFOLIO-VALUATION-' || v.valuation_date)::VARCHAR(200)
            AS reference,
        (
            'Total portfolio market value as of ' ||
            v.valuation_date
        )::TEXT AS description,
        'INR'::CHAR(3) AS currency
    FROM public.get_total_portfolio_valuation_as_of_date(
        p_valuation_date
    ) v;

$$;


SET default_tablespace = '';

SET default_table_access_method = heap;

--
-- Name: account_balance_snapshots; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.account_balance_snapshots (
    id bigint NOT NULL,
    account_id bigint NOT NULL,
    balance_date date NOT NULL,
    balance numeric(20,4) NOT NULL,
    currency character(3) DEFAULT 'INR'::bpchar NOT NULL,
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    samiran_balance numeric(20,2),
    sukhada_balance numeric(20,2),
    CONSTRAINT chk_account_balance_snapshots_individual_nonnegative CHECK ((((samiran_balance IS NULL) OR (samiran_balance >= (0)::numeric)) AND ((sukhada_balance IS NULL) OR (sukhada_balance >= (0)::numeric)))),
    CONSTRAINT chk_account_balance_snapshots_non_negative CHECK ((balance >= (0)::numeric))
);


--
-- Name: account_balance_snapshots_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.account_balance_snapshots ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.account_balance_snapshots_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: account_bank_balance_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.account_bank_balance_history (
    account_id bigint NOT NULL,
    balance_date date NOT NULL,
    balance numeric(20,4),
    global_market_balance numeric(20,4),
    indian_market_balance numeric(20,4),
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT account_bank_balance_history_nonnegative_ck CHECK ((((balance IS NULL) OR (balance >= (0)::numeric)) AND ((global_market_balance IS NULL) OR (global_market_balance >= (0)::numeric)) AND ((indian_market_balance IS NULL) OR (indian_market_balance >= (0)::numeric)))),
    CONSTRAINT account_bank_balance_history_shape_ck CHECK ((((balance IS NOT NULL) AND (global_market_balance IS NULL) AND (indian_market_balance IS NULL)) OR ((balance IS NULL) AND (global_market_balance IS NOT NULL) AND (indian_market_balance IS NOT NULL))))
);


--
-- Name: TABLE account_bank_balance_history; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.account_bank_balance_history IS 'User-entered bank balance snapshots. Snapshots are valuation baselines, not XIRR cash flows.';


--
-- Name: COLUMN account_bank_balance_history.balance; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.account_bank_balance_history.balance IS 'Total balance for a bank account with a single balance field, such as Kotak Bank.';


--
-- Name: COLUMN account_bank_balance_history.global_market_balance; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.account_bank_balance_history.global_market_balance IS 'SBI balance earmarked for global-market investments.';


--
-- Name: COLUMN account_bank_balance_history.indian_market_balance; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.account_bank_balance_history.indian_market_balance IS 'SBI balance earmarked for Indian-market investments.';


--
-- Name: account_cash_transactions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.account_cash_transactions (
    id bigint NOT NULL,
    account_id bigint NOT NULL,
    transaction_date date NOT NULL,
    transaction_type character varying(30) NOT NULL,
    amount numeric(20,4) NOT NULL,
    currency character(3) NOT NULL,
    description text,
    reference character varying(200),
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_account_cash_transactions_type CHECK (((transaction_type)::text = ANY ((ARRAY['DEPOSIT'::character varying, 'WITHDRAWAL'::character varying, 'DIVIDEND'::character varying])::text[])))
);


--
-- Name: account_transfers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.account_transfers (
    id bigint NOT NULL,
    transfer_date date NOT NULL,
    from_account_id bigint NOT NULL,
    to_account_id bigint NOT NULL,
    amount numeric(20,4) NOT NULL,
    currency character(3) DEFAULT 'INR'::bpchar NOT NULL,
    reference character varying(200),
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_account_transfers_different_accounts CHECK ((from_account_id <> to_account_id)),
    CONSTRAINT chk_account_transfers_positive_amount CHECK ((amount > (0)::numeric))
);


--
-- Name: account_wallet_cash; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.account_wallet_cash (
    account_id bigint NOT NULL,
    cash_balance numeric(20,2) DEFAULT 0.00 NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    currency character(3) NOT NULL,
    CONSTRAINT chk_account_wallet_cash_allowed_account CHECK ((account_id = ANY (ARRAY[(1)::bigint, (2)::bigint]))),
    CONSTRAINT chk_account_wallet_cash_currency CHECK ((currency ~ '^[A-Z]{3}$'::text)),
    CONSTRAINT chk_account_wallet_cash_nonnegative CHECK ((cash_balance >= (0)::numeric))
);


--
-- Name: COLUMN account_wallet_cash.currency; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.account_wallet_cash.currency IS 'Native currency in which this wallet cash balance is denominated';


--
-- Name: accounts; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.accounts (
    id bigint NOT NULL,
    name character varying(100) NOT NULL,
    account_type character varying(50) NOT NULL,
    base_currency character(3) DEFAULT 'INR'::bpchar NOT NULL,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    account_role character varying(20) NOT NULL,
    funding_model character varying(20) DEFAULT 'NOT_APPLICABLE'::character varying NOT NULL,
    CONSTRAINT accounts_funding_model_allowed_check CHECK (((funding_model)::text = ANY ((ARRAY['WALLET'::character varying, 'DIRECT_BANK'::character varying, 'NOT_APPLICABLE'::character varying])::text[]))),
    CONSTRAINT chk_accounts_account_role CHECK (((account_role)::text = ANY ((ARRAY['PORTFOLIO'::character varying, 'BALANCE_ONLY'::character varying])::text[])))
);


--
-- Name: account_cash_balances; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.account_cash_balances AS
 SELECT a.id AS account_id,
    a.name AS account_name,
    a.base_currency AS currency,
        CASE
            WHEN (a.id = ANY (ARRAY[(1)::bigint, (2)::bigint])) THEN COALESCE(w.cash_balance, 0.00)
            ELSE ((COALESCE(cash.total_cash, 0.00) - COALESCE(transfers_out.total_out, 0.00)) + COALESCE(transfers_in.total_in, 0.00))
        END AS cash_balance
   FROM ((((public.accounts a
     LEFT JOIN public.account_wallet_cash w ON ((w.account_id = a.id)))
     LEFT JOIN ( SELECT account_cash_transactions.account_id,
            sum(
                CASE
                    WHEN ((account_cash_transactions.transaction_type)::text = 'DEPOSIT'::text) THEN account_cash_transactions.amount
                    WHEN ((account_cash_transactions.transaction_type)::text = 'WITHDRAWAL'::text) THEN (- account_cash_transactions.amount)
                    WHEN ((account_cash_transactions.transaction_type)::text = 'DIVIDEND'::text) THEN account_cash_transactions.amount
                    ELSE 0.00
                END) AS total_cash
           FROM public.account_cash_transactions
          GROUP BY account_cash_transactions.account_id) cash ON ((cash.account_id = a.id)))
     LEFT JOIN ( SELECT account_transfers.from_account_id AS account_id,
            sum(account_transfers.amount) AS total_out
           FROM public.account_transfers
          GROUP BY account_transfers.from_account_id) transfers_out ON ((transfers_out.account_id = a.id)))
     LEFT JOIN ( SELECT account_transfers.to_account_id AS account_id,
            sum(account_transfers.amount) AS total_in
           FROM public.account_transfers
          GROUP BY account_transfers.to_account_id) transfers_in ON ((transfers_in.account_id = a.id)));


--
-- Name: account_cash_transactions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.account_cash_transactions ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.account_cash_transactions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: account_securities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.account_securities (
    id bigint NOT NULL,
    account_id bigint NOT NULL,
    security_id bigint NOT NULL,
    broker_symbol character varying(100),
    broker_security_id character varying(100),
    opened_on date,
    closed_on date,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: security_demerger_actions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.security_demerger_actions (
    id bigint NOT NULL,
    account_id bigint NOT NULL,
    parent_account_security_id bigint NOT NULL,
    resulting_account_security_id bigint NOT NULL,
    transaction_date date NOT NULL,
    parent_shares numeric(20,6) NOT NULL,
    resulting_shares numeric(20,6) NOT NULL,
    cost_allocation_percent numeric(7,4) NOT NULL,
    allocated_cost_basis numeric(20,2) NOT NULL,
    reference character varying(200),
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    resulting_quantity_override numeric(20,6),
    CONSTRAINT chk_security_demerger_actions_allocated_cost CHECK ((allocated_cost_basis >= (0)::numeric)),
    CONSTRAINT chk_security_demerger_actions_allocation CHECK (((cost_allocation_percent > (0)::numeric) AND (cost_allocation_percent <= (100)::numeric))),
    CONSTRAINT chk_security_demerger_actions_distinct CHECK ((parent_account_security_id <> resulting_account_security_id)),
    CONSTRAINT chk_security_demerger_actions_ratio CHECK (((parent_shares > (0)::numeric) AND (resulting_shares > (0)::numeric))),
    CONSTRAINT chk_security_demerger_resulting_quantity_override CHECK (((resulting_quantity_override IS NULL) OR (resulting_quantity_override > (0)::numeric)))
);


--
-- Name: TABLE security_demerger_actions; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.security_demerger_actions IS 'Canonical grouped record for a demerger between two account-security holdings.';


--
-- Name: COLUMN security_demerger_actions.parent_shares; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.security_demerger_actions.parent_shares IS 'Parent-share denominator in the announced parent-to-resulting share ratio.';


--
-- Name: COLUMN security_demerger_actions.resulting_shares; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.security_demerger_actions.resulting_shares IS 'Resulting-share numerator in the announced parent-to-resulting share ratio.';


--
-- Name: COLUMN security_demerger_actions.cost_allocation_percent; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.security_demerger_actions.cost_allocation_percent IS 'Official company-disclosed percentage of parent cost basis allocated to the resulting security.';


--
-- Name: COLUMN security_demerger_actions.allocated_cost_basis; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.security_demerger_actions.allocated_cost_basis IS 'Currency-rounded cost basis transferred from the parent holding to the resulting holding.';


--
-- Name: COLUMN security_demerger_actions.resulting_quantity_override; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.security_demerger_actions.resulting_quantity_override IS 'Optional actual resulting quantity credited when fractional entitlement is excluded. Must be positive and must not exceed the ratio-derived entitlement.';


--
-- Name: security_transactions; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.security_transactions (
    id bigint NOT NULL,
    account_security_id bigint NOT NULL,
    transaction_date date NOT NULL,
    transaction_type character varying(20) NOT NULL,
    quantity numeric(20,6),
    price numeric(20,8),
    settlement_amount numeric(20,2),
    currency character(3) NOT NULL,
    reference character varying(200),
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    corporate_action_from numeric(20,6),
    corporate_action_to numeric(20,6),
    demerger_action_id bigint,
    CONSTRAINT chk_security_transactions_corporate_action CHECK (((((transaction_type)::text = ANY ((ARRAY['BUY'::character varying, 'SELL'::character varying, 'DEMERGER_OUT'::character varying, 'DEMERGER_IN'::character varying, 'ESOP_GRANT'::character varying])::text[])) AND (corporate_action_from IS NULL) AND (corporate_action_to IS NULL)) OR (((transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying])::text[])) AND (corporate_action_from IS NOT NULL) AND (corporate_action_to IS NOT NULL) AND (corporate_action_from > (0)::numeric) AND (corporate_action_to > (0)::numeric)))),
    CONSTRAINT chk_security_transactions_demerger_link CHECK (((((transaction_type)::text = ANY ((ARRAY['DEMERGER_OUT'::character varying, 'DEMERGER_IN'::character varying])::text[])) AND (demerger_action_id IS NOT NULL)) OR (((transaction_type)::text = ANY ((ARRAY['BUY'::character varying, 'SELL'::character varying, 'BONUS'::character varying, 'SPLIT'::character varying, 'ESOP_GRANT'::character varying])::text[])) AND (demerger_action_id IS NULL)))),
    CONSTRAINT chk_security_transactions_price CHECK (((price IS NULL) OR (price >= (0)::numeric))),
    CONSTRAINT chk_security_transactions_quantity CHECK ((quantity > (0)::numeric)),
    CONSTRAINT chk_security_transactions_quantity_by_type CHECK (((((transaction_type)::text = ANY ((ARRAY['BUY'::character varying, 'SELL'::character varying, 'DEMERGER_IN'::character varying, 'ESOP_GRANT'::character varying])::text[])) AND (quantity IS NOT NULL) AND (quantity > (0)::numeric)) OR (((transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying, 'DEMERGER_OUT'::character varying])::text[])) AND (quantity IS NULL)))),
    CONSTRAINT chk_security_transactions_settlement CHECK (((settlement_amount IS NULL) OR (settlement_amount >= (0)::numeric))),
    CONSTRAINT chk_security_transactions_trade_values CHECK (((((transaction_type)::text = ANY ((ARRAY['BUY'::character varying, 'SELL'::character varying])::text[])) AND (price IS NOT NULL) AND (settlement_amount IS NOT NULL)) OR (((transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying, 'DEMERGER_OUT'::character varying, 'DEMERGER_IN'::character varying, 'ESOP_GRANT'::character varying])::text[])) AND (price IS NULL) AND (settlement_amount IS NULL)))),
    CONSTRAINT chk_security_transactions_type CHECK (((transaction_type)::text = ANY ((ARRAY['BUY'::character varying, 'SELL'::character varying, 'BONUS'::character varying, 'SPLIT'::character varying, 'DEMERGER_OUT'::character varying, 'DEMERGER_IN'::character varying, 'ESOP_GRANT'::character varying])::text[])))
);


--
-- Name: account_security_transaction_calculations; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.account_security_transaction_calculations AS
 WITH RECURSIVE ordered_transactions AS (
         SELECT st.id AS transaction_id,
            st.account_security_id,
            st.transaction_date,
            st.transaction_type,
            st.quantity,
            st.price,
            st.settlement_amount,
            st.currency,
            st.corporate_action_from,
            st.corporate_action_to,
            st.demerger_action_id,
            da.allocated_cost_basis AS demerger_cost_basis,
            row_number() OVER (PARTITION BY st.account_security_id ORDER BY st.transaction_date, st.id) AS transaction_sequence
           FROM (public.security_transactions st
             LEFT JOIN public.security_demerger_actions da ON ((da.id = st.demerger_action_id)))
        ), calculated AS (
         SELECT ot.transaction_id,
            ot.account_security_id,
            ot.transaction_date,
            ot.transaction_type,
            ot.quantity,
            ot.price,
            ot.settlement_amount,
            ot.currency,
            ot.corporate_action_from,
            ot.corporate_action_to,
            ot.transaction_sequence,
                CASE
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BUY'::character varying, 'ESOP_GRANT'::character varying, 'DEMERGER_IN'::character varying])::text[])) THEN ot.quantity
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (- ot.quantity)
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying, 'DEMERGER_OUT'::character varying])::text[])) THEN (0)::numeric
                    ELSE NULL::numeric
                END AS quantity_change,
                CASE
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN COALESCE(ot.settlement_amount, (0)::numeric)
                    WHEN ((ot.transaction_type)::text = 'DEMERGER_IN'::text) THEN ot.demerger_cost_basis
                    WHEN ((ot.transaction_type)::text = 'DEMERGER_OUT'::text) THEN (- ot.demerger_cost_basis)
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['SELL'::character varying, 'BONUS'::character varying, 'SPLIT'::character varying, 'ESOP_GRANT'::character varying])::text[])) THEN (0)::numeric
                    ELSE NULL::numeric
                END AS cost_change,
                CASE
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BUY'::character varying, 'ESOP_GRANT'::character varying, 'DEMERGER_IN'::character varying])::text[])) THEN ot.quantity
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (- ot.quantity)
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying, 'DEMERGER_OUT'::character varying])::text[])) THEN (0)::numeric
                    ELSE NULL::numeric
                END AS quantity_held,
                CASE
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN COALESCE(ot.settlement_amount, (0)::numeric)
                    WHEN ((ot.transaction_type)::text = 'DEMERGER_IN'::text) THEN ot.demerger_cost_basis
                    WHEN ((ot.transaction_type)::text = 'DEMERGER_OUT'::text) THEN (- ot.demerger_cost_basis)
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['SELL'::character varying, 'BONUS'::character varying, 'SPLIT'::character varying, 'ESOP_GRANT'::character varying])::text[])) THEN (0)::numeric
                    ELSE NULL::numeric
                END AS cost_basis
           FROM ordered_transactions ot
          WHERE (ot.transaction_sequence = 1)
        UNION ALL
         SELECT ot.transaction_id,
            ot.account_security_id,
            ot.transaction_date,
            ot.transaction_type,
            ot.quantity,
            ot.price,
            ot.settlement_amount,
            ot.currency,
            ot.corporate_action_from,
            ot.corporate_action_to,
            ot.transaction_sequence,
                CASE
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BUY'::character varying, 'ESOP_GRANT'::character varying, 'DEMERGER_IN'::character varying])::text[])) THEN ot.quantity
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (- ot.quantity)
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying])::text[])) THEN (((c.quantity_held * ot.corporate_action_to) / ot.corporate_action_from) - c.quantity_held)
                    WHEN ((ot.transaction_type)::text = 'DEMERGER_OUT'::text) THEN (0)::numeric
                    ELSE NULL::numeric
                END AS quantity_change,
                CASE
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN COALESCE(ot.settlement_amount, (0)::numeric)
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (- (
                    CASE
                        WHEN (c.quantity_held <> (0)::numeric) THEN (c.cost_basis / c.quantity_held)
                        ELSE (0)::numeric
                    END * ot.quantity))
                    WHEN ((ot.transaction_type)::text = 'DEMERGER_OUT'::text) THEN (- ot.demerger_cost_basis)
                    WHEN ((ot.transaction_type)::text = 'DEMERGER_IN'::text) THEN ot.demerger_cost_basis
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying, 'ESOP_GRANT'::character varying])::text[])) THEN (0)::numeric
                    ELSE NULL::numeric
                END AS cost_change,
                CASE
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN (c.quantity_held + ot.quantity)
                    WHEN ((ot.transaction_type)::text = 'ESOP_GRANT'::text) THEN (c.quantity_held + ot.quantity)
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (c.quantity_held - ot.quantity)
                    WHEN ((ot.transaction_type)::text = 'BONUS'::text) THEN ((c.quantity_held * (ot.corporate_action_from + ot.corporate_action_to)) / ot.corporate_action_from)
                    WHEN ((ot.transaction_type)::text = 'SPLIT'::text) THEN ((c.quantity_held * ot.corporate_action_to) / ot.corporate_action_from)
                    WHEN ((ot.transaction_type)::text = 'DEMERGER_IN'::text) THEN (c.quantity_held + ot.quantity)
                    WHEN ((ot.transaction_type)::text = 'DEMERGER_OUT'::text) THEN c.quantity_held
                    ELSE NULL::numeric
                END AS quantity_held,
                CASE
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN (c.cost_basis + COALESCE(ot.settlement_amount, (0)::numeric))
                    WHEN ((ot.transaction_type)::text = 'ESOP_GRANT'::text) THEN c.cost_basis
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (c.cost_basis - (
                    CASE
                        WHEN (c.quantity_held <> (0)::numeric) THEN (c.cost_basis / c.quantity_held)
                        ELSE (0)::numeric
                    END * ot.quantity))
                    WHEN ((ot.transaction_type)::text = 'DEMERGER_OUT'::text) THEN (c.cost_basis - ot.demerger_cost_basis)
                    WHEN ((ot.transaction_type)::text = 'DEMERGER_IN'::text) THEN (c.cost_basis + ot.demerger_cost_basis)
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying])::text[])) THEN c.cost_basis
                    ELSE NULL::numeric
                END AS cost_basis
           FROM (calculated c
             JOIN ordered_transactions ot ON (((ot.account_security_id = c.account_security_id) AND (ot.transaction_sequence = (c.transaction_sequence + 1)))))
        )
 SELECT transaction_id,
    account_security_id,
    transaction_date,
    transaction_type,
    quantity,
    price,
    settlement_amount,
    currency,
    corporate_action_from,
    corporate_action_to,
    transaction_sequence,
    quantity_change,
    cost_change,
    quantity_held,
    cost_basis,
        CASE
            WHEN (quantity_held <> (0)::numeric) THEN (cost_basis / quantity_held)
            ELSE NULL::numeric
        END AS average_cost
   FROM calculated;


--
-- Name: securities; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.securities (
    id bigint NOT NULL,
    name character varying(200) NOT NULL,
    symbol character varying(50),
    instrument_type character varying(30) NOT NULL,
    currency character(3) NOT NULL,
    exchange character varying(50),
    country character varying(100),
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_securities_instrument_type CHECK (((instrument_type)::text = ANY ((ARRAY['STOCK'::character varying, 'ETF'::character varying, 'MUTUAL_FUND'::character varying, 'PRECIOUS_METAL'::character varying])::text[])))
);


--
-- Name: account_security_holdings; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.account_security_holdings AS
 SELECT ase.id AS account_security_id,
    ase.account_id,
    a.name AS account_name,
    ase.security_id,
    s.name AS security_name,
    s.symbol,
    s.instrument_type,
    s.currency,
    calc.quantity_held,
    calc.cost_basis AS net_transaction_value
   FROM (((public.account_securities ase
     JOIN public.accounts a ON ((a.id = ase.account_id)))
     JOIN public.securities s ON ((s.id = ase.security_id)))
     JOIN LATERAL ( SELECT c.quantity_held,
            c.cost_basis
           FROM public.account_security_transaction_calculations c
          WHERE (c.account_security_id = ase.id)
          ORDER BY c.transaction_sequence DESC
         LIMIT 1) calc ON (true));


--
-- Name: security_quotes; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.security_quotes (
    security_id bigint NOT NULL,
    price numeric(20,4) NOT NULL,
    quote_time timestamp with time zone NOT NULL,
    open_price numeric(20,4),
    high_price numeric(20,4),
    low_price numeric(20,4),
    previous_close numeric(20,4),
    currency character(3) DEFAULT 'INR'::bpchar NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL,
    provider text,
    CONSTRAINT security_quotes_provider_check CHECK (((provider IS NULL) OR (provider = ANY (ARRAY['NSE'::text, 'Yahoo Finance'::text, 'MFapi'::text]))))
);


--
-- Name: COLUMN security_quotes.provider; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.security_quotes.provider IS 'Provider that supplied the cached observation; NULL means legacy or unknown provenance.';


--
-- Name: account_security_valuations; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.account_security_valuations AS
 SELECT h.account_security_id,
    h.account_id,
    h.account_name,
    h.security_id,
    h.security_name,
    h.symbol,
    h.instrument_type,
    h.currency,
    h.quantity_held,
    h.net_transaction_value AS cost_value,
    q.price AS current_price,
    (h.quantity_held * q.price) AS current_value,
    ((h.quantity_held * q.price) - h.net_transaction_value) AS unrealized_pnl,
        CASE
            WHEN (h.net_transaction_value <> (0)::numeric) THEN ((((h.quantity_held * q.price) - h.net_transaction_value) / abs(h.net_transaction_value)) * (100)::numeric)
            ELSE NULL::numeric
        END AS unrealized_pnl_percent,
    q.quote_time
   FROM (public.account_security_holdings h
     LEFT JOIN public.security_quotes q ON ((q.security_id = h.security_id)));


--
-- Name: account_security_totals; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.account_security_totals AS
 SELECT account_id,
    account_name,
    currency,
    sum(cost_value) AS total_cost_value,
    sum(current_value) AS total_current_value,
    sum(unrealized_pnl) AS total_unrealized_pnl
   FROM public.account_security_valuations
  GROUP BY account_id, account_name, currency;


--
-- Name: account_portfolio_valuations; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.account_portfolio_valuations AS
 SELECT a.id AS account_id,
    a.name AS account_name,
    a.base_currency AS currency,
    COALESCE(s.total_cost_value, (0)::numeric) AS securities_cost_value,
    COALESCE(s.total_current_value, (0)::numeric) AS securities_current_value,
    COALESCE(s.total_unrealized_pnl, (0)::numeric) AS securities_unrealized_pnl,
    COALESCE(c.cash_balance, (0)::numeric) AS cash_balance,
    (COALESCE(s.total_current_value, (0)::numeric) + COALESCE(c.cash_balance, (0)::numeric)) AS total_current_value
   FROM ((public.accounts a
     LEFT JOIN public.account_security_totals s ON ((s.account_id = a.id)))
     LEFT JOIN public.account_cash_balances c ON ((c.account_id = a.id)));


--
-- Name: account_return_summary; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.account_return_summary AS
 WITH reporting_date AS (
         SELECT public.get_current_portfolio_valuation_date() AS valuation_date
        ), cash_flow_signs AS (
         SELECT a.id AS account_id,
            a.name AS account_name,
            d.valuation_date,
            bool_or((cf.amount < (0)::numeric)) AS has_negative_cash_flow,
            bool_or((cf.amount > (0)::numeric)) AS has_positive_cash_flow
           FROM ((public.accounts a
             CROSS JOIN reporting_date d)
             LEFT JOIN LATERAL public.get_account_xirr_cash_flows_as_of_date(a.id, d.valuation_date) cf(account_id, entry_date, amount, entry_type, origin, reference, description, currency) ON (true))
          WHERE ((a.account_role)::text = 'PORTFOLIO'::text)
          GROUP BY a.id, a.name, d.valuation_date
        )
 SELECT account_id,
    account_name,
    valuation_date,
        CASE
            WHEN (has_negative_cash_flow AND has_positive_cash_flow) THEN (public.get_account_xirr_as_of_date(account_id, valuation_date) * (100)::numeric)
            ELSE NULL::numeric
        END AS account_xirr_percent
   FROM cash_flow_signs cfs;


--
-- Name: account_securities_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.account_securities ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.account_securities_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: account_summary; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.account_summary AS
 WITH reporting_date AS (
         SELECT public.get_current_portfolio_valuation_date() AS valuation_date
        )
 SELECT a.id AS account_id,
    a.name AS account_name,
    d.valuation_date,
    (COALESCE(sum(sv.cost_basis), (0)::numeric))::numeric(20,4) AS total_cost_value,
    (av.securities_value)::numeric(20,4) AS total_securities_value,
    (av.cash_balance)::numeric(20,4) AS total_cash,
    (av.total_value)::numeric(20,4) AS total_account_value,
    (COALESCE(sum(sv.unrealized_pnl), (0)::numeric))::numeric(20,4) AS total_unrealized_pnl,
        CASE
            WHEN (COALESCE(sum(sv.cost_basis), (0)::numeric) <> (0)::numeric) THEN ((COALESCE(sum(sv.unrealized_pnl), (0)::numeric) / abs(COALESCE(sum(sv.cost_basis), (0)::numeric))) * (100)::numeric)
            ELSE NULL::numeric
        END AS unrealized_pnl_percent,
    av.currency
   FROM ((((public.accounts a
     CROSS JOIN reporting_date d)
     CROSS JOIN LATERAL public.get_account_valuation_as_of_date(a.id, d.valuation_date) av(account_id, account_name, valuation_date, securities_value, cash_balance, total_value, currency))
     LEFT JOIN public.account_securities ase ON ((ase.account_id = a.id)))
     LEFT JOIN LATERAL public.get_security_valuation_as_of_date(ase.id, d.valuation_date) sv(account_security_id, security_id, security_name, valuation_date, quantity_held, cost_basis, price_date, price, current_value, unrealized_pnl) ON (true))
  WHERE (((a.account_role)::text = 'PORTFOLIO'::text) AND (a.is_active = true))
  GROUP BY a.id, a.name, d.valuation_date, av.securities_value, av.cash_balance, av.total_value, av.currency;


--
-- Name: account_transfers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.account_transfers ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.account_transfers_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: account_wallet_cash_history; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.account_wallet_cash_history (
    account_id bigint NOT NULL,
    balance_date date NOT NULL,
    cash_balance numeric(20,2) DEFAULT 0.00 NOT NULL,
    currency character(3) NOT NULL,
    recorded_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT account_wallet_cash_history_cash_balance_check CHECK ((cash_balance >= (0)::numeric))
);


--
-- Name: accounts_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.accounts ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.accounts_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: classifications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.classifications (
    id bigint NOT NULL,
    name character varying(100) NOT NULL,
    parent_id bigint,
    description text,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: classification_return_summary; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.classification_return_summary AS
 WITH reporting_date AS (
         SELECT public.get_current_portfolio_valuation_date() AS valuation_date
        ), cash_flow_signs AS (
         SELECT c.id AS classification_id,
            c.name AS classification_name,
            d.valuation_date,
            bool_or((cf.amount < (0)::numeric)) AS has_negative_cash_flow,
            bool_or((cf.amount > (0)::numeric)) AS has_positive_cash_flow
           FROM ((public.classifications c
             CROSS JOIN reporting_date d)
             LEFT JOIN LATERAL public.get_classification_xirr_cash_flows_as_of_date(c.id, d.valuation_date) cf(entry_date, amount, entry_type, origin, reference, description, currency) ON (true))
          WHERE ((c.is_active = true) AND (NOT (EXISTS ( SELECT 1
                   FROM public.classifications child
                  WHERE (child.parent_id = c.id)))))
          GROUP BY c.id, c.name, d.valuation_date
        )
 SELECT classification_id,
    classification_name,
    valuation_date,
        CASE
            WHEN (has_negative_cash_flow AND has_positive_cash_flow) THEN (public.get_classification_xirr_as_of_date(classification_id, valuation_date) * (100)::numeric)
            ELSE NULL::numeric
        END AS classification_xirr_percent
   FROM cash_flow_signs cfs;


--
-- Name: classification_summary; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.classification_summary AS
 WITH reporting_date AS (
         SELECT public.get_current_portfolio_valuation_date() AS valuation_date
        )
 SELECT c.id AS classification_id,
    c.name AS classification_name,
    d.valuation_date,
    (COALESCE(cv.cost_value, (0)::numeric))::numeric(20,4) AS total_cost_value,
    (COALESCE(cv.current_value, (0)::numeric))::numeric(20,4) AS total_securities_value,
    (COALESCE(cv.unrealized_pnl, (0)::numeric))::numeric(20,4) AS total_unrealized_pnl,
        CASE
            WHEN (COALESCE(cv.cost_value, (0)::numeric) <> (0)::numeric) THEN ((COALESCE(cv.unrealized_pnl, (0)::numeric) / abs(COALESCE(cv.cost_value, (0)::numeric))) * (100)::numeric)
            ELSE NULL::numeric
        END AS unrealized_pnl_percent,
    COALESCE(cv.currency, 'INR'::bpchar) AS currency
   FROM ((public.classifications c
     CROSS JOIN reporting_date d)
     LEFT JOIN LATERAL public.get_classification_valuation_as_of_date(c.id, d.valuation_date) cv(classification_id, classification_name, valuation_date, cost_value, current_value, unrealized_pnl, currency) ON (true))
  WHERE ((c.is_active = true) AND (NOT (EXISTS ( SELECT 1
           FROM public.classifications child
          WHERE (child.parent_id = c.id)))));


--
-- Name: security_classifications; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.security_classifications (
    security_id bigint NOT NULL,
    classification_id bigint NOT NULL
);


--
-- Name: classification_valuations; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.classification_valuations AS
 WITH classification_values AS (
         SELECT c.id AS classification_id,
            c.name AS classification_name,
            c.parent_id,
            COALESCE(sum(v.cost_value), (0)::numeric) AS cost_value,
            COALESCE(sum(v.current_value), (0)::numeric) AS current_value,
            COALESCE(sum(v.unrealized_pnl), (0)::numeric) AS unrealized_pnl
           FROM ((public.classifications c
             LEFT JOIN public.security_classifications sc ON ((sc.classification_id = c.id)))
             LEFT JOIN public.account_security_valuations v ON ((v.security_id = sc.security_id)))
          WHERE (NOT (EXISTS ( SELECT 1
                   FROM public.classifications child
                  WHERE (child.parent_id = c.id))))
          GROUP BY c.id, c.name, c.parent_id
        ), total_value AS (
         SELECT COALESCE(sum(classification_values.current_value), (0)::numeric) AS total_current_value
           FROM classification_values
        )
 SELECT cv.classification_id,
    cv.classification_name,
    cv.parent_id,
    cv.cost_value,
    cv.current_value,
    cv.unrealized_pnl,
        CASE
            WHEN (tv.total_current_value <> (0)::numeric) THEN ((cv.current_value / tv.total_current_value) * (100)::numeric)
            ELSE (0)::numeric
        END AS allocation_percent
   FROM (classification_values cv
     CROSS JOIN total_value tv);


--
-- Name: classifications_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.classifications ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.classifications_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: current_security_holdings; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.current_security_holdings AS
 SELECT account_security_id,
    account_id,
    account_name,
    security_id,
    security_name,
    symbol,
    instrument_type,
    currency,
    quantity_held,
    net_transaction_value AS cost_basis,
        CASE
            WHEN (quantity_held <> (0)::numeric) THEN (net_transaction_value / quantity_held)
            ELSE NULL::numeric
        END AS average_cost
   FROM public.account_security_holdings h;


--
-- Name: fx_rates; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.fx_rates (
    rate_date date NOT NULL,
    base_currency character varying(3) NOT NULL,
    quote_currency character varying(3) NOT NULL,
    open_rate numeric(18,8),
    high_rate numeric(18,8),
    low_rate numeric(18,8),
    close_rate numeric(18,8) NOT NULL,
    provider character varying(32) NOT NULL,
    fetched_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_fx_rates_base_currency CHECK (((base_currency)::text ~ '^[A-Z]{3}$'::text)),
    CONSTRAINT chk_fx_rates_distinct_currencies CHECK (((base_currency)::text <> (quote_currency)::text)),
    CONSTRAINT chk_fx_rates_high_low CHECK (((high_rate IS NULL) OR (low_rate IS NULL) OR (high_rate >= low_rate))),
    CONSTRAINT chk_fx_rates_positive_values CHECK (((close_rate > (0)::numeric) AND ((open_rate IS NULL) OR (open_rate > (0)::numeric)) AND ((high_rate IS NULL) OR (high_rate > (0)::numeric)) AND ((low_rate IS NULL) OR (low_rate > (0)::numeric)))),
    CONSTRAINT chk_fx_rates_quote_currency CHECK (((quote_currency)::text ~ '^[A-Z]{3}$'::text))
);


--
-- Name: TABLE fx_rates; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON TABLE public.fx_rates IS 'Historical daily foreign-exchange rates, independent of security prices';


--
-- Name: COLUMN fx_rates.base_currency; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.fx_rates.base_currency IS 'Currency being converted from';


--
-- Name: COLUMN fx_rates.quote_currency; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.fx_rates.quote_currency IS 'Currency being converted to';


--
-- Name: COLUMN fx_rates.close_rate; Type: COMMENT; Schema: public; Owner: -
--

COMMENT ON COLUMN public.fx_rates.close_rate IS 'Daily closing rate: quote currency units per one base currency unit';


--
-- Name: market_data_refresh_state; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.market_data_refresh_state (
    refresh_key text NOT NULL,
    last_completed_at timestamp with time zone
);


--
-- Name: portfolio_return_summary; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.portfolio_return_summary AS
 SELECT public.get_current_portfolio_valuation_date() AS valuation_date,
    (public.get_total_portfolio_xirr_as_of_date(public.get_current_portfolio_valuation_date()) * (100)::numeric) AS portfolio_xirr_percent;


--
-- Name: portfolio_summary; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.portfolio_summary AS
 WITH valuation AS (
         SELECT get_total_portfolio_valuation_as_of_date.valuation_date,
            get_total_portfolio_valuation_as_of_date.securities_value,
            get_total_portfolio_valuation_as_of_date.cash_balance,
            get_total_portfolio_valuation_as_of_date.total_value,
            get_total_portfolio_valuation_as_of_date.currency
           FROM public.get_total_portfolio_valuation_as_of_date(public.get_current_portfolio_valuation_date()) get_total_portfolio_valuation_as_of_date(valuation_date, securities_value, cash_balance, total_value, currency)
        ), security_totals AS (
         SELECT COALESCE(sum(account_security_valuations.cost_value), (0)::numeric) AS total_cost_value,
            COALESCE(sum(account_security_valuations.unrealized_pnl), (0)::numeric) AS total_unrealized_pnl
           FROM public.account_security_valuations
          WHERE (account_security_valuations.account_id IN ( SELECT accounts.id
                   FROM public.accounts
                  WHERE (((accounts.account_role)::text = 'PORTFOLIO'::text) AND (accounts.is_active = true))))
        )
 SELECT valuation.valuation_date,
    security_totals.total_cost_value,
    valuation.securities_value AS total_securities_value,
    valuation.cash_balance AS total_cash,
    valuation.total_value AS total_portfolio_value,
    security_totals.total_unrealized_pnl,
        CASE
            WHEN (security_totals.total_cost_value <> (0)::numeric) THEN ((security_totals.total_unrealized_pnl / abs(security_totals.total_cost_value)) * (100)::numeric)
            ELSE NULL::numeric
        END AS unrealized_pnl_percent
   FROM (valuation
     CROSS JOIN security_totals);


--
-- Name: security_summary; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.security_summary AS
 WITH reporting_date AS (
         SELECT public.get_current_portfolio_valuation_date() AS valuation_date
        )
 SELECT a.id AS account_id,
    a.name AS account_name,
    sv.account_security_id,
    sv.security_id,
    sv.security_name,
    sv.valuation_date,
    sv.quantity_held,
    (sv.cost_basis)::numeric(20,4) AS cost_value,
        CASE
            WHEN (sv.quantity_held <> (0)::numeric) THEN ((sv.cost_basis / sv.quantity_held))::numeric(20,4)
            ELSE NULL::numeric
        END AS average_cost,
    sv.price_date,
    (sv.price)::numeric(20,4) AS current_price,
    (sv.current_value)::numeric(20,4) AS current_value,
    (sv.unrealized_pnl)::numeric(20,4) AS unrealized_pnl,
        CASE
            WHEN (sv.cost_basis <> (0)::numeric) THEN ((sv.unrealized_pnl / abs(sv.cost_basis)) * (100)::numeric)
            ELSE NULL::numeric
        END AS unrealized_pnl_percent
   FROM (((public.accounts a
     JOIN public.account_securities ase ON ((ase.account_id = a.id)))
     CROSS JOIN reporting_date d)
     CROSS JOIN LATERAL public.get_security_valuation_as_of_date(ase.id, d.valuation_date) sv(account_security_id, security_id, security_name, valuation_date, quantity_held, cost_basis, price_date, price, current_value, unrealized_pnl))
  WHERE (((a.account_role)::text = 'PORTFOLIO'::text) AND (sv.quantity_held <> (0)::numeric));


--
-- Name: portfolio_reporting_reconciliation; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.portfolio_reporting_reconciliation AS
 WITH account_totals AS (
         SELECT (COALESCE(sum(account_summary.total_cost_value), (0)::numeric))::numeric(20,4) AS cost_value,
            (COALESCE(sum(account_summary.total_securities_value), (0)::numeric))::numeric(20,4) AS securities_value,
            (COALESCE(sum(account_summary.total_cash), (0)::numeric))::numeric(20,4) AS cash_value,
            (COALESCE(sum(account_summary.total_account_value), (0)::numeric))::numeric(20,4) AS total_value,
            (COALESCE(sum(account_summary.total_unrealized_pnl), (0)::numeric))::numeric(20,4) AS unrealized_pnl
           FROM public.account_summary
        ), holding_totals AS (
         SELECT (COALESCE(sum(security_summary.cost_value), (0)::numeric))::numeric(20,4) AS cost_value,
            (COALESCE(sum(security_summary.current_value), (0)::numeric))::numeric(20,4) AS securities_value,
            (COALESCE(sum(security_summary.unrealized_pnl), (0)::numeric))::numeric(20,4) AS unrealized_pnl
           FROM public.security_summary
        ), classification_totals AS (
         SELECT (COALESCE(sum(classification_summary.total_cost_value), (0)::numeric))::numeric(20,4) AS cost_value,
            (COALESCE(sum(classification_summary.total_securities_value), (0)::numeric))::numeric(20,4) AS securities_value,
            (COALESCE(sum(classification_summary.total_unrealized_pnl), (0)::numeric))::numeric(20,4) AS unrealized_pnl
           FROM public.classification_summary
        )
 SELECT ps.valuation_date,
    ps.total_portfolio_value,
    prs.portfolio_xirr_percent,
    at.total_value AS account_total_value,
    ht.securities_value AS holding_securities_value,
    ct.securities_value AS classification_securities_value,
    ((at.cost_value = ps.total_cost_value) AND (at.securities_value = ps.total_securities_value) AND (at.cash_value = ps.total_cash) AND (at.total_value = ps.total_portfolio_value) AND (at.unrealized_pnl = ps.total_unrealized_pnl)) AS accounts_match_portfolio,
    ((ht.cost_value = ps.total_cost_value) AND (ht.securities_value = ps.total_securities_value) AND (ht.unrealized_pnl = ps.total_unrealized_pnl)) AS holdings_match_portfolio,
    ((ct.cost_value = ps.total_cost_value) AND (ct.securities_value = ps.total_securities_value) AND (ct.unrealized_pnl = ps.total_unrealized_pnl)) AS classifications_match_portfolio
   FROM ((((public.portfolio_summary ps
     CROSS JOIN public.portfolio_return_summary prs)
     CROSS JOIN account_totals at)
     CROSS JOIN holding_totals ht)
     CROSS JOIN classification_totals ct);


--
-- Name: retirement_account_balances; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.retirement_account_balances AS
 SELECT a.id AS account_id,
    a.name AS account_name,
    a.account_type,
    s.balance_date,
    s.balance,
    s.currency,
    s.notes
   FROM (public.accounts a
     JOIN LATERAL ( SELECT abs.balance_date,
            abs.balance,
            abs.currency,
            abs.notes
           FROM public.account_balance_snapshots abs
          WHERE (abs.account_id = a.id)
          ORDER BY abs.balance_date DESC, abs.id DESC
         LIMIT 1) s ON (true))
  WHERE ((a.account_role)::text = 'BALANCE_ONLY'::text);


--
-- Name: securities_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.securities ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.securities_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: security_demerger_actions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.security_demerger_actions ALTER COLUMN id ADD GENERATED BY DEFAULT AS IDENTITY (
    SEQUENCE NAME public.security_demerger_actions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: security_dividends; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.security_dividends (
    id bigint NOT NULL,
    account_security_id bigint NOT NULL,
    dividend_date date NOT NULL,
    quantity numeric(20,6) NOT NULL,
    dividend_per_share numeric(20,4) NOT NULL,
    total_dividend numeric(20,2) NOT NULL,
    currency character(3) DEFAULT 'INR'::bpchar NOT NULL,
    reference character varying(200),
    notes text,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    CONSTRAINT chk_security_dividends_per_share CHECK ((dividend_per_share >= (0)::numeric)),
    CONSTRAINT chk_security_dividends_quantity CHECK ((quantity > (0)::numeric)),
    CONSTRAINT chk_security_dividends_total CHECK ((total_dividend >= (0)::numeric))
);


--
-- Name: security_dividends_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.security_dividends ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.security_dividends_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: security_prices; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.security_prices (
    id bigint NOT NULL,
    security_id bigint NOT NULL,
    price_date date NOT NULL,
    open_price numeric(20,4),
    high_price numeric(20,4),
    low_price numeric(20,4),
    close_price numeric(20,4) NOT NULL,
    currency character(3) DEFAULT 'INR'::bpchar NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: security_prices_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.security_prices ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.security_prices_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: security_return_summary; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.security_return_summary AS
 WITH cash_flow_signs AS (
         SELECT ss.account_id,
            ss.account_name,
            ss.account_security_id,
            ss.security_id,
            ss.security_name,
            ss.valuation_date,
            bool_or((cf.amount < (0)::numeric)) AS has_negative_cash_flow,
            bool_or((cf.amount > (0)::numeric)) AS has_positive_cash_flow
           FROM (public.security_summary ss
             LEFT JOIN LATERAL public.get_security_xirr_cash_flows_as_of_date(ss.account_security_id, ss.valuation_date) cf(account_security_id, entry_date, amount, entry_type, origin, reference, description, currency) ON (true))
          GROUP BY ss.account_id, ss.account_name, ss.account_security_id, ss.security_id, ss.security_name, ss.valuation_date
        )
 SELECT account_id,
    account_name,
    account_security_id,
    security_id,
    security_name,
    valuation_date,
        CASE
            WHEN (has_negative_cash_flow AND has_positive_cash_flow) THEN (public.get_security_xirr_as_of_date(account_security_id, valuation_date) * (100)::numeric)
            ELSE NULL::numeric
        END AS security_xirr_percent
   FROM cash_flow_signs cfs;


--
-- Name: security_transactions_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.security_transactions ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.security_transactions_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: security_xirr_transaction_flows; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.security_xirr_transaction_flows AS
 SELECT st.id AS transaction_id,
    st.account_security_id,
    st.transaction_date AS entry_date,
        CASE
            WHEN ((st.transaction_type)::text = 'BUY'::text) THEN (- st.settlement_amount)
            WHEN ((st.transaction_type)::text = 'SELL'::text) THEN st.settlement_amount
            ELSE NULL::numeric
        END AS amount,
        CASE
            WHEN ((st.transaction_type)::text = ANY ((ARRAY['BUY'::character varying, 'SELL'::character varying])::text[])) THEN 'INVESTMENT'::text
            ELSE NULL::text
        END AS entry_type,
    'GENERATED'::text AS origin,
    ('SECURITY_TXN-'::text || st.id) AS reference,
    (((st.transaction_type)::text || ' transaction for '::text) || (s.name)::text) AS description,
    st.currency
   FROM ((public.security_transactions st
     JOIN public.account_securities ase ON ((ase.id = st.account_security_id)))
     JOIN public.securities s ON ((s.id = ase.security_id)))
  WHERE (((st.transaction_type)::text = ANY ((ARRAY['BUY'::character varying, 'SELL'::character varying])::text[])) AND (NOT (EXISTS ( SELECT 1
           FROM public.security_transactions es
          WHERE ((es.account_security_id = st.account_security_id) AND ((es.transaction_type)::text = 'ESOP_GRANT'::text) AND (es.transaction_date <= CURRENT_DATE))))))
UNION ALL
 SELECT st.id AS transaction_id,
    st.account_security_id,
    da.transaction_date AS entry_date,
        CASE
            WHEN ((st.transaction_type)::text = 'DEMERGER_OUT'::text) THEN da.allocated_cost_basis
            WHEN ((st.transaction_type)::text = 'DEMERGER_IN'::text) THEN (- da.allocated_cost_basis)
            ELSE NULL::numeric
        END AS amount,
    'INVESTMENT'::text AS entry_type,
    'GENERATED'::text AS origin,
    (('DEMERGER-'::text || (da.id)::text) ||
        CASE
            WHEN ((st.transaction_type)::text = 'DEMERGER_OUT'::text) THEN '-PARENT'::text
            ELSE '-RESULTING'::text
        END) AS reference,
        CASE
            WHEN ((st.transaction_type)::text = 'DEMERGER_OUT'::text) THEN ('Demerger cost allocation retained by '::text || (s.name)::text)
            ELSE ('Demerger cost allocation received by '::text || (s.name)::text)
        END AS description,
    st.currency
   FROM (((public.security_transactions st
     JOIN public.security_demerger_actions da ON ((da.id = st.demerger_action_id)))
     JOIN public.account_securities ase ON ((ase.id = st.account_security_id)))
     JOIN public.securities s ON ((s.id = ase.security_id)))
  WHERE (((st.transaction_type)::text = ANY ((ARRAY['DEMERGER_OUT'::character varying, 'DEMERGER_IN'::character varying])::text[])) AND (NOT (EXISTS ( SELECT 1
           FROM public.security_transactions es
          WHERE ((es.account_security_id = st.account_security_id) AND ((es.transaction_type)::text = 'ESOP_GRANT'::text) AND (es.transaction_date <= CURRENT_DATE))))));


--
-- Name: security_xirr_valuation_flows; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.security_xirr_valuation_flows AS
 SELECT h.account_security_id,
    h.security_id,
    h.security_name,
    CURRENT_DATE AS entry_date,
    v.current_value AS amount,
    'VALUATION'::text AS entry_type,
    'GENERATED'::text AS origin,
    ('VALUATION-'::text || CURRENT_DATE) AS reference,
    ('Current market value of '::text || (h.security_name)::text) AS description,
    h.currency
   FROM (public.account_security_valuations v
     JOIN public.account_security_holdings h ON ((h.account_security_id = v.account_security_id)))
  WHERE ((h.quantity_held <> (0)::numeric) AND (v.current_value IS NOT NULL) AND (NOT (EXISTS ( SELECT 1
           FROM public.security_transactions es
          WHERE ((es.account_security_id = h.account_security_id) AND ((es.transaction_type)::text = 'ESOP_GRANT'::text) AND (es.transaction_date <= CURRENT_DATE))))));


--
-- Name: security_xirr_cash_flows; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.security_xirr_cash_flows AS
 SELECT security_xirr_transaction_flows.account_security_id,
    security_xirr_transaction_flows.entry_date,
    security_xirr_transaction_flows.amount,
    security_xirr_transaction_flows.entry_type,
    security_xirr_transaction_flows.origin,
    security_xirr_transaction_flows.reference,
    security_xirr_transaction_flows.description,
    security_xirr_transaction_flows.currency
   FROM public.security_xirr_transaction_flows
UNION ALL
 SELECT security_xirr_valuation_flows.account_security_id,
    security_xirr_valuation_flows.entry_date,
    security_xirr_valuation_flows.amount,
    security_xirr_valuation_flows.entry_type,
    security_xirr_valuation_flows.origin,
    security_xirr_valuation_flows.reference,
    security_xirr_valuation_flows.description,
    security_xirr_valuation_flows.currency
   FROM public.security_xirr_valuation_flows;


--
-- Name: total_portfolio_valuation; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.total_portfolio_valuation AS
 SELECT sum(securities_cost_value) AS total_cost_value,
    sum(securities_current_value) AS total_securities_value,
    sum(securities_unrealized_pnl) AS total_unrealized_pnl,
    sum(cash_balance) AS total_cash,
    sum(total_current_value) AS total_portfolio_value
   FROM public.account_portfolio_valuations
  WHERE (account_id IN ( SELECT accounts.id
           FROM public.accounts
          WHERE ((accounts.account_role)::text = 'PORTFOLIO'::text)));


--
-- Name: total_net_worth; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.total_net_worth AS
 SELECT COALESCE(total_portfolio_value, (0)::numeric) AS investment_portfolio_value,
    COALESCE(( SELECT sum(r.balance) AS sum
           FROM public.retirement_account_balances r), (0)::numeric) AS retirement_balance,
    (COALESCE(total_portfolio_value, (0)::numeric) + COALESCE(( SELECT sum(r.balance) AS sum
           FROM public.retirement_account_balances r), (0)::numeric)) AS total_net_worth
   FROM public.total_portfolio_valuation p;


--
-- Name: xirr_ledger_entries; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.xirr_ledger_entries (
    id bigint NOT NULL,
    xirr_ledger_id bigint NOT NULL,
    entry_date date NOT NULL,
    amount numeric(20,2) NOT NULL,
    currency character(3) NOT NULL,
    entry_type character varying(30) NOT NULL,
    origin character varying(20) NOT NULL,
    reference character varying(200),
    description text,
    created_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: xirr_ledgers; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.xirr_ledgers (
    id bigint NOT NULL,
    name character varying(150) NOT NULL,
    ledger_type character varying(30) NOT NULL,
    description text,
    is_active boolean DEFAULT true NOT NULL,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    updated_at timestamp with time zone DEFAULT now() NOT NULL
);


--
-- Name: xirr_cash_flows; Type: VIEW; Schema: public; Owner: -
--

CREATE VIEW public.xirr_cash_flows AS
 SELECT le.id AS ledger_entry_id,
    le.xirr_ledger_id,
    l.name AS ledger_name,
    l.ledger_type,
    le.entry_date,
    le.amount,
    le.currency,
    le.entry_type,
    le.origin,
    le.reference,
    le.description
   FROM (public.xirr_ledger_entries le
     JOIN public.xirr_ledgers l ON ((l.id = le.xirr_ledger_id)))
  WHERE (le.amount <> (0)::numeric);


--
-- Name: xirr_ledger_entries_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.xirr_ledger_entries ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.xirr_ledger_entries_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: xirr_ledger_sources; Type: TABLE; Schema: public; Owner: -
--

CREATE TABLE public.xirr_ledger_sources (
    xirr_ledger_id bigint NOT NULL,
    security_id bigint,
    account_id bigint,
    created_at timestamp with time zone DEFAULT now() NOT NULL,
    classification_id bigint
);


--
-- Name: xirr_ledgers_id_seq; Type: SEQUENCE; Schema: public; Owner: -
--

ALTER TABLE public.xirr_ledgers ALTER COLUMN id ADD GENERATED ALWAYS AS IDENTITY (
    SEQUENCE NAME public.xirr_ledgers_id_seq
    START WITH 1
    INCREMENT BY 1
    NO MINVALUE
    NO MAXVALUE
    CACHE 1
);


--
-- Name: account_balance_snapshots account_balance_snapshots_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_balance_snapshots
    ADD CONSTRAINT account_balance_snapshots_pkey PRIMARY KEY (id);


--
-- Name: account_bank_balance_history account_bank_balance_history_pk; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_bank_balance_history
    ADD CONSTRAINT account_bank_balance_history_pk PRIMARY KEY (account_id, balance_date);


--
-- Name: account_cash_transactions account_cash_transactions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_cash_transactions
    ADD CONSTRAINT account_cash_transactions_pkey PRIMARY KEY (id);


--
-- Name: account_securities account_securities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_securities
    ADD CONSTRAINT account_securities_pkey PRIMARY KEY (id);


--
-- Name: account_transfers account_transfers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_transfers
    ADD CONSTRAINT account_transfers_pkey PRIMARY KEY (id);


--
-- Name: account_wallet_cash_history account_wallet_cash_history_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_wallet_cash_history
    ADD CONSTRAINT account_wallet_cash_history_pkey PRIMARY KEY (account_id, balance_date);


--
-- Name: account_wallet_cash account_wallet_cash_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_wallet_cash
    ADD CONSTRAINT account_wallet_cash_pkey PRIMARY KEY (account_id);


--
-- Name: accounts accounts_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT accounts_pkey PRIMARY KEY (id);


--
-- Name: classifications classifications_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.classifications
    ADD CONSTRAINT classifications_pkey PRIMARY KEY (id);


--
-- Name: market_data_refresh_state market_data_refresh_state_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.market_data_refresh_state
    ADD CONSTRAINT market_data_refresh_state_pkey PRIMARY KEY (refresh_key);


--
-- Name: fx_rates pk_fx_rates; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.fx_rates
    ADD CONSTRAINT pk_fx_rates PRIMARY KEY (base_currency, quote_currency, rate_date);


--
-- Name: security_classifications pk_security_classifications; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_classifications
    ADD CONSTRAINT pk_security_classifications PRIMARY KEY (security_id, classification_id);


--
-- Name: securities securities_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.securities
    ADD CONSTRAINT securities_pkey PRIMARY KEY (id);


--
-- Name: security_demerger_actions security_demerger_actions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_demerger_actions
    ADD CONSTRAINT security_demerger_actions_pkey PRIMARY KEY (id);


--
-- Name: security_dividends security_dividends_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_dividends
    ADD CONSTRAINT security_dividends_pkey PRIMARY KEY (id);


--
-- Name: security_prices security_prices_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_prices
    ADD CONSTRAINT security_prices_pkey PRIMARY KEY (id);


--
-- Name: security_quotes security_quotes_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_quotes
    ADD CONSTRAINT security_quotes_pkey PRIMARY KEY (security_id);


--
-- Name: security_transactions security_transactions_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_transactions
    ADD CONSTRAINT security_transactions_pkey PRIMARY KEY (id);


--
-- Name: account_balance_snapshots uq_account_balance_snapshots; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_balance_snapshots
    ADD CONSTRAINT uq_account_balance_snapshots UNIQUE (account_id, balance_date);


--
-- Name: account_securities uq_account_securities; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_securities
    ADD CONSTRAINT uq_account_securities UNIQUE (account_id, security_id);


--
-- Name: accounts uq_accounts_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.accounts
    ADD CONSTRAINT uq_accounts_name UNIQUE (name);


--
-- Name: classifications uq_classifications_name_parent; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.classifications
    ADD CONSTRAINT uq_classifications_name_parent UNIQUE (name, parent_id);


--
-- Name: security_prices uq_security_prices_date; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_prices
    ADD CONSTRAINT uq_security_prices_date UNIQUE (security_id, price_date);


--
-- Name: xirr_ledger_entries uq_xirr_ledger_entries_reference; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.xirr_ledger_entries
    ADD CONSTRAINT uq_xirr_ledger_entries_reference UNIQUE (xirr_ledger_id, reference);


--
-- Name: xirr_ledgers uq_xirr_ledgers_name; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.xirr_ledgers
    ADD CONSTRAINT uq_xirr_ledgers_name UNIQUE (name);


--
-- Name: xirr_ledger_entries xirr_ledger_entries_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.xirr_ledger_entries
    ADD CONSTRAINT xirr_ledger_entries_pkey PRIMARY KEY (id);


--
-- Name: xirr_ledger_sources xirr_ledger_sources_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.xirr_ledger_sources
    ADD CONSTRAINT xirr_ledger_sources_pkey PRIMARY KEY (xirr_ledger_id);


--
-- Name: xirr_ledgers xirr_ledgers_pkey; Type: CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.xirr_ledgers
    ADD CONSTRAINT xirr_ledgers_pkey PRIMARY KEY (id);


--
-- Name: idx_account_balance_snapshots_account; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_account_balance_snapshots_account ON public.account_balance_snapshots USING btree (account_id);


--
-- Name: idx_account_balance_snapshots_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_account_balance_snapshots_date ON public.account_balance_snapshots USING btree (balance_date);


--
-- Name: idx_account_transfers_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_account_transfers_date ON public.account_transfers USING btree (transfer_date);


--
-- Name: idx_account_transfers_from_account; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_account_transfers_from_account ON public.account_transfers USING btree (from_account_id);


--
-- Name: idx_account_transfers_to_account; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_account_transfers_to_account ON public.account_transfers USING btree (to_account_id);


--
-- Name: idx_security_demerger_actions_account_date; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_security_demerger_actions_account_date ON public.security_demerger_actions USING btree (account_id, transaction_date, id);


--
-- Name: idx_security_demerger_actions_parent; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_security_demerger_actions_parent ON public.security_demerger_actions USING btree (parent_account_security_id, transaction_date);


--
-- Name: idx_security_demerger_actions_resulting; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_security_demerger_actions_resulting ON public.security_demerger_actions USING btree (resulting_account_security_id, transaction_date);


--
-- Name: idx_security_transactions_demerger_action; Type: INDEX; Schema: public; Owner: -
--

CREATE INDEX idx_security_transactions_demerger_action ON public.security_transactions USING btree (demerger_action_id) WHERE (demerger_action_id IS NOT NULL);


--
-- Name: account_bank_balance_history account_bank_balance_history_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_bank_balance_history
    ADD CONSTRAINT account_bank_balance_history_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE CASCADE;


--
-- Name: account_wallet_cash account_wallet_cash_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_wallet_cash
    ADD CONSTRAINT account_wallet_cash_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE RESTRICT;


--
-- Name: account_wallet_cash_history account_wallet_cash_history_account_id_fkey; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_wallet_cash_history
    ADD CONSTRAINT account_wallet_cash_history_account_id_fkey FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE CASCADE;


--
-- Name: account_balance_snapshots fk_account_balance_snapshots_account; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_balance_snapshots
    ADD CONSTRAINT fk_account_balance_snapshots_account FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE RESTRICT;


--
-- Name: account_cash_transactions fk_account_cash_transactions_account; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_cash_transactions
    ADD CONSTRAINT fk_account_cash_transactions_account FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE RESTRICT;


--
-- Name: account_securities fk_account_securities_account; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_securities
    ADD CONSTRAINT fk_account_securities_account FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE RESTRICT;


--
-- Name: account_securities fk_account_securities_security; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_securities
    ADD CONSTRAINT fk_account_securities_security FOREIGN KEY (security_id) REFERENCES public.securities(id) ON DELETE RESTRICT;


--
-- Name: account_transfers fk_account_transfers_from_account; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_transfers
    ADD CONSTRAINT fk_account_transfers_from_account FOREIGN KEY (from_account_id) REFERENCES public.accounts(id) ON DELETE RESTRICT;


--
-- Name: account_transfers fk_account_transfers_to_account; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.account_transfers
    ADD CONSTRAINT fk_account_transfers_to_account FOREIGN KEY (to_account_id) REFERENCES public.accounts(id) ON DELETE RESTRICT;


--
-- Name: classifications fk_classifications_parent; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.classifications
    ADD CONSTRAINT fk_classifications_parent FOREIGN KEY (parent_id) REFERENCES public.classifications(id) ON DELETE RESTRICT;


--
-- Name: security_classifications fk_security_classifications_classification; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_classifications
    ADD CONSTRAINT fk_security_classifications_classification FOREIGN KEY (classification_id) REFERENCES public.classifications(id) ON DELETE RESTRICT;


--
-- Name: security_classifications fk_security_classifications_security; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_classifications
    ADD CONSTRAINT fk_security_classifications_security FOREIGN KEY (security_id) REFERENCES public.securities(id) ON DELETE RESTRICT;


--
-- Name: security_demerger_actions fk_security_demerger_actions_account; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_demerger_actions
    ADD CONSTRAINT fk_security_demerger_actions_account FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE RESTRICT;


--
-- Name: security_demerger_actions fk_security_demerger_actions_parent; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_demerger_actions
    ADD CONSTRAINT fk_security_demerger_actions_parent FOREIGN KEY (parent_account_security_id) REFERENCES public.account_securities(id) ON DELETE RESTRICT;


--
-- Name: security_demerger_actions fk_security_demerger_actions_resulting; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_demerger_actions
    ADD CONSTRAINT fk_security_demerger_actions_resulting FOREIGN KEY (resulting_account_security_id) REFERENCES public.account_securities(id) ON DELETE RESTRICT;


--
-- Name: security_dividends fk_security_dividends_account_security; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_dividends
    ADD CONSTRAINT fk_security_dividends_account_security FOREIGN KEY (account_security_id) REFERENCES public.account_securities(id) ON DELETE RESTRICT;


--
-- Name: security_prices fk_security_prices_security; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_prices
    ADD CONSTRAINT fk_security_prices_security FOREIGN KEY (security_id) REFERENCES public.securities(id) ON DELETE RESTRICT;


--
-- Name: security_quotes fk_security_quotes_security; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_quotes
    ADD CONSTRAINT fk_security_quotes_security FOREIGN KEY (security_id) REFERENCES public.securities(id) ON DELETE RESTRICT;


--
-- Name: security_transactions fk_security_transactions_account_security; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_transactions
    ADD CONSTRAINT fk_security_transactions_account_security FOREIGN KEY (account_security_id) REFERENCES public.account_securities(id) ON DELETE RESTRICT;


--
-- Name: security_transactions fk_security_transactions_demerger_action; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.security_transactions
    ADD CONSTRAINT fk_security_transactions_demerger_action FOREIGN KEY (demerger_action_id) REFERENCES public.security_demerger_actions(id) ON DELETE RESTRICT;


--
-- Name: xirr_ledger_entries fk_xirr_ledger_entries_ledger; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.xirr_ledger_entries
    ADD CONSTRAINT fk_xirr_ledger_entries_ledger FOREIGN KEY (xirr_ledger_id) REFERENCES public.xirr_ledgers(id) ON DELETE CASCADE;


--
-- Name: xirr_ledger_sources fk_xirr_sources_account; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.xirr_ledger_sources
    ADD CONSTRAINT fk_xirr_sources_account FOREIGN KEY (account_id) REFERENCES public.accounts(id) ON DELETE RESTRICT;


--
-- Name: xirr_ledger_sources fk_xirr_sources_classification; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.xirr_ledger_sources
    ADD CONSTRAINT fk_xirr_sources_classification FOREIGN KEY (classification_id) REFERENCES public.classifications(id) ON DELETE RESTRICT;


--
-- Name: xirr_ledger_sources fk_xirr_sources_ledger; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.xirr_ledger_sources
    ADD CONSTRAINT fk_xirr_sources_ledger FOREIGN KEY (xirr_ledger_id) REFERENCES public.xirr_ledgers(id) ON DELETE CASCADE;


--
-- Name: xirr_ledger_sources fk_xirr_sources_security; Type: FK CONSTRAINT; Schema: public; Owner: -
--

ALTER TABLE ONLY public.xirr_ledger_sources
    ADD CONSTRAINT fk_xirr_sources_security FOREIGN KEY (security_id) REFERENCES public.securities(id) ON DELETE RESTRICT;


--
-- PostgreSQL database dump complete
--

\unrestrict fYsEslO6zjFmMcYYrimAMtZes4eeupcukiDcwP1S7VEPpPh7ONIwVDu9l4GL1F3
