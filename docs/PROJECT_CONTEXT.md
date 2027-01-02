# Portfolio Tracker — Project Context

**Last updated:** 22 December 2026 (Asia/Kolkata)
**Repository:** [samiran906/portfolio-tracker](https://github.com/samiran906/portfolio-tracker)  
**Default branch:** \`main\`  
**Last verified application/deployment checkpoint:** \`a4a4ccd\` — Add bank balance tracking and portfolio valuation improvements
**Current repository checkpoint:** `2ecaa43` — Implement current portfolio valuation endpoint (committed and pushed; Phase 2 validation/deployment still to be confirmed in the current server checkout)

This document is the entry point for anyone (including a new ChatGPT conversation) working on the Portfolio Tracker. It explains what the application is, where it runs, what has been implemented, the operational rules that must be respected, and where to read the deeper technical design.

---

## 1. What this project is

The Portfolio Tracker is a self-hosted personal investment and net-worth application. It tracks securities, broker accounts, cash balances, bank balances, retirement balances, classifications, historical valuations and investment performance.

The application is designed around a few important principles:

1. **Transactions are the source of holding history.** Security holdings should be derived from recorded BUY, SELL, BONUS and SPLIT transactions, not manually overwritten.
2. **Cash and securities are separate.** Broker wallet cash, direct-bank-funded trades, bank account balances and security holdings have different funding and valuation semantics.
3. **Historical valuations must remain reproducible.** An as-of-date report must only use information available on or before the selected date.
4. **A balance snapshot is an observation, not a contribution.** Saving a current bank or broker wallet balance must not create an investment cash flow or distort XIRR.
5. **Consolidated reporting is in INR.** Native security/account currency is retained where appropriate, with dated currency conversion for INR totals.
6. **Financial records are not to be changed casually.** Migrations, seed scripts and cleanup operations require review and explicit authorization.

## 2. Repository and runtime

| Item | Current value |
|---|---|
| GitHub repository | \`samiran906/portfolio-tracker\` |
| Server working directory | \`/home/theboredeng/portfolio_api\` |
| Git branch | \`main\` |
| Backend | Python / Flask |
| Database | PostgreSQL 16 |
| Database name | \`portfolio_db\` |
| Gunicorn systemd unit | \`portfolio_flask.service\` |
| Local application listener | \`127.0.0.1:5050\` |
| Python environment | \`venv\` |
| Runtime database role (verified from \`.env\`) | \`portfolio_api\` |
| Application configuration | \`.env\` (contains secrets; never print or commit it) |

The deployed application is served through the user's domain and reverse-proxy setup. Gunicorn listens on the loopback address and port above.

### Useful project files

| Path | Responsibility |
|---|---|
| \`app.py\` | Flask application, routes, request validation, PostgreSQL access and JSON responses |
| \`dashboard_metrics.py\` | Dashboard metric SQL and aggregation/calculation logic |
| \`templates/\` | Server-rendered HTML templates |
| \`static/js/\` | Browser-side page behaviour and API calls |
| \`static/css/\` | Page styling |
| \`migrations/\` | Incremental PostgreSQL schema/function migrations |
| \`tests/\` | Python unittest suite |
| \`seed_development_data.py\` | Development/test data seeding script |
| \`market_data/\` | Market-data-related code area; inspect its current contents before extending it |
| \`docs/\` | Project documentation (these files) |

There is no assumption that the SQL files currently in \`migrations/\` constitute a complete database-from-zero schema. They are incremental changes made to an existing database. Inspect the actual database and existing function definitions before changing them.

## 3. Account inventory and funding model

The current account IDs and their intended roles are:

| ID | Account | Account type | Role | Funding model |
|---:|---|---|---|---|
| 1 | Zerodha | BROKER | PORTFOLIO | WALLET |
| 2 | INDmoney | BROKER | PORTFOLIO | WALLET |
| 3 | Paytm Money | BROKER | PORTFOLIO | DIRECT_BANK |
| 5 | NPS | Retirement/balance account | BALANCE_ONLY | NOT_APPLICABLE |
| 6 | EPS | Retirement/balance account | BALANCE_ONLY | NOT_APPLICABLE |
| 8 | Kotak Bank | BANK | PORTFOLIO | NOT_APPLICABLE |
| 9 | SBI Bank | BANK | PORTFOLIO | NOT_APPLICABLE |

The account type, account role and funding model are distinct concepts:

- **Account type** describes what the account is (for example BROKER or BANK).
- **Account role** determines whether its value contributes to the investment portfolio or is tracked as a balance-only asset.
- **Funding model** describes how a broker's securities are funded:
  - WALLET: broker trades are funded from a broker cash wallet.
  - DIRECT_BANK: security trades are directly funded from the linked bank account and must be represented differently in external cash-flow/XIRR calculations.
  - NOT_APPLICABLE: no broker funding model applies.

The funding model is stored on the accounts table. The allowed values are constrained by a PostgreSQL check constraint.

### Current security account associations

The development database has these active investment account/security associations:

- Zerodha: Asian Paints, HDFC Bank, ITC, NIFTYBEES, GOLDBEES and Reliance.
- INDmoney: Microsoft (MSFT) and Vanguard S&P 500 ETF (VOO), denominated in USD.
- Paytm Money: Nippon India Corporate Bond Fund Direct Growth (scheme 118814) and Nippon India Index Fund Nifty 50 Direct Growth (scheme 118741).

The association list is a current project snapshot, not a permanent limitation on future holdings.

## 4. Implemented capabilities

### Accounts and transactions

- Accounts can be managed with account type, role, base currency, active state and funding model.
- Security transactions include BUY, SELL, BONUS, SPLIT, DEMERGER_OUT,
  DEMERGER_IN and ESOP_GRANT. Linked demergers are managed as one grouped
  action; ESOP grants are recorded as zero-cost quantity additions.
- Demerger actions preserve the announced share ratio and official
  cost-allocation percentage, with an optional actual resulting-quantity
  override for fractional-entitlement handling.
- Quantities allow fractional units.
- Cash transactions include DEPOSIT, WITHDRAWAL and DIVIDEND.
- Account transfers are recorded separately from deposits and withdrawals.
- Paytm Money is configured as DIRECT_BANK; account cash transaction UI/API excludes it to avoid treating direct security purchases as wallet-funded cash activity.

### Wallet cash

- Current wallet balances are stored in \`account_wallet_cash\`.
- Dated snapshots are stored in \`account_wallet_cash_history\`.
- Zerodha wallet currency is INR; INDmoney wallet currency is USD.
- Saving a wallet balance also records/updates that account's snapshot for the current Asia/Kolkata date.
- Historical valuations use the latest wallet snapshot on or before the valuation date, with ledger fallback where no snapshot exists.

### Bank balances

- Dated bank snapshots are stored in \`account_bank_balance_history\`.
- Kotak (account 8) has one total balance field.
- SBI (account 9) has two allocation fields:
  - Global Market allocation.
  - Indian Market allocation.
- SBI total bank value is the sum of the two allocation fields.
- A save is an observation of the account balance, not a deposit/withdrawal.
- Same-account, same-day saves update the day's existing row.
- The API uses the Asia/Kolkata calendar date.

The user has saved current snapshots dated 6 December 2026 with these values:

| Account | Saved balance |
|---|---:|
| Kotak Bank | ₹1,50,000 |
| SBI — Global Market | ₹10,000 |
| SBI — Indian Market | ₹1,00,000 |
| SBI total | ₹1,10,000 |

These are the user's saved snapshots, not the earlier synthetic ledger-derived values.

### Dashboard and retirement balances

- The dashboard reports portfolio value, invested capital, return, XIRR, bank balance, debt investments, emergency fund, retirement balance and net worth.
- NPS and EPS are tracked as BALANCE_ONLY accounts.
- Bank balances are included in portfolio value and net worth.
- Emergency Fund is defined as Kotak Bank balance plus Debt-classified investments. SBI is deliberately excluded because it is earmarked for market opportunities.
- The existing `GET /api/dashboard` route retains its historical/as-of-date behaviour. A separate read-only latest/current valuation is implemented at `GET /api/dashboard/current`; the frontend has not yet been switched to it. See [VALUATION_DESIGN.md](VALUATION_DESIGN.md) for the distinction and remaining integration work.

## 5. Current verified application checkpoint

At the last verified live deployment:

- Commit \`a4a4ccd\` was on \`main\` and pushed to \`origin/main\`.
- Flask service had been restarted and the new bank balance GET API returned HTTP 200.
- The API returned an empty list before the user first saved bank snapshots; the later snapshots are now saved.
- The bank API initially failed on write because the runtime role lacked table privileges. The issue was fixed by granting SELECT, INSERT and UPDATE on \`public.account_bank_balance_history\` to \`portfolio_api\`.
- The full test suite passed: **158 tests**.
- \`python -m py_compile app.py dashboard_metrics.py\`, \`node --check static/js/account-transactions.js\` and \`git diff --check\` passed at the checkpoint.

### Historical date versus the saved bank balances

The live dashboard payload previously showed valuation date 4 December 2026. The bank snapshots are dated 6 December 2026. A historical valuation for 4 December correctly ignores 6 December snapshots and therefore derives Kotak ₹1,45,000 and SBI ₹95,000 from the ledger.

This is not a failed save. It is a mismatch between the dashboard's historical valuation date and the user's expectation of a current overview. The recommended next design is to introduce a separate current-valuation path while preserving the historical functions. Do not solve this by weakening the historical as-of-date rules.

### Phase 1 — committed quote-cache integrity

The quote-cache integrity change is committed and pushed:

- Commit: `508a0f8` — Protect latest quote cache integrity.
- `market_data/storage.py`: `save_quote()` accepts only strictly newer
  quote timestamps and returns whether the upsert changed the stored row.
- `market_data/service.py`: stale rejected quotes return `no_data` with
  zero records written; Zerodha SGB quote failures do not fall back to Yahoo.
- Tests cover newer/older/equal timestamps and the SGB fallback behaviour.
- Full test suite: 162 tests passed.
- No database migration was required.
- Flask restart/deployment after this commit has not been verified.

The repository checkpoint and the last verified live application checkpoint
are different. Do not describe `508a0f8` or later commits as deployed until
deployment is explicitly checked.

## 6. Current valuation — Phase 2 implementation checkpoint

Phase 2 now provides a separate read-only latest/current valuation path.
Historical/as-of-date valuation and the existing `/api/dashboard` route remain
separate and unchanged.

### Implementation

- `GET /api/dashboard/current` is registered in `app.py`.
- The route calls `build_current_valuation(_fetch_all)` from `current_valuation.py`
  and serializes the result using `_json_safe`.
- Runtime/database failures return HTTP 503 with a generic unavailable message.
- The builder uses read-only SELECT statements and stored observations. It does
  not poll providers, refresh prices, write snapshots or mutate records.
- No Phase 2 migration was required. No frontend switch is included. The endpoint is implemented but must be revalidated from the current server checkout before further integration.
- Historical `/api/dashboard` and historical SQL functions were not replaced.

### Implemented rules

**Holdings:** latest calculated row per `account_security_id` from
`account_security_transaction_calculations`, ordered by `transaction_sequence
DESC`; positive quantities included. A non-zero holding with `closed_on`
populated is retained and flagged `NONZERO_HOLDING_WITH_CLOSED_DATE`.

**Security prices:** source is `LIVE_QUOTE` or `DAILY_CLOSE`; freshness is
`FRESH`, `STALE` or `MISSING`. Daily prices/NAVs come from `security_prices`.
A quote is eligible only for NSE exchange instruments with NSE provider
provenance, non-mutual-fund instrument type, matching currency and a non-future
timestamp. Newer valid observation wins; quote wins a same-date tie. Price
currency must match the security currency. Prices must be finite and > 0.
Invalid/mismatched observations are warned and rejected. Mutual funds use
published NAV history, not quote cache.

**Freshness:** security prices and automated FX older than three calendar days
are `STALE`. Last-known stale values remain visible but make overall status
`INCOMPLETE`. Missing values are never silently replaced with zero.

**FX:** INR conversion is identity. Latest direct rate is preferred; otherwise
the inverse rate is inverted. Rate date/provider/status are returned. Missing
FX means no INR conversion. A missing security price does not also create a
false missing-FX warning.

**Cash:** Zerodha and INDmoney use `account_wallet_cash`; Paytm Money
(`DIRECT_BANK`) uses `account_cash_balances` as derived ledger cash; banks use
`account_bank_balance_history`; NPS/EPS use `account_balance_snapshots`.
Manual wallet, bank and retirement snapshots do not receive age-based stale
status. Their dates/timestamps are exposed.

**Bank integrity:** a valid bank snapshot has either a single `balance`, or
both `global_market_balance` and `indian_market_balance`. SBI requires both
allocations. If a newer incomplete snapshot exists, the latest older valid
snapshot is retained and `NEWER_INCOMPLETE_BANK_SNAPSHOT` is exposed. This
warning makes the overall valuation `INCOMPLETE`.

**Consolidation:** portfolio value includes securities and cash/bank balances
for active `PORTFOLIO` accounts. Retirement balances are added for net worth,
not portfolio value. SBI remains excluded from Emergency Fund; the existing
Emergency Fund definition remains Kotak Bank plus Debt-classified investments.

### Response

The endpoint returns `valuation_date`, `generated_at`, `currency`, `status`,
`portfolio_value_inr`, `retirement_value_inr`, `net_worth_inr`, `accounts[]`,
`securities[]`, `retirement_accounts[]` and `data_quality`. Per-component
source, date/time, native currency, INR value, freshness, FX metadata and
data warnings are included where applicable. Different components may have
different observation timestamps.

### Verification — 12 December 2026

- `current_valuation.py` and its tests compiled.
- Full Python unittest suite: **191 tests passed** after price validation,
  missing-FX reporting and incomplete-bank-snapshot status fixes.
- This is a local test checkpoint; it does not prove deployment.
- No Phase 2 migration, database write, service restart, deployment, commit,
  push or frontend switch is recorded.
- Live quote polling, scheduled refresh, SSE/WebSocket and visibility-aware
  browser refresh remain future work.

### Remaining work

1. Compare endpoint output with the existing dashboard using read-only checks.
2. Review response requirements before any frontend change.
3. Add route/integration tests where useful.
4. Keep historical XIRR and historical daily-change metrics outside this
   initial current-valuation increment.
5. Recheck live schema and Git status before future changes.

See `VALUATION_DESIGN.md` for the complete valuation rules and
`DATABASE_REFERENCE.md` for reusable database objects and query patterns.

## 7. Safe development workflow

Connect to the server, then:

~~~bash
cd ~/portfolio_api
source venv/bin/activate
~~~

Load database configuration for a psql command without printing credentials:

~~~bash
(
    set -a
    . ./.env
    set +a
    psql "$DATABASE_URL" -c "SELECT current_user, current_database();"
)
~~~

Run the complete test suite:

~~~bash
python -m unittest discover -s tests -v
~~~

Syntax checks commonly used:

~~~bash
python -m py_compile app.py dashboard_metrics.py
node --check static/js/account-transactions.js
git diff --check
~~~

Check Git state before any work:

~~~bash
git status -sb
git log -1 --oneline
~~~

Restart the service only when the user explicitly authorizes it:

~~~bash
sudo systemctl restart portfolio_flask.service
sudo systemctl status portfolio_flask.service --no-pager
~~~

### Database migration conventions

- Review the current database definition before changing a function.
- Run owner-level migrations as postgres when required, commonly with:
  \`sudo -u postgres psql -d portfolio_db -v ON_ERROR_STOP=1 -f migrations/<file>.sql\`.
- Use transactions and explicit guards where practical.
- Keep migration files in Git. They are the record of how an existing database was changed.
- Do not rerun a migration blindly; inspect whether it has already been applied and whether it is safe/idempotent.
- Do not delete migration files as temporary backups. They are durable project history.

### Git conventions

- Work on \`main\` unless a separate branch is deliberately created.
- Stage explicit file paths; do not use \`git add .\` or \`git add -A\` without reviewing every untracked item.
- Do not commit or push unless the user asks.
- Do not force-push.
- Keep local backups separate from source-controlled migrations.
- Check \`git status -sb\` before and after commits.

## 8. Important safety and collaboration rules

1. Do not execute, inspect, modify, stage, commit, delete or otherwise touch \`reset_portfolio_data.sh\`. It is a protected local script.
2. Do not modify real transactions, holdings, cash balances, bank snapshots or retirement snapshots without explicit user approval.
3. Do not rerun \`seed_development_data.py\` without explicit approval. It is a development-data tool, not a routine refresh job.
4. Do not manually run a batch price refresh or change historical prices without approval.
5. Do not restart Flask without explicit approval.
6. Do not commit or push without explicit approval.
7. Do not expose secrets from \`.env\`, tokens, credentials or account identifiers.
8. Prefer small patches with unique-anchor checks, backups and immediate tests. If an anchor does not match exactly, stop rather than guessing.
9. Inspect the actual PostgreSQL function body before changing valuation or XIRR logic.
10. Treat the database as the source of truth for current schema and data; treat migrations and code as evidence of intended behaviour.

## 9. Documentation map and how to use this folder

- [DATABASE_ARCHITECTURE.md](DATABASE_ARCHITECTURE.md): entities, tables, relationships, currencies, histories and permissions.
- [DATABASE_CHANGELOG.md](DATABASE_CHANGELOG.md): SQL migration history, applied/verified status, schema changes and planned database work.
- [DATABASE_SCHEMA_REFERENCE.sql](DATABASE_SCHEMA_REFERENCE.sql): schema-only PostgreSQL snapshot containing actual table, view, function, constraint and index definitions; reference only, not a migration.
- [VALUATION_DESIGN.md](VALUATION_DESIGN.md): historical valuation, cash treatment, XIRR, dashboard calculations and the proposed current valuation separation.
- [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md): chronological record of important changes, migrations, tests, deployment checkpoints and pending work.
- [DEVELOPMENT_WORKFLOW.md](DEVELOPMENT_WORKFLOW.md): agreed GitHub-first source review, SSH editing, testing, Git safety and approval workflow.

### Starting a new ChatGPT conversation

Ask the assistant to read the project context, workflow, database changelog, database architecture, valuation design and development log before making recommendations or changes. Consult the SQL schema reference for exact database definitions. Then ask it to inspect the current Git state and relevant source files. Documentation is a handover, not proof that the current checkout or database has not changed since the last update.

A useful opening instruction is:

> Read docs/PROJECT_CONTEXT.md, docs/DEVELOPMENT_WORKFLOW.md, docs/DATABASE_CHANGELOG.md, docs/DATABASE_ARCHITECTURE.md, docs/VALUATION_DESIGN.md and docs/DEVELOPMENT_LOG.md first. Consult docs/DATABASE_SCHEMA_REFERENCE.sql for exact recorded SQL definitions. Treat the docs as the project handover, check Git status, and inspect only the relevant source or live SQL objects when the documentation is insufficient or may be stale. Follow the change-control rules. Do not assume proposed work has been implemented or that a migration file has been applied.

## 10. 8 December 2026 — Database documentation and provider checkpoint

### Current provider-provenance implementation

The `security_quotes.provider` column has been added and verified in the
development database.

- Migration: `20261208_add_security_quote_provider.sql`
- Values: `NSE`, `Yahoo Finance`, `MFapi`, or NULL for legacy/unknown.
- Storage receives the actual provider selected by the market-data service.
- The strict newer-market-timestamp upsert guard remains in place.
- Full test suite: 163 tests passed.
- Migration applied and schema verified.
- Flask service restarted.
- Reliance Industries security ID 2 was refreshed successfully.
- API and database both confirmed provider `NSE`.

The code and migration changes remain uncommitted and unpushed at this
checkpoint. Do not claim they are on GitHub until a commit and push are
verified.

### Database inventory and reference snapshot

The development database inventory captured on 8 December 2026 contains
19 base tables, 24 views and 21 SQL functions.

`DATABASE_SCHEMA_REFERENCE.sql` is the schema-only PostgreSQL snapshot.
It includes actual object definitions and does not contain portfolio
transaction or balance data. It is a reference, not an executable migration.

`DATABASE_CHANGELOG.md` is the authoritative register of SQL changes,
migration status and planned database work.

### Continuity rule

A new ChatGPT conversation should use the docs folder as its starting point.
It should not repeat broad database inspections by default. It should inspect
only the specific live objects or data required when the documented state
may be stale, incomplete or insufficient.

The user confirms that all known Python and SQL project changes have been
coordinated through ChatGPT discussions. Future code and database changes
must follow the documented proposal, approval, execution, testing and
recordkeeping workflow.

## Database Query Minimisation — Mandatory Project Rule

Before requesting any database query from the user, first consult
`docs/DATABASE_REFERENCE.md`, relevant project documentation, and the
existing application code, SQL functions and views.

Reuse previously verified information wherever possible. Ask for a new
database query only when information is genuinely missing, ambiguous, or
requires live verification. Explain why the query is necessary and what it
will establish. Document newly discovered facts to avoid repeating queries
in future development sessions.

This rule applies to every new chat and every future development task.


## 11. 13 December 2026 — Live quote refresh implementation

### Objective

Introduce a controlled server-side quote refresh mechanism for the current
portfolio valuation. Refreshes should be limited to supported traded
instruments and active exchange sessions. The historical daily price/NAV
pipeline remains independent.

### Quote result semantics

The quote refresh service distinguishes four outcomes:

| Status | Meaning |
|---|---|
| `success` | A newer quote was accepted and saved. |
| `unchanged` | A valid quote was received, but its timestamp was equal to or older than the cached quote. |
| `no_data` | The provider returned no usable quote. |
| `failed` | The provider request or quote processing failed. |

The strict timestamp guard in `security_quotes` remains unchanged:
only a strictly newer `quote_time` can replace the cached quote.

A rejected older/equal quote is not a provider no-data event. It is reported
as `unchanged`, with zero records written.

### Quote batch scope

- Live quote refresh is restricted to `STOCK` and `ETF`.
- `MUTUAL_FUND` instruments are excluded from the quote batch.
- Mutual-fund daily NAV history continues through the existing history
  refresh pipeline.
- The batch checks that a security has one unambiguous active association.
- Provider refreshes are sequential, with a one-second delay between
  eligible securities.
- Existing provider routing and fallback rules remain in
  `market_data/service.py`.

### Exchange sessions

`market_data/market_sessions.py` provides exchange-session checks.

| Market | Calendar | Regular session |
|---|---|---|
| Indian equities | XNSE | 09:15–15:30 Asia/Kolkata |
| US equities | XNYS | 09:30–16:00 America/New_York |

The calendar checks weekends and full exchange holidays. US half-days use
the `half_day` category and close at 13:00 New York time.

Unsupported currencies fail closed and are skipped rather than sent to a
provider without a known market session.

These are standard-session checks. Special sessions and ad-hoc exchange
announcements, including special Indian sessions, are not automatically
guaranteed by this implementation and may require calendar updates.

### Refresh endpoint and concurrency

- Endpoint: `POST /api/market-data/quotes/refresh`
- Cooldown: 60 seconds.
- PostgreSQL advisory locking prevents concurrent batch execution.
- Completion time is persisted in `market_data_refresh_state`.
- The cooldown is recorded only after a completed batch.
- A lock already held returns HTTP 202.
- An active cooldown returns HTTP 429.
- A completed batch returns HTTP 200.
- An execution error returns HTTP 500.

The migration file is
`migrations/20261212_add_market_data_refresh_state.sql`.
The presence of `market_data_refresh_state` and its
`refresh_key` / `last_completed_at` columns was verified during the
development preflight.

### Files involved

- `market_data/service.py` — quote outcome classification.
- `market_data/flask_routes.py` — refresh endpoint and locking/cooldown.
- `market_data/quote_batch.py` — eligible-security filtering and batch results.
- `market_data/market_sessions.py` — exchange sessions and holiday checks.
- `requirements.txt` — `holidays>=0.90,<1`.
- `tests/test_service.py`
- `tests/test_flask_routes.py`
- `tests/test_quote_batch.py`
- `tests/test_quote_refresh_route.py`
- `tests/test_market_sessions.py`

### Verification — 13 December 2026

- Full Python unittest suite: **217 tests passed**.
- Market-session tests: 10 passed.
- Python compilation: passed.
- `git diff --check`: passed.
- NSE and XNYS full holiday calendars loaded successfully using
  `holidays==0.110`.
- XNYS half-day lookup verified for 27 November and 24 December 2026.
- The route test simulates an open market session so it is deterministic
  on weekends and outside trading hours.

This is a local working-tree implementation checkpoint. It is not yet
recorded as committed, pushed or deployed. Flask has not been restarted
for this increment.

### Remaining work

1. Update and review project documentation and the final source diff.
2. Recheck the migration's application status before treating the database
   change as deployed.
3. Obtain explicit approval before restarting Flask.
4. After restart, verify the refresh endpoint and quote-cache behavior.
5. Dashboard browser polling while visible remains separate frontend work;
   this implementation does not itself implement browser polling or SSE.


### Final review checkpoint — 21 December 2026

- Database preflight connected as `portfolio_api`.
- `market_data_refresh_state` and both expected columns exist.
- Required SELECT, INSERT and UPDATE privileges are present.
- Additional batch validation covers numeric-string security IDs and
  malformed active-association counts.
- The 219-test suite passed before these final two regression tests were
  added; the final full Python unittest suite passed: 221 tests.
- No service restart, commit, push or migration execution has occurred.

## Latest verified status — 22 December 2026

### Current valuation and live quote implementation

- Phase A allows Yahoo Finance quotes for stock and ETF current valuations,
  while retaining NSE eligibility for NSE-listed securities.
- Phase B uses Yahoo Finance one-minute intraday bars for live quote
  refreshes. Daily historical price retrieval remains on the one-day
  interval and is independent of dashboard usage.
- Intraday timestamps are normalized to UTC, using the exchange timezone
  when the provider returns a naive timestamp.
- Mutual funds continue to use daily NAV history and are not included in
  the live quote refresh workflow.

### Tests and deployment

- Full Python unittest suite passed: **225 tests**.
- `git diff --check` passed.
- Phase A and Phase B were deployed after an approved service restart.
- The current dashboard API returned a valid `COMPLETE` response.
- NSE batch quote refresh was verified successfully.
- Yahoo Finance provider smoke tests for AAPL and MSFT returned valid
  intraday data.

### Outstanding verification

- Verify persisted Yahoo Finance intraday quotes for US securities during
  an active US market session, with the dashboard open.
- The after-hours batch test correctly skipped US securities because the
  US market was closed. It therefore did not verify the US batch persistence
  path.
- Historical dashboard behaviour and daily historical-price retrieval
  remain outside the live quote refresh workflow.

### Working-tree checkpoint

The Phase A and Phase B implementation changes are not committed or pushed.
The intended tracked implementation and test files at this checkpoint are:

- `current_valuation.py`
- `tests/test_current_valuation.py`
- `market_data/providers/yfinance_provider.py`
- `tests/test_yfinance_provider.py`

Existing backup and other untracked files are intentionally left untouched.
\n

## Latest project checkpoint — 23 December 2026

### Repository and deployed development features

The current GitHub checkpoint is:

`982608b` — `Add live XIRR and daily performance metrics`

This commit is on `main` and `origin/main`. It includes the live XIRR
and daily-performance implementation. The full Python test suite passed
with **232 tests** at that checkpoint.

The current dashboard endpoint, `GET /api/dashboard/current`, returns
current valuation, live portfolio/account/security XIRR, daily metrics,
retirement and net-worth values, and data-quality information. The
dashboard was visually checked and the endpoint returned HTTP 200 with
status `COMPLETE`.

### Current local work — not committed

- `static/js/dashboard.js`: initial live-refresh delay of 8 seconds and
  refresh interval of 65 seconds. Visibility-aware pause/resume remains
  in place.
- `migrations/20261222_optimize_historical_xirr.sql`: applied
  optimization of historical account and classification XIRR.

The optimization migration has been applied to the development
database. PostgreSQL function-definition inspection confirmed that both
historical wrappers use the shared solver. Comparisons against the
original functions matched for all tested account and classification
results, including NULL results. Five post-migration GET /api/dashboard requests returned HTTP 200
and averaged 1.413 seconds, compared with the earlier observed baseline
of approximately 2.74 seconds (an observed improvement of approximately
48.4%). This is not a controlled benchmark.

Temporary query-profiling instrumentation has been removed from
`app.py`. The profiling investigation measured the historical
`GET /api/dashboard` endpoint at approximately 2.74 seconds and
identified account and classification XIRR calculations as major
contributors.

### Database migration status

- `20261222_add_live_xirr_solver.sql`: applied and verified in the
  development database.
- `20261222_optimize_historical_xirr.sql`: applied and verified.

The 8 December database schema inventory and schema-reference snapshot
are historical snapshots. They do not include later function additions.

### Continuity and safety

The older dated checkpoints in this document remain historical records.
Use this latest checkpoint for current repository status, while checking
the actual working tree and database before further changes.

Do not inspect, execute, modify, stage, commit, delete or otherwise touch
`reset_portfolio_data.sh`. Stage explicit reviewed paths only. Do not
commit or push the current local dashboard timing changes without
the user's explicit approval.

### 23 December 2026 — Initial cached-quote dashboard load

The dashboard now overlays the latest persisted current valuation
immediately after rendering historical dashboard data.

- Initial read: `GET /api/dashboard`.
- Cached current-value read: `GET /api/dashboard/current`.
- The cached read does not invoke market-data providers.
- If the cached read fails, historical dashboard data remains visible.
- The next provider refresh is delayed by 8 seconds after initial loading
  completes; subsequent refreshes use the existing 65-second interval.
- Browser visibility-aware pause/resume remains enabled.
- The full Python test suite passed: **232 tests**.
- JavaScript syntax and Git whitespace checks passed.
- Browser hard-refresh validation confirmed the expected behaviour.
- No database migration, API change or service restart was needed.

The implementation and documentation changes are local and have not yet
been committed or pushed. Review the working tree before the next Git
checkpoint.


## Latest project checkpoint — 28 December 2026

### Linked security demergers

The generalized linked demerger feature is implemented and production
validated. The master event is stored in `security_demerger_actions`;
two linked transaction legs are associated through
`security_transactions.demerger_action_id`.

- API: atomic create/update/delete action routes and grouped transaction
  event retrieval.
- Frontend: integrated into the existing Security Transactions form and
  grouped transaction history.
- Optional actual resulting quantity is separate from the official
  entitlement ratio and defaults to ratio-derived quantity when blank.
- Parent quantity is preserved and cost basis is transferred according
  to the official allocation percentage.
- Security-only generated XIRR flows are equal and opposite; they do not
  enter account, classification or total-portfolio XIRR.

### Production actions verified

- HUL to KWIL: 1:1 entitlement, 1.91% cost allocation, 20 shares and
  INR 909.06 transferred cost basis.
- ITC to ITC Hotels: 10:1 entitlement, 13.51% allocation, 12 actual
  shares recorded using the override and INR 4,053.29 transferred cost.
- ITC's fractional 0.5-share entitlement was excluded; no fractional
  cash settlement was recorded.
- Both actions' linked legs, resulting holdings and cost bases were
  inspected in production.

### Tests and deployment

- Full Python unittest suite: **255 tests passed**.
- Python compilation, JavaScript syntax and `git diff --check` passed.
- Both demerger migrations are applied and their relevant production
  schema objects were verified.
- `portfolio_flask.service` restarted successfully.
- Grouped transaction-events API returned HTTP 200.
- Account and total-portfolio XIRR cash-flow queries returned zero
  demerger-referenced rows; security XIRR contained the two generated
  demerger flows.

### Current local Git state

The demerger feature and documentation are being prepared for local
review and commit. Stage explicit reviewed paths only. Do not inspect,
modify, execute, stage, commit or delete the protected
`reset_portfolio_data.sh` or `reset_portfolio_data.sh.bak` files.
No GitHub push is included unless explicitly authorised.


## Latest project checkpoint — 29 December 2026

### ESOP grant support

`ESOP_GRANT` is supported in the existing Security Transactions workflow.
A grant records a positive quantity with NULL price and settlement amount.
It increases the holding quantity without increasing cost basis. The
transaction can be edited or deleted through the normal transaction
history workflow.

The current security-level XIRR policy excludes an entire account-security
from individual security XIRR when an ESOP grant exists on or before the
valuation date. The holding remains included in account, classification
and total-portfolio market valuations. No cash contribution or withdrawal
is created by the grant.

### Production example and verification

- KPIT Technologies (`KPITTECH`), Zerodha account.
- Grant date: 1 January 2020; quantity: 5 shares.
- The recorded transaction has NULL price and settlement amount.
- The holding calculation reports 5 shares, zero cost basis and zero
  average cost.
- As of 28 December 2026, the KPIT price was INR 539.90 and the five
  shares contributed INR 2,699.50 to securities market value.
- As of that date, Zerodha account terminal valuation was
  INR 2,978,364.39 and total-portfolio terminal valuation was
  approximately INR 5,993,764.71.
- Individual KPIT security XIRR flow checks returned zero transaction
  flows and zero valuation flows. Account and portfolio XIRR continued
  to use their aggregate terminal valuations.

These figures document the production verification snapshot; they are
not fixed values or expected future prices and returns.

### Migration, tests and deployment

- `20261229_add_esop_grant_support.sql` was applied to production
  `portfolio_db` and completed successfully.
- The production schema constraints, holding calculations and security
  XIRR functions were inspected after migration.
- Python compilation and JavaScript syntax checks passed.
- Full Python unittest suite: **255 tests passed**.
- `git diff --check` passed.
- `portfolio_flask.service` restarted successfully.
- Browser hard-refresh validation confirmed the ESOP transaction form
  displays the quantity field correctly and the five-share KPIT grant
  was recorded.

The production schema reference was refreshed from the live public schema
after the migration. The schema snapshot is a reference export, not a
migration. Preserve the local schema backup and stage only the reviewed
tracked schema reference.

## Historical preparation record — security return optimization (29 December 2026)

A security dashboard SQL optimization has been prepared for review:
`migrations/20261229_optimize_security_return_summary.sql`.

The proposed `security_return_summary` view batches latest-holding
selection from `account_security_transaction_calculations` instead of
depending on `security_summary`. The existing security XIRR cash-flow
function and solver are unchanged, preserving the existing ESOP and
demerger accounting boundaries.

Read-only validation matched all 88 current and candidate return-summary
rows exactly, with zero differences in either direction. The security
dashboard query plan measured 5,210.116 ms for the current query and
3,586.987 ms for the candidate, approximately 31.2% faster in the
observed run. Shared buffer hits decreased from 120,032 to 85,952.

**Historical status:** At the time of this entry, the migration was prepared but not yet applied. It was subsequently applied and verified, as recorded in the following performance-status section.

## Performance status — 29 December 2026

The security return summary optimization is now **APPLIED** to
`portfolio_db` and verified.

- Original view column names, order and types are preserved.
- The view returns 88 rows.
- Security dashboard SQL measured 3.600 seconds after application,
  versus 5.210 seconds before (approximately 30.9% faster in the
  observed comparison).
- Shared buffer hits decreased from 120,032 to 85,954.
- Five-run `/api/dashboard` average: 16.836 seconds, versus 18.35 seconds
  previously; all responses HTTP 200, 47,337 bytes.
- Five-run `/api/dashboard/current` average: 6.761 seconds, versus
  6.70 seconds previously; all responses HTTP 200, 69,018 bytes.

The next performance investigation is `classification_summary` joined
with `classification_return_summary`. Its previous query plan measured
approximately 4.98 seconds. Reinspect the live definitions and collect
a fresh query plan before preparing any further migration.

No commit or push has been performed. Do not apply any further migration
without explicit approval.


## Latest performance status — 2026-12-29

Classification reporting V2 is applied and validated.

- Both classification views passed parity validation with zero differing rows (five rows each).
- The dependent portfolio reconciliation view remains functional.
- Classification dashboard query execution improved from 5,023.666 ms to 2,119.821 ms (approximately 57.8%).
- `/api/dashboard` five-request average: 13.856 seconds, approximately 17.7% faster than the previous 16.836-second benchmark.
- `/api/dashboard/current` five-request average: 6.794 seconds, effectively unchanged from the previous 6.761-second benchmark.
- Both endpoints returned HTTP 200 for all five requests, with unchanged response sizes.
- No transaction or financial data was changed by this optimization.

Next performance investigation targets: latest security-price lookup/sorting and historical transaction-flow currency conversion. Treat these as separate candidate optimizations and require parity validation before application.

## Latest performance status — 2026-12-29 (Classification V3)

Classification summary V3 is applied and verified in `portfolio_db`.

- The `latest_prices` CTE now uses LATERAL backward index lookups through the existing `uq_security_prices_date` index.
- Exact parity: five candidate and five deployed rows, zero differences.
- All eight output columns and their types remain unchanged.
- `portfolio_reporting_reconciliation` remains functional and returns one row.
- Deployed classification summary execution: 470.196 ms before V3 and 262.360 ms after V3, approximately 44.2% faster.
- Shared buffer hits decreased from 6,342 to 5,019.
- Temporary disk reads and writes decreased from 790/793 to zero.
- The price-history sequential scan and external merge sort were eliminated.
- No transaction or financial data was modified.

The next investigation is converted-position processing and currency conversion. Do not combine this with classification XIRR transaction-flow changes. Require parity validation and explicit approval before applying another migration.

No Flask restart, Git staging, commit or push was performed.

## Latest performance status — 2026-12-29 (Classification V3–V5)

Classification reporting optimizations V3, V4 and V5 are applied and verified in `portfolio_db`.

### Deployed database state

- V3: `classification_summary` uses LATERAL backward index lookups through `uq_security_prices_date`.
- V4: `classification_summary` reuses valuation-date FX rates per distinct price currency.
- V5: `classification_return_summary` reuses historical FX rates per distinct transaction currency/date pair and retains valuation FX reuse and indexed latest-price lookup.
- Existing output schemas and types are preserved.
- V5 candidate parity returned five rows on each side and zero differences; all five XIRR values matched exactly.
- `portfolio_reporting_reconciliation` remains operational.
- No transaction or financial data was modified.

### Query performance

- `classification_summary`: 80.558 ms after V4, versus 262.360 ms after V3.
- `classification_return_summary`: 444.116 ms after V5, versus 1,675.039 ms before V5 (approximately 73.5% faster).
- V5 shared buffer hits: 5,714, down from 18,992.
- V5 temporary disk reads and writes: zero.

### API performance after V5

Five sequential requests per endpoint, all HTTP 200:

- `/api/dashboard`: 12.283-second average, 12.291-second median, 47,337 response bytes. Previous average: 13.690 seconds.
- `/api/dashboard/current`: 6.784-second average, 6.772-second median, 69,018 response bytes. Previous average: 6.744 seconds.

The full dashboard improved approximately 10.3% compared with the preceding benchmark. The current dashboard endpoint was effectively unchanged.

### Next performance target

Investigate `/api/dashboard/current` by profiling its individual SQL queries and application-side work. Collect fresh timings before proposing changes. Preserve exact financial-output parity and require explicit approval before applying any further migration.

No Flask restart, Git staging, commit or push was performed.

## Latest performance status — 29 December 2026 (Live XIRR batching)

The live valuation and security XIRR database optimization is applied and
verified in `portfolio_db`.

- `get_total_portfolio_valuation_as_of_date(date)` uses set-based
  latest-holdings selection.
- `get_all_security_xirr_cash_flows_as_of_date(date)` retrieves historical
  security cash flows in one batch.
- The original single-security cash-flow function remains available.
- Exact parity checks across 16 valuation dates returned zero differences.
- Batched cash-flow result: 1,258 rows across 87 eligible securities.
- Python integration in `live_performance.py` uses one batch query and
  groups results by account-security ID.
- Current terminal values, account XIRR, portfolio XIRR and the existing
  solver behaviour are preserved.
- Full Python test suite: 255 passed.

### Latest API benchmark

`/api/dashboard/current` five-request average:
- Before batch integration: 6.784 seconds.
- After batch integration: 2.727 seconds.
- Improvement: approximately 59.8%.
- All requests returned HTTP 200 with 69,018 response bytes.

`/api/dashboard` latest recorded average remains 12.283 seconds; it was
not rebenchmarked after this integration.

### Current project direction

The database optimization phase is paused. The next phase is application
and API code optimization, starting with profiling endpoint orchestration,
Python execution and response serialization. Further database changes
should be driven by fresh measurements and exact parity validation.

The two PostgreSQL recovery backups in `~/portfolio_backups` are retained.
The protected `reset_portfolio_data.sh` and
`reset_portfolio_data.sh.bak` files are also retained.

## Latest performance checkpoint — 29 December 2026 (Batched security return summary)

Migration `20261229_batch_security_return_summary.sql` is applied and
verified in `portfolio_db`.

### Database change

- Replaced per-account-security cash-flow retrieval in
  `security_return_summary` with the existing batched
  `get_all_security_xirr_cash_flows_as_of_date(date)` function.
- Aggregates cash flows by `account_security_id` in a
  `MATERIALIZED` CTE.
- Reuses the existing security XIRR solver.
- Preserves the seven-column view interface and the existing BUY/SELL,
  demerger, ESOP-grant exclusion and terminal valuation accounting rules.
- Baseline and candidate view comparison: 88 rows on each side,
  zero differences across all seven columns.
- Deployed view verification: 88 rows, 87 non-NULL XIRR values and
  one NULL XIRR value.
- No transaction or financial data was modified.

### Latest API performance

Five sequential requests per endpoint after warm-up:

- `/api/dashboard`: 6.235-second average, 6.234-second median,
  47,337 response bytes; all HTTP 200.
- `/api/dashboard/current`: 2.819-second average, 2.796-second median,
  69,018 response bytes; all HTTP 200.

Compared with the immediately preceding benchmark, `/api/dashboard`
improved approximately 21.1%. `/api/dashboard/current` was effectively
unchanged.

Compared with the earlier 12.283-second `/api/dashboard` baseline,
the current average is approximately 49.2% faster.

### Next database investigation

The latest `/api/dashboard` profiler measured 6.297 seconds total,
with 6.256 seconds in database fetches across 27 calls.

The largest remaining query is the account summary plus account XIRR
query at 2.226 seconds. The security summary query measured 1.945
seconds, classification summary 0.550 seconds and portfolio summary
0.539 seconds.

Investigate the account query execution plan before preparing another
optimization. Preserve account valuation, cash-balance and XIRR
semantics. Require exact parity validation and explicit approval before
applying another migration.

No Flask restart, Git staging, commit or push was performed for the
batched security return summary migration.

## Latest performance checkpoint — 29 December 2026 (Account query)

The `/api/dashboard` account query in `app.py` now uses a
MATERIALIZED `account_returns` CTE to avoid repeated evaluation
of `account_return_summary`. No database migration was required.

Validation:
- Exact query parity: 5 rows on each side, zero differences.
- Query plan: 2,225.206 ms before, 441.624 ms after.
- Shared buffer hits: 70,918 before, 9,038 after.
- Full unittest suite: 255 passed.

Latest five-request localhost averages:
- `/api/dashboard`: 4.491 s, median 4.480 s, 47,337 bytes.
- `/api/dashboard/current`: 2.711 s, median 2.747 s, 69,018 bytes.
- All requests returned HTTP 200.
- Improvements against the preceding benchmark: 28.0% and 3.8%.

The Flask service is deployed with two Gunicorn workers.
No financial data or database objects were modified.

Next: profile the updated dashboard and reassess remaining query
costs before selecting another optimization candidate.

## Latest performance checkpoint — 29 December 2026 (Security summary)

Prepared migration:
`migrations/20261229_optimize_security_summary.sql`

The candidate replaces per-security valuation calls with set-based
latest holdings and indexed backward price lookups. It reuses the
existing recursive holdings calculation and leaves batch security
XIRR unchanged.

Validation:
- Dashboard baseline and candidate: 88 rows each.
- Full dashboard parity including XIRR: zero mismatches.
- Portfolio reporting reconciliation: exact match.
- Original 14-column view interface preserved.

Performance:
- Original dashboard security query: 1,934.631 ms.
- Candidate dashboard security query: 571.378 ms.
- Improvement: approximately 70.5%.
- Candidate shared buffer hits: 6,212.
- No temporary I/O.

Status: migration applied and verified in portfolio_db.
No production database changes or Flask restart have occurred.


### Deployment checkpoint — 29 December 2026

The security summary optimization is now applied and verified.
Migration: `20261229_optimize_security_summary.sql`.

- 88 security rows; all valued.
- All 14 view columns and types preserved.
- Reconciliation parity: exact match.
- Flask service active; no restart required.

Latest five-request `/api/dashboard` benchmark:
- Average 3.052 s; median 3.049 s.
- Range 3.017–3.081 s.
- HTTP 200 for all requests; 47,337 bytes.
- 32.1% faster than the previous 4.491 s average.
- Approximately 61.4% faster than the original 7.903 s baseline.

The migration is deployed. No Git commit or push has been made.

## Application and market-data checkpoint — 30 December 2026

### Dashboard quote refresh

Dashboard quote refresh now runs asynchronously.

The refresh POST endpoint queues a background worker and returns a job
ID. The frontend polls the job-status endpoint rather than waiting for
provider calls to finish inside the original HTTP request.

Relevant modules:
- `market_data/quote_refresh_state.py`: atomic job-state persistence,
  inter-process locking and stale-job recovery.
- `market_data/quote_refresh_worker.py`: background quote batch,
  PostgreSQL advisory lock and cooldown handling.
- `market_data/flask_routes.py`: queue and status endpoints.
- `static/js/dashboard.js`: polling and refresh-state presentation.

The quote batch retains its existing provider scope. Mutual-fund NAV
history is refreshed through the historical market-data workflow.

### MFapi reliability

`market_data/providers/mfapi_provider.py` now applies bounded retries
to transient network failures and HTTP 429, 500, 502, 503 and 504
responses. It makes at most three attempts, with delays of 1 and
2 seconds. Non-retryable errors are surfaced without retrying.

Provider and asynchronous quote-refresh tests were added or updated.

## Frontend and PWA status — 2 January 2027

The application has a responsive, mobile-first shared UI.

- Shared template: `templates/base.html`
- Shared styles: `static/css/base.css`
- Theme controller: `static/js/theme.js`
- PWA registration/update handling: `static/js/pwa.js`
- Service worker: `static/service-worker.js`
- Manifest: `static/manifest.webmanifest`

The shared header provides desktop navigation and a compact mobile
layout. Mobile users have fixed bottom navigation for Dashboard,
Management, Securities and Transactions.

Light and dark themes are supported. The user's selection is saved
in local storage; the system colour preference is used when no
preference has been saved.

PWA support includes a manifest, SVG icons, root-scoped service worker,
versioned static-asset caching and an offline navigation fallback.
API responses and general application HTML are not cached, avoiding
the display of stale portfolio data as current information.

The dashboard initialization sequence has a guard against repeated
initialization in the same page context.

The USD/INR indicator is no longer displayed in the shared header.
Intraday FX refresh, valuation selection and the `/api/fx/current`
endpoint remain available.

Detailed implementation and deployment notes:
`docs/FRONTEND_UI_AND_PWA.md`.
