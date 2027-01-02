# Intraday FX Rates and Shared Header Display

## Overview

This feature adds a frequently refreshed USD/INR rate for current portfolio
valuation and displays the selected rate in the shared application header.

Intraday FX data is deliberately stored separately from the existing daily FX
history. This keeps historical valuation and return calculations based on the
daily data source and avoids changing their behaviour.

## FX data sources

### Daily FX rates

- Existing daily FX refresh remains unchanged.
- Daily rates continue to be stored in `fx_rates`.
- Daily rates remain the source for historical valuation and XIRR calculations.
- Current valuation uses daily FX as a fallback when no sufficiently fresh
  intraday rate is available.

### Intraday FX rates

- Provider: Yahoo Finance.
- Instrument: `USDINR=X`.
- Interval: one-minute candles.
- Only completed candles are accepted.
- The stored `quote_time` represents the candle close time, in UTC.
- Empty or unavailable provider data is treated as no data.
- Intraday refresh is independent of NSE market hours.

Yahoo Finance intraday data can be sparse or delayed. The application therefore
does not assume that a successful provider response necessarily contains a
fresh candle.

## Database

Migration:

`migrations/20261230_create_fx_intraday_rates.sql`

Table:

`fx_intraday_rates`

The table stores the currency pair, candle timestamp, OHLC values, provider and
fetch timestamp.

The primary key is:

`(base_currency, quote_currency, quote_time)`

The storage layer uses an upsert so repeated retrieval of the same candle does
not create duplicate records.

## Refresh integration

Intraday FX refresh is integrated into the quote refresh worker.

- It runs after the worker acquires its advisory lock.
- It runs before the stock quote cooldown check.
- It therefore remains independent of the stock quote cooldown.
- FX refresh failures are logged and recorded in job state.
- An FX failure does not prevent the stock quote batch from running.
- FX job-state timestamps are serialized as ISO-8601 strings before JSON
  persistence.

The regular dashboard refresh interval is 60 seconds. The stock quote refresh
cooldown is 45 seconds.

The daily scheduled FX refresh remains a separate process and is not replaced
by this intraday refresh.

## Current valuation selection

Current valuation selects the latest rate for each currency pair using this
priority:

1. A completed intraday rate no more than 10 minutes old.
2. Otherwise, the latest available daily rate.

Intraday timestamps are checked in UTC. Future-dated and stale intraday rates
are ignored.

The selected FX metadata includes its source and, for intraday data, its
`quote_time`.

Historical valuation and XIRR continue to use daily FX data only.

## Shared header display — subsequently removed

The original implementation displayed the USD/INR rate in the shared
template `templates/base.html`, using `static/js/fx-header.js` to fetch
`GET /api/fx/current`.

The indicator was subsequently removed from the shared header as part
of the responsive frontend refinement, to keep the header compact on
desktop and mobile.

The backend endpoint remains available and continues to return the
selected rate, source, freshness status and corresponding timestamp/date.
The standalone JavaScript file was retained for possible future reuse.

This UI removal does not disable intraday FX refresh, current valuation
selection or the daily FX fallback. Historical valuation and XIRR
continue to use daily FX data only.

See `docs/FRONTEND_UI_AND_PWA.md` for the current frontend behaviour.

## Tests

The feature includes tests for:

- Yahoo intraday candle selection and unfinished-candle rejection.
- Empty provider responses and provider errors.
- Intraday model validation.
- Storage upsert behaviour and latest-rate retrieval.
- Intraday service success, no-data and failure paths.
- Current valuation priority, freshness and daily fallback.
- Worker integration and isolation of FX failures from stock refresh.
- Serialization of the FX candle timestamp in worker job state.

The complete test suite was run after the worker timestamp serialization fix:

`python -m unittest discover -s tests`

Result: 330 tests passed.

## Deployment notes

The database migration has already been applied to the application database.

The Flask service was restarted after the application changes, and the
`/api/fx/current` endpoint and shared header display were verified.

When deploying this feature to another environment:

1. Apply the intraday FX table migration.
2. Deploy the application and static asset changes.
3. Restart the Flask service.
4. Verify `GET /api/fx/current` and the shared header display.

No historical FX data migration is required.
