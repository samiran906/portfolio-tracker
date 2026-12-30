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
