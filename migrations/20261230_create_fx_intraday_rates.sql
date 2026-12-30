BEGIN;

CREATE TABLE public.fx_intraday_rates (
    quote_time TIMESTAMPTZ NOT NULL,

    base_currency VARCHAR(3) NOT NULL,
    quote_currency VARCHAR(3) NOT NULL,

    open_rate NUMERIC(18, 8),
    high_rate NUMERIC(18, 8),
    low_rate NUMERIC(18, 8),
    close_rate NUMERIC(18, 8) NOT NULL,

    provider VARCHAR(32) NOT NULL,
    fetched_at TIMESTAMPTZ NOT NULL DEFAULT NOW(),

    CONSTRAINT pk_fx_intraday_rates
        PRIMARY KEY (base_currency, quote_currency, quote_time),

    CONSTRAINT chk_fx_intraday_base_currency
        CHECK (base_currency ~ '^[A-Z]{3}$'),

    CONSTRAINT chk_fx_intraday_quote_currency
        CHECK (quote_currency ~ '^[A-Z]{3}$'),

    CONSTRAINT chk_fx_intraday_distinct_currencies
        CHECK (base_currency <> quote_currency),

    CONSTRAINT chk_fx_intraday_positive_values
        CHECK (
            close_rate > 0
            AND (open_rate IS NULL OR open_rate > 0)
            AND (high_rate IS NULL OR high_rate > 0)
            AND (low_rate IS NULL OR low_rate > 0)
        ),

    CONSTRAINT chk_fx_intraday_high_low
        CHECK (
            high_rate IS NULL
            OR low_rate IS NULL
            OR high_rate >= low_rate
        )
);

CREATE INDEX idx_fx_intraday_latest
    ON public.fx_intraday_rates (
        base_currency,
        quote_currency,
        quote_time DESC
    );

COMMENT ON TABLE public.fx_intraday_rates IS
    'Completed intraday FX candles, separate from historical daily FX rates';

COMMENT ON COLUMN public.fx_intraday_rates.quote_time IS
    'UTC candle close timestamp';

COMMIT;
