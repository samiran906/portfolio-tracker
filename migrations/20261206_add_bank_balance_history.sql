-- Bank balance snapshots are user-entered balance observations,
-- not cash-flow events.
--
-- Valuation starts from the latest snapshot and applies only
-- transactions and transfers dated after that snapshot.
-- Before the first snapshot, the ledger provides the balance.

CREATE TABLE IF NOT EXISTS public.account_bank_balance_history (
    account_id BIGINT NOT NULL
        REFERENCES public.accounts(id) ON DELETE CASCADE,

    balance_date DATE NOT NULL,

    -- Used for banks with a single total balance (e.g. Kotak).
    balance NUMERIC(20, 4),

    -- Used for SBI's two earmarked balances.
    global_market_balance NUMERIC(20, 4),
    indian_market_balance NUMERIC(20, 4),

    recorded_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT account_bank_balance_history_pk
        PRIMARY KEY (account_id, balance_date),

    CONSTRAINT account_bank_balance_history_nonnegative_ck
        CHECK (
            (balance IS NULL OR balance >= 0)
            AND (global_market_balance IS NULL OR global_market_balance >= 0)
            AND (indian_market_balance IS NULL OR indian_market_balance >= 0)
        ),

    CONSTRAINT account_bank_balance_history_shape_ck
        CHECK (
            (
                balance IS NOT NULL
                AND global_market_balance IS NULL
                AND indian_market_balance IS NULL
            )
            OR
            (
                balance IS NULL
                AND global_market_balance IS NOT NULL
                AND indian_market_balance IS NOT NULL
            )
        )
);

COMMENT ON TABLE public.account_bank_balance_history IS
    'User-entered bank balance snapshots. Snapshots are valuation baselines, not XIRR cash flows.';

COMMENT ON COLUMN public.account_bank_balance_history.balance IS
    'Total balance for a bank account with a single balance field, such as Kotak Bank.';

COMMENT ON COLUMN public.account_bank_balance_history.global_market_balance IS
    'SBI balance earmarked for global-market investments.';

COMMENT ON COLUMN public.account_bank_balance_history.indian_market_balance IS
    'SBI balance earmarked for Indian-market investments.';


CREATE OR REPLACE FUNCTION public.get_account_bank_balance_as_of_date(
    p_account_id BIGINT,
    p_valuation_date DATE
)
RETURNS TABLE (
    cash_balance NUMERIC,
    currency CHARACTER,
    balance_date DATE
)
LANGUAGE sql
STABLE
AS $function$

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

$function$;


ALTER FUNCTION public.get_account_bank_balance_as_of_date(BIGINT, DATE)
    OWNER TO postgres;

COMMENT ON FUNCTION public.get_account_bank_balance_as_of_date(BIGINT, DATE) IS
    'Returns bank cash as of a date using the latest saved balance snapshot plus later dated cash transactions and transfers. Falls back to ledger history before the first snapshot.';

