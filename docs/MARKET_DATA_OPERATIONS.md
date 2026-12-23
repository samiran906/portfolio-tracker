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
