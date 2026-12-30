# Market Data Operations

## Historical price coverage

### Initial load

Every newly eligible security receives an initial request for the previous 10 calendar years of historical prices, whether or not it has transactions.

The first transaction date does not shorten this initial window.

The end date is inclusive and defaults to the current date in the Asia/Kolkata timezone. Use `--end-date YYYY-MM-DD` to override it.

Ten years is the requested date range, not a guarantee of ten years of daily observations. Actual coverage depends on listing date, provider availability, trading sessions, weekends, and market holidays.

### Incremental refresh

When price history exists, the normal planner starts five calendar days before the latest stored price date. This overlap allows recently revised or missing observations to be refreshed.

Returned price records are upserted. Existing records outside the requested date range are not deleted.

### Manual backfill

Use `--force-ten-year-history` with `--security-id` to request the full ten-year window for one eligible security, even when price history exists.

This option does not bypass eligibility safeguards, including the safeguard for securities with multiple active portfolio account associations.

## Batch CLI

Run commands from the project root with the application virtual environment activated:

```bash
cd ~/portfolio_api
source venv/bin/activate
```

The default mode is a dry run. It prints the plan without provider requests or database writes:

```bash
python -m market_data.batch_cli
```

Add `--execute` to fetch and store the planned history:

```bash
python -m market_data.batch_cli --execute
```

Limit a plan or execution to one security:

```bash
python -m market_data.batch_cli --security-id 12
python -m market_data.batch_cli --security-id 12 --execute
```

Preview a ten-year backfill:

```bash
python -m market_data.batch_cli --security-id 12 --force-ten-year-history
```

Execute it only after reviewing the plan:

```bash
python -m market_data.batch_cli --security-id 12 --force-ten-year-history --execute
```

`--force-ten-year-history` requires `--security-id`.

## FX history

USD/INR history is refreshed independently from security price history. `--include-fx` requests an FX refresh after a full batch execution. It is not run during dry runs or individual security refreshes.

For an FX-only refresh:

```bash
python -c "from market_data.batch_cli import run_fx_refresh; run_fx_refresh()"
```

## Operational safeguards

- Review the dry-run plan before using `--execute`.
- Use `--security-id` for single-security investigations and backfills.
- A ten-year requested window does not guarantee daily provider coverage.
- Security price refreshes and FX refreshes are separate operations.
- This workflow does not import or modify transactions, holdings, cost basis, or commissions.

## Dashboard quote refresh

The dashboard quote-refresh operation is asynchronous.

- POST `/api/market-data/quotes/refresh` queues a refresh and returns
  HTTP 202 with a job ID.
- GET `/api/market-data/quotes/refresh/<job_id>` returns the job state.
- The dashboard polls the status endpoint while the worker runs.
- The worker retains the PostgreSQL advisory lock and the existing
  cooldown, which starts after a completed batch.
- Job state is stored under
  `~/.local/state/portfolio-tracker/quote-refresh.json`.
- The worker log is written to
  `~/.local/state/portfolio-tracker/quote-refresh-worker.log`.

The dashboard quote batch refreshes its existing supported quote
instruments. Mutual-fund NAV history is handled by the historical
market-data batch workflow.

## MFapi retry behaviour

MFapi history and latest-NAV requests retry transient network failures
and HTTP 429, 500, 502, 503 and 504 responses.

The provider makes at most three attempts, with 1-second and 2-second
delays between attempts. Other HTTP errors are not retried. Persistent
failures are returned as market-data errors and remain visible to the
batch report.

## Batched dashboard quote refresh — 30 December 2026

The dashboard quote-refresh worker uses provider-level batching to reduce
the number of external requests and avoid unnecessary per-security delays.
This applies to the dashboard's latest-quote refresh, not the daily
historical-price refresh.

### Provider routing

- **Zerodha:** NSE is the primary provider.
- **INDmoney:** Yahoo Finance is the primary provider.
- **Zerodha fallback:** If an eligible NSE quote request fails, the
  security is queued for Yahoo Finance fallback.
- **SGB Series GB:** NSE only. These securities are not sent to Yahoo
  Finance when NSE fails.
- **Mutual funds:** Excluded from this stock/ETF dashboard quote batch.
  Mutual-fund NAV history and refresh remain in the separate historical
  market-data workflow.

Successful NSE quotes are saved independently. Eligible Yahoo Finance
requests, including INDmoney primary requests and Zerodha fallback
requests, are collected and processed together. A failure for one Yahoo
ticker does not prevent other ticker results from being saved.

### NSE batching

The NSE batch uses a shared provider session/client rather than opening
a fresh client for every security. The explicit one-second delay between
NSE requests was removed; request pacing is delegated to the NSE
library's built-in rate limiter.

The normal single-security provider path remains available and continues
to use its own provider context.

### Yahoo Finance batching

Yahoo Finance batch retrieval uses two downloads for the collected
ticker set:

1. One-minute candles (`period="1d"`, `interval="1m"`) provide the
   latest available close as LTP and its timestamp.
2. Daily candles (`period="5d"`, `interval="1d"`) provide the current
   trading day's open, high and low, together with the previous
   completed trading day's close.

The current daily candle is checked against the latest intraday trading
date. A daily candle from a different date is not presented as today's
OHLC data.

The existing single-security Yahoo Finance quote method remains
available for callers outside the batch workflow.

### Eligibility and persistence

The batch retains existing security eligibility, account-association
and market-session checks. Quote timestamps and provider-specific
success/failure results are retained. Successful quotes are persisted
through the existing quote storage path.

No database schema or migration changes are required.

### Validation and benchmark results

The following measurements were recorded during the 30 December 2026
optimization:

- NSE standalone batch: 45 of 45 securities succeeded using one shared
  client in 14.99 seconds.
- Yahoo Finance standalone benchmark: 20 INDmoney tickers took 6.60
  seconds using sequential single-security requests, compared with
  1.68 seconds using batch downloads. All 20 succeeded and latest
  close values matched.
- Live Yahoo Finance batch benchmark: 43 of 43 eligible Yahoo tickers
  succeeded in 7.56 seconds using two Yahoo requests.
- Controlled Zerodha fallback validation: 5 of 5 eligible securities
  succeeded through Yahoo Finance after simulated NSE failures.
- A live dashboard quote refresh completed with 45 of 45 NSE securities
  successful, 45 records written and a job duration of 15.73 seconds.

These are individual benchmark and validation runs, not a load test.
Results depend on provider response times and market conditions.

The full automated test suite passed with 286 tests.

### Scope boundary

The daily historical-price refresh (`market_data/batch.py` and
`market_data/batch_cli.py`) was not changed. It remains a separate
background workflow.
