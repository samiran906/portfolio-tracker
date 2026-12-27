BEGIN;

-- Drop dependent views in reverse dependency order.
DROP VIEW public.portfolio_reporting_reconciliation;
DROP VIEW public.total_net_worth;
DROP VIEW public.security_xirr_cash_flows;
DROP VIEW public.security_xirr_valuation_flows;
DROP VIEW public.current_security_holdings;
DROP VIEW public.classification_valuations;
DROP VIEW public.portfolio_summary;
DROP VIEW public.total_portfolio_valuation;
DROP VIEW public.account_portfolio_valuations;
DROP VIEW public.account_security_totals;
DROP VIEW public.account_security_valuations;
DROP VIEW public.account_security_holdings;
DROP VIEW public.account_security_transaction_calculations;

-- Increase transaction price precision.
ALTER TABLE public.security_transactions
    ALTER COLUMN price TYPE NUMERIC(20,8)
    USING price::NUMERIC(20,8);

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
            row_number() OVER (PARTITION BY st.account_security_id ORDER BY st.transaction_date, st.id) AS transaction_sequence
           FROM public.security_transactions st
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
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN ot.quantity
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (- ot.quantity)
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying])::text[])) THEN (0)::numeric
                    ELSE NULL::numeric
                END AS quantity_change,
                CASE
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN COALESCE(ot.settlement_amount, (0)::numeric)
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['SELL'::character varying, 'BONUS'::character varying, 'SPLIT'::character varying])::text[])) THEN (0)::numeric
                    ELSE NULL::numeric
                END AS cost_change,
                CASE
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN ot.quantity
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (- ot.quantity)
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying])::text[])) THEN (0)::numeric
                    ELSE NULL::numeric
                END AS quantity_held,
                CASE
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN COALESCE(ot.settlement_amount, (0)::numeric)
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['SELL'::character varying, 'BONUS'::character varying, 'SPLIT'::character varying])::text[])) THEN (0)::numeric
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
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN ot.quantity
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (- ot.quantity)
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying])::text[])) THEN (((c.quantity_held * ot.corporate_action_to) / ot.corporate_action_from) - c.quantity_held)
                    ELSE NULL::numeric
                END AS quantity_change,
                CASE
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN COALESCE(ot.settlement_amount, (0)::numeric)
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (- (
                    CASE
                        WHEN (c.quantity_held <> (0)::numeric) THEN (c.cost_basis / c.quantity_held)
                        ELSE (0)::numeric
                    END * ot.quantity))
                    WHEN ((ot.transaction_type)::text = ANY ((ARRAY['BONUS'::character varying, 'SPLIT'::character varying])::text[])) THEN (0)::numeric
                    ELSE NULL::numeric
                END AS cost_change,
                CASE
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN (c.quantity_held + ot.quantity)
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (c.quantity_held - ot.quantity)
                    WHEN ((ot.transaction_type)::text = 'BONUS'::text) THEN ((c.quantity_held * (ot.corporate_action_from + ot.corporate_action_to)) / ot.corporate_action_from)
                    WHEN ((ot.transaction_type)::text = 'SPLIT'::text) THEN ((c.quantity_held * ot.corporate_action_to) / ot.corporate_action_from)
                    ELSE NULL::numeric
                END AS quantity_held,
                CASE
                    WHEN ((ot.transaction_type)::text = 'BUY'::text) THEN (c.cost_basis + COALESCE(ot.settlement_amount, (0)::numeric))
                    WHEN ((ot.transaction_type)::text = 'SELL'::text) THEN (c.cost_basis - (
                    CASE
                        WHEN (c.quantity_held <> (0)::numeric) THEN (c.cost_basis / c.quantity_held)
                        ELSE (0)::numeric
                    END * ot.quantity))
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


ALTER VIEW public.account_security_transaction_calculations OWNER TO postgres;

--
-- Name: account_security_holdings; Type: VIEW; Schema: public; Owner: postgres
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


ALTER VIEW public.account_security_holdings OWNER TO postgres;

--
-- Name: account_security_valuations; Type: VIEW; Schema: public; Owner: postgres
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


ALTER VIEW public.account_security_valuations OWNER TO postgres;

--
-- Name: account_security_totals; Type: VIEW; Schema: public; Owner: postgres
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


ALTER VIEW public.account_security_totals OWNER TO postgres;

--
-- Name: account_portfolio_valuations; Type: VIEW; Schema: public; Owner: postgres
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


ALTER VIEW public.account_portfolio_valuations OWNER TO postgres;

--
-- Name: classification_valuations; Type: VIEW; Schema: public; Owner: postgres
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


ALTER VIEW public.classification_valuations OWNER TO postgres;

--
-- Name: current_security_holdings; Type: VIEW; Schema: public; Owner: postgres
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


ALTER VIEW public.current_security_holdings OWNER TO postgres;

--
-- Name: portfolio_summary; Type: VIEW; Schema: public; Owner: postgres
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


ALTER VIEW public.portfolio_summary OWNER TO postgres;

--
-- Name: portfolio_reporting_reconciliation; Type: VIEW; Schema: public; Owner: postgres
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


ALTER VIEW public.portfolio_reporting_reconciliation OWNER TO postgres;

--
-- Name: security_xirr_valuation_flows; Type: VIEW; Schema: public; Owner: postgres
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
  WHERE ((h.quantity_held <> (0)::numeric) AND (v.current_value IS NOT NULL));


ALTER VIEW public.security_xirr_valuation_flows OWNER TO postgres;

--
-- Name: security_xirr_cash_flows; Type: VIEW; Schema: public; Owner: postgres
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


ALTER VIEW public.security_xirr_cash_flows OWNER TO postgres;

--
-- Name: total_portfolio_valuation; Type: VIEW; Schema: public; Owner: postgres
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


ALTER VIEW public.total_portfolio_valuation OWNER TO postgres;

--
-- Name: total_net_worth; Type: VIEW; Schema: public; Owner: postgres
--

CREATE VIEW public.total_net_worth AS
 SELECT COALESCE(total_portfolio_value, (0)::numeric) AS investment_portfolio_value,
    COALESCE(( SELECT sum(r.balance) AS sum
           FROM public.retirement_account_balances r), (0)::numeric) AS retirement_balance,
    (COALESCE(total_portfolio_value, (0)::numeric) + COALESCE(( SELECT sum(r.balance) AS sum
           FROM public.retirement_account_balances r), (0)::numeric)) AS total_net_worth
   FROM public.total_portfolio_valuation p;


ALTER VIEW public.total_net_worth OWNER TO postgres;

--
-- Name: TABLE account_security_transaction_calculations; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.account_security_transaction_calculations TO portfolio_api;


--
-- Name: TABLE account_security_holdings; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.account_security_holdings TO portfolio_api;


--
-- Name: TABLE account_security_valuations; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.account_security_valuations TO portfolio_api;


--
-- Name: TABLE account_security_totals; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.account_security_totals TO portfolio_api;


--
-- Name: TABLE account_portfolio_valuations; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.account_portfolio_valuations TO portfolio_api;


--
-- Name: TABLE classification_valuations; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.classification_valuations TO portfolio_api;


--
-- Name: TABLE current_security_holdings; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.current_security_holdings TO portfolio_api;


--
-- Name: TABLE portfolio_summary; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.portfolio_summary TO portfolio_api;


--
-- Name: TABLE portfolio_reporting_reconciliation; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT ON TABLE public.portfolio_reporting_reconciliation TO portfolio_api;


--
-- Name: TABLE security_xirr_valuation_flows; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.security_xirr_valuation_flows TO portfolio_api;


--
-- Name: TABLE security_xirr_cash_flows; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.security_xirr_cash_flows TO portfolio_api;


--
-- Name: TABLE total_portfolio_valuation; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.total_portfolio_valuation TO portfolio_api;


--
-- Name: TABLE total_net_worth; Type: ACL; Schema: public; Owner: postgres
--

GRANT SELECT,INSERT,DELETE,UPDATE ON TABLE public.total_net_worth TO portfolio_api;


--
-- PostgreSQL database dump complete
--


COMMIT;
