# Portfolio Tracker — Development Log

**Last updated:** 8 December 2026 (Asia/Kolkata)

This is a chronological record of significant project decisions, database changes, tests and deployment checkpoints. It is not a substitute for Git history or the SQL migration files. Use it to understand why a change was made and what remains to be done.

---

## 1. Baseline architecture and product decisions

The project evolved into a multi-account investment and net-worth tracker using Flask, PostgreSQL and a browser-based dashboard.

Important modelling decisions established before the December 2026 work:

- Accounts are separate from securities.
- An account_security association represents a specific security held in a specific account.
- Security transactions drive holding quantity and cost basis.
- BUY, SELL, BONUS and SPLIT are the chosen security transaction types.
- Quantities may be fractional.
- The user enters positive transaction quantities/amounts; type controls direction.
- The user chose not to add issuer and ISIN as required fields in the securities schema.
- Transaction date is the operative date; a separate settlement date was not required for the chosen design.
- Dividend income is handled at cash/account/portfolio level, not mixed into security XIRR.
- Bank cash is a portfolio asset; NPS and EPS are balance-only/retirement assets.
- The user's Emergency Fund policy includes Kotak Bank and Debt-classified investments, but excludes SBI funds earmarked for market opportunities.

## 2. 6 December 2026 — Broker funding model

### Problem

The portfolio had three broker accounts with different funding behaviour:

- Zerodha uses a broker wallet.
- INDmoney uses a broker wallet (USD).
- Paytm Money trades are directly funded from the bank rather than from a separate broker wallet.

Treating all three as wallet-funded would make invested-capital and XIRR calculations incorrect or double-counted.

### Changes

Migrations:
- migrations/20261206_add_account_funding_model.sql
- migrations/20261206_set_broker_funding_models.sql

Added accounts.funding_model with allowed values WALLET, DIRECT_BANK and NOT_APPLICABLE.

Configured:
- Zerodha: WALLET.
- INDmoney: WALLET.
- Paytm Money: DIRECT_BANK.
- Non-broker accounts: NOT_APPLICABLE.

Application changes:
- Account management API and UI expose the funding model.
- Account Transactions excludes DIRECT_BANK broker accounts from its cash transaction account choices.
- Security Transactions continue to allow Paytm Money holdings/trades.
- API validation rejects account cash transactions for the DIRECT_BANK broker.

## 3. 6 December 2026 — Direct-bank XIRR treatment

### Problem

Paytm Money's security BUY/SELL activity is funded directly by the linked bank. It should count as portfolio external investment flow, but the same flow must not be double-counted as broker wallet funding.

### Changes

Migration:
- migrations/20261206_add_direct_bank_xirr_flows.sql

Updated:
- get_account_xirr_cash_flows_as_of_date(...)
- get_total_portfolio_xirr_cash_flows_as_of_date(...)

For DIRECT_BANK accounts:
- BUY settlement is a negative investment cash flow.
- SELL settlement is a positive return/redemption flow.
- Cash ledger flows for that DIRECT_BANK broker are excluded.

For wallet brokers:
- Cash ledger deposits/withdrawals remain the source of external account funding flows.
- Security BUY/SELL trades are not independently counted as new external portfolio contributions.

The same distinction was applied in dashboard invested-capital, portfolio external-flow and per-account daily-flow SQL.

## 4. 6 December 2026 — Development seed data

The development seed script was updated to understand broker funding models.

File:
- seed_development_data.py

A development seed set was applied using marker:
- DEV-SEED-20261206

It created synthetic data across the configured account/security associations and account cash/wallet/retirement records. The then-verified security transaction total was 50:
- Zerodha: 30.
- INDmoney: 10.
- Paytm Money: 10.

Paytm's security transactions were retained; Paytm cash activities were not seeded.

**Important:** this is development/test data, not proof of real investment history. The user had separately discussed cleanup/reset planning. Do not rerun the seed script, remove the seed marker/data, or use reset_portfolio_data.sh without explicit authorization. Inspect the live database before assuming whether these records remain.

## 5. 6 December 2026 — Wallet history in historical valuations

### Problem

Historical valuation functions previously used current wallet cash in a way that could not reproduce the wallet balance on an earlier date. Dated wallet history was needed.

Migration:
- migrations/20261206_use_wallet_history_in_valuations.sql

The get_account_wallet_cash_as_of_date(account_id, valuation_date) helper reads the latest account_wallet_cash_history record on or before the requested date.

Both account-level and total-portfolio valuation functions were updated to use dated wallet history for Zerodha and INDmoney, with cash-ledger fallback when no qualifying wallet history record exists.

The user had seeded wallet snapshots on dates in November and December 2026. The current wallet balances at that checkpoint were:
- Zerodha: ₹41,744.21 INR.
- INDmoney: US$8,947.85 USD.

A historical FX rate function supports conversion of USD amounts into INR.

## 6. 6 December 2026 — Bank balance history

### User requirement

The user wanted a Current Bank Balance section below Wallet Cash in the Transaction page.

- Kotak Bank: one current total balance input.
- SBI: separate Global Market and Indian Market allocation inputs.
- SBI's total is their sum.
- Both banks belong in Portfolio Value and Net Worth.
- SBI is earmarked for market opportunities and should not contribute to Emergency Fund.
- Kotak is eligible for Emergency Fund.
- Bank snapshots should be recorded when the user saves them, not generated automatically every day.

### Database migration

Migration:
- migrations/20261206_add_bank_balance_history.sql

Created:
- account_bank_balance_history table.
- get_account_bank_balance_as_of_date(account_id, valuation_date) helper.

The helper uses a snapshot baseline and applies only subsequent dated movements. Before the first snapshot it falls back to the transaction/transfer ledger.

### Historical valuation integration

Migration:
- migrations/20261206_use_bank_balance_history_in_valuations.sql

Updated both:
- get_account_valuation_as_of_date(bigint,date).
- get_total_portfolio_valuation_as_of_date(date).

Both functions are owned by postgres and both call the bank balance helper. This dual integration matters because the total portfolio function calculates cash independently; changing only the account-level function would leave consolidated values unchanged.

### API and UI

Added API:
- GET /api/manage/bank-balances
- PUT /api/manage/bank-balances/8
- PUT /api/manage/bank-balances/9

Added a Current Bank Balance panel to templates/transactions.html with Kotak and SBI forms. Added frontend handlers in static/js/account-transactions.js:
- Load latest bank snapshots.
- Save Kotak total.
- Save SBI allocations.
- Calculate SBI total as inputs change.
- Display last-updated date.
- Validate non-negative values with no more than two decimal places.

### Permission issue found and fixed

The first live save returned HTTP 500. The Gunicorn journal identified:

~~~text
psycopg.errors.InsufficientPrivilege:
permission denied for table account_bank_balance_history
~~~

The runtime PostgreSQL role was identified as portfolio_api. The issue was fixed by granting SELECT, INSERT and UPDATE on public.account_bank_balance_history to portfolio_api. The API GET and save flow then worked.

### Saved user bank snapshots

The user subsequently saved snapshots dated 6 December 2026:

| Account | Snapshot |
|---|---:|
| Kotak Bank | ₹1,50,000 |
| SBI Global Market | ₹10,000 |
| SBI Indian Market | ₹1,00,000 |
| SBI total | ₹1,10,000 |

These saved snapshots should not be mistaken for the earlier 4 December ledger-derived values.

## 7. 6 December 2026 — Emergency Fund dashboard policy

The previous calculation used all bank balances plus Debt-classified investments. This incorrectly included SBI earmarked money.

dashboard_metrics.py was updated:
- BANK_VALUE_SQL continues to include all active PORTFOLIO bank accounts.
- KOTAK_BANK_VALUE_SQL separately fetches Kotak Bank.
- Emergency Fund is now Kotak Bank plus Debt investments.
- Bank Balance continues to show Kotak plus SBI.

The dashboard test was strengthened to distinguish combined bank value from Kotak-only value.

At the last live historical valuation (4 December 2026), the API reported:
- Bank Balance: ₹2,40,000.
- Debt investments: ₹11,813.4275.
- Emergency Fund: ₹1,56,813.4275.
- Portfolio Value: ₹26,49,668.2325.
- Retirement Balance: ₹3,06,000.
- Net Worth: ₹29,55,668.2325.

These figures are tied to the 4 December historical valuation and should not be described as live/current market values.

## 8. Testing and deployment checkpoint

At the completed bank-balance integration checkpoint:

- Full unittest suite: 158 tests passed.
- JavaScript syntax: node --check static/js/account-transactions.js passed.
- Python syntax: python -m py_compile app.py dashboard_metrics.py passed.
- Git whitespace check: git diff --check passed.
- Bank balance GET endpoint returned HTTP 200 after service restart.
- Dashboard API returned data successfully.
- Flask service: portfolio_flask.service.
- Local port: 5050.

The service restart was explicitly approved by the user after pre-flight validation.

## 9. Git checkpoint

The application changes were committed and pushed to GitHub:

- Commit: a4a4ccd
- Full SHA: a4a4ccdc258692d09dbd8a545c327f20174c59a3
- Message: Add bank balance tracking and portfolio valuation improvements
- Branch: main
- Remote: origin/main

At that time, the remaining local untracked paths included backup artefacts and reset_portfolio_data.sh. Temporary .bak files and a backups directory were later identified for cleanup. Cleanup should be verified using git status; do not assume every local artefact has been removed.

The reset_portfolio_data.sh script is protected and must not be inspected, executed, staged, committed, modified or deleted.

## 10. Decisions made

These are established decisions, not ideas awaiting confirmation:

- Keep bank balance snapshots separate from cash transaction records.
- Do not auto-create daily bank snapshots.
- Save Kotak as one total.
- Save SBI as two allocations and sum them for SBI's total value.
- Include SBI in Portfolio Value, Net Worth and total bank balance.
- Exclude SBI from Emergency Fund.
- Include Kotak in Emergency Fund.
- Include Debt-classified investments in Emergency Fund.
- Preserve historical as-of-date valuation.
- Treat dividends as cash/account/portfolio income rather than security XIRR.
- Treat Paytm Money as DIRECT_BANK.
- Treat Zerodha and INDmoney as WALLET.

## 11. Open design questions and next work

### Priority 1 — Phase 2 current valuation: implementation complete, validation pending

The separate current valuation builder and `GET /api/dashboard/current` endpoint
are implemented and recorded in Section 16. The earlier design-only status in
Section 14 is historical and has been superseded. Phase 2 implementation has
a prior test checkpoint of 191 passing tests, but the current server checkout
must be revalidated before treating that result as the latest validation.

Remaining validation:
- Re-run the complete unittest suite from the server's active `venv`.
- Confirm syntax compilation and `git diff --check`.
- Review endpoint behaviour and read-only guarantees with safe checks.
- Confirm the live database schema supports the read queries; do not write or
  mutate financial data during validation.
- Do not restart or deploy the service without explicit authorization.

### Priority 2 — Frontend integration and live/near-real-time market data

The user wants the dashboard to refresh displayed values approximately every minute while the web app is open.

Candidate sources discussed, not selected or integrated:
- Zerodha Kite Connect for Indian shares and ETFs.
- A provider such as Twelve Data for US holdings MSFT and VOO.
- Latest published official NAV for mutual funds.
- Latest USD/INR rate source.

Potential design:
- Provider integration runs on the server, not in browser JavaScript.
- Streaming provider connections update security_quotes.
- The dashboard current valuation endpoint uses those latest quotes.
- Browser refreshes the valuation response about every 60 seconds while visible and pauses when hidden.
- Show quote timestamp, stale state and market-closed state.
- Keep security_prices as historical daily price records.

### Priority 3 — Further data integrity and tests

- Add test coverage for snapshot followed by a later transaction/transfer.
- Test historical bank valuation before and after snapshot date.
- Test that total portfolio and account-level valuations agree for bank accounts.
- Test that a snapshot does not change external cash flow/XIRR contributions.
- Test cross-currency account transfer limitations before implementing currency conversion enhancements.
- Consider making Emergency Fund eligibility configurable rather than keyed to account name.

## 12. Documentation maintenance procedure

Update this log after each meaningful feature or schema change. Include:
- Date.
- User requirement/problem.
- Design decision.
- Source files changed.
- Migration names and whether applied.
- Tests run and result.
- Whether Flask was restarted.
- Commit SHA and whether it was pushed.
- Remaining limitations or follow-up work.

Do not turn proposals into completed changes. Label every future item as proposed/planned until implemented and verified.


## 13. 8 December 2026 — Phase 1 quote-cache integrity

### Requirement

Prevent a delayed or out-of-order provider response from replacing a newer
quote already stored for a security. Avoid using an inappropriate Yahoo
Finance quote fallback for Zerodha Sovereign Gold Bonds.

### Implementation

Committed and pushed to GitHub:

- Commit: `508a0f8ea44bdb805c2715625dd80378d16c9e13`
- Message: `Protect latest quote cache integrity`
- Branch: `main`
- Remote: `origin/main`

Files changed:

- `market_data/storage.py`
  - `save_quote()` only inserts or updates when the incoming `quote_time`
    is strictly newer than the stored timestamp.
  - Equal and older timestamps are rejected.
  - `save_quote()` returns a boolean indicating whether a row was inserted
    or updated.
- `market_data/service.py`
  - A quote rejected by storage is returned as `no_data`, with zero
    records written.
  - An NSE quote failure for an SGB does not trigger Yahoo Finance fallback.
- `tests/test_storage.py`
  - Covers newer quote acceptance and older/equal timestamp rejection.
- `tests/test_service.py`
  - Covers SGB fallback prevention and stale-quote reporting.

### Verification and deployment status

- Full Python unittest suite: 162 tests passed.
- `git diff --check`: passed.
- No database migration was required.
- The commit is present on `main` and `origin/main`.
- Whether Flask was restarted and the change deployed has not been verified.

This change protects the latest quote cache only. It does not implement
the separate current valuation path, a live quote feed, a shared refresh
worker, active viewer leases, SSE delivery or automatic browser refresh.

## 14. 8 December 2026 — Phase 2 current valuation design

### Objective

Separate current/latest portfolio valuation from historical/as-of-date
valuation. The current dashboard should use the latest valid observations
without weakening historical reproducibility.

### Confirmed design decisions

- Preserve existing historical SQL functions and their as-of-date behaviour.
- Build a separate current valuation path; the proposed initial endpoint is
  `GET /api/dashboard/current`.
- Use the latest calculated transaction sequence per account-security
  association to determine current quantity.
- Do not use `is_active` alone to determine whether a position has value.
  Positive quantity is relevant; zero quantity is excluded. A non-zero
  quantity with `closed_on` populated should be investigated.
- Separate `price_source` (`LIVE_QUOTE` or `DAILY_CLOSE`) from
  `freshness_status` (`FRESH`, `STALE` or `MISSING`).
- Automated security prices use a three-calendar-day stale threshold.
- Mutual funds use latest published NAV, not intraday traded quotes.
- Do not prefer an old cached quote merely because it exists. Quote timestamp
  and exchange-local session interpretation must be verified.
- Wallet and bank balances are manual observations: use the latest valid
  balance and preserve timestamps, but do not mark them stale based on age.
- SBI total is derived from both Global Market and Indian Market allocations.
  Both must be present; do not silently replace a missing allocation with zero.
- Automated FX uses the latest available rate and a three-calendar-day
  stale threshold. Same-currency conversion is 1.
- Missing security prices or FX rates must be surfaced as missing, not zero.
  The overall valuation is `INCOMPLETE` when a required component is missing.
- Preserve account funding and reporting boundaries: Paytm Money is
  `DIRECT_BANK`; Zerodha and INDmoney are `WALLET`; NPS/EPS are
  `BALANCE_ONLY`; SBI is excluded from Emergency Fund; Kotak plus Debt
  investments define Emergency Fund.
- Retirement snapshot selection/freshness still needs separate inspection.

### Database and data inspection findings

- `account_security_transaction_calculations` is a regular recursive view.
- The inspected development data had ten positive-quantity holdings.
- All ten inspected holdings had a daily price dated 7 December 2026.
- Four cached quotes were present, but their timestamps were in November.
  This demonstrates why the current path must not blindly prefer any cached
  quote over a more recent daily close.
- USD/INR data was available dated 7 December 2026.
- Zerodha and INDmoney wallet observations and Kotak/SBI bank snapshots
  were available dated 6 December 2026.
- SBI's general `balance` field was NULL; its two allocation fields are the
  source of its total.
- Wallet current/history selection, incomplete bank-snapshot handling and
  retirement snapshot semantics still require verification.

### Remaining work before implementation

1. Verify security instrument types and exchange/session timestamp conventions.
2. Inspect wallet save logic and determine the authoritative current/history row.
3. Define latest-valid bank snapshot handling for incomplete observations.
4. Inspect NPS/EPS storage and freshness semantics.
5. Design and test the current valuation SQL and response.
6. Compare current valuation output with the existing dashboard before switching
   any UI or endpoint.

### Status

Historical note: Phase 2 was design-only on 8 December 2026. That status was
superseded by the implementation recorded in Section 16 on 12 December 2026.

## 15. 8 December 2026 — Quote provider provenance and database documentation

### Quote provider provenance

The latest quote cache now records the actual provider that supplied the
accepted observation.

- Migration: `20261208_add_security_quote_provider.sql`
- Added nullable `security_quotes.provider TEXT`.
- Supported values: `NSE`, `Yahoo Finance`, `MFapi`.
- Legacy rows remain NULL because their provenance cannot always be
  established reliably.
- `MarketDataService.refresh_quote_result()` passes the provider returned
  by `_fetch_quote()` to `MarketDataStorage.save_quote()`.
- Storage validates the provider and persists it on insert/update.
- The existing strict newer-`quote_time` upsert condition remains unchanged.

### Verification

- Targeted storage/service tests: 43 passed.
- Full Python unittest suite: 163 passed.
- `git diff --check`: clean.
- Migration applied successfully using the PostgreSQL administrator role.
- Column nullability and provider check constraint verified in PostgreSQL.
- Flask development service restarted to load the updated Python code.
- Live Reliance Industries quote refresh succeeded through
  `POST /api/market-data/securities/2/quote`.
- API returned provider `NSE`, status `success`, and one record written.
- Database query confirmed provider `NSE` persisted for security ID 2.
- Observed quote: INR 1,327.10; market timestamp
  `2026-12-08 10:30:00+00`.

### Database documentation baseline

A live public-schema inventory was captured on 8 December 2026:

- 19 base tables
- 24 views
- 21 SQL functions

Created `docs/DATABASE_SCHEMA_REFERENCE.sql` using a schema-only PostgreSQL
dump. It captures actual definitions and excludes ownership and privileges.
It is a reference snapshot, not a migration.

Created `docs/DATABASE_CHANGELOG.md` as the durable SQL change register.
The database architecture document is being expanded with the object
inventory and key design boundaries.

### Repository and deployment status

The provider implementation and documentation changes are local working-tree
changes at this point. The provider migration has been applied to the
development database, and the development Flask service has been restarted
and tested.

No commit or push had been performed for this provider-provenance work at that historical checkpoint.
The three pre-existing modified documentation files have been preserved.
The protected `reset_portfolio_data.sh` has not been touched.

## 16. 12 December 2026 — Current valuation Phase 2 and database reference

### Current valuation implementation

- Added `current_valuation.py` with `build_current_valuation(_fetch_all)`.
- Added `GET /api/dashboard/current` in `app.py`.
- Existing `GET /api/dashboard` and historical/as-of-date SQL functions remain
  unchanged.
- The builder uses read-only SELECTs over stored observations. No provider
  polling or database writes are performed.
- No Phase 2 migration was required. No frontend switch, service restart,
  deployment, commit or push is recorded in this checkpoint.

### Implemented semantics

- Latest calculated transaction sequence per `account_security_id`; positive
  quantities included; non-zero closed positions flagged.
- Price source and freshness are separate. Mutual funds use NAV history;
  eligible live quotes are restricted to NSE-provenance NSE instruments.
- Price currency must match security currency; prices must be finite and > 0.
  Invalid/mismatched prices are rejected and warned.
- Newer valid price wins; quote wins same-date tie.
- Automated security prices and FX use a three-calendar-day stale threshold.
  Stale last-known values remain visible; missing values are not zero.
- INR identity conversion; direct FX preferred, inverse used if needed.
- Zerodha/INDmoney use current wallet snapshots; Paytm Money uses the
  `account_cash_balances` ledger view; banks use latest valid bank snapshots;
  NPS/EPS use latest non-NULL retirement snapshots.
- SBI requires both allocations. A newer incomplete bank snapshot retains the
  older valid balance, exposes `NEWER_INCOMPLETE_BANK_SNAPSHOT` and makes the
  overall status `INCOMPLETE`.
- Manual wallet, bank and retirement observations are not age-staled.
- Portfolio value includes PORTFOLIO-role assets; retirement is added for
  net worth. SBI remains excluded from Emergency Fund.

### Correctness fixes and verification

- Missing security price no longer creates a false missing-FX component.
- Zero/negative/non-finite prices are rejected; a valid daily price can be used
  when quote price is invalid.
- Newer incomplete bank snapshot contributes to overall INCOMPLETE status.
- Full Python unittest suite: **191 tests passed** after these changes.
- Syntax compilation of the current valuation module and its tests was part of
  the verification sequence.

### Database audit and documentation

A read-only public-schema audit of `portfolio_db` was exported on
12 December 2026 and used for `docs/DATABASE_REFERENCE.md`.

- 21 functions; no procedures were present in the function export.
- 24 regular views.
- 19 base tables in the documented inventory.
- Index definitions captured for the listed tables.
- Trigger query returned no public-schema trigger rows in the supplied export.
- Reference includes signatures/return types, purpose, view inventory, Phase 2
  query map, index inventory and query-reuse rules.
- The export did not include full table DDL or a full constraint catalogue;
  use the schema-only SQL snapshot or fresh live catalogue queries for those.

### Documentation scope

Updated only `PROJECT_CONTEXT.md`, `VALUATION_DESIGN.md` and
`DEVELOPMENT_LOG.md`; added `DATABASE_REFERENCE.md`. No other documentation
file is to be changed as part of this update. The database itself was not
modified by the audit or documentation work.


## 17. 13 December 2026 — Controlled live quote refresh and market sessions

### Requirement

The current valuation needs more recent traded-security prices without
unnecessarily polling providers when exchanges are closed. Quote refresh
must not overwrite a newer cached observation with an older or equal
provider response.

Mutual funds must continue to use their published NAV history rather than
being included in the live traded-security quote batch.

### Design decisions

- Only `STOCK` and `ETF` instruments participate in the live quote batch.
- Mutual-fund NAV history remains part of the independent history refresh.
- Quote refresh is sequential, with a one-second delay between eligible
  securities.
- A 60-second server-side cooldown limits refresh frequency.
- A PostgreSQL advisory lock prevents concurrent batch execution.
- Cooldown completion is persisted only after a completed batch.
- Market-session checks run before a provider request.
- Unsupported currencies fail closed.

### Quote outcome classification

The service now distinguishes:

- `success`: newer quote accepted and saved.
- `unchanged`: valid quote received but rejected by the strict timestamp
  guard because it is equal to or older than the cached observation.
- `no_data`: provider returned no usable quote.
- `failed`: provider request or processing failed.

This supersedes the earlier `no_data` classification for an older/equal
quote. The database timestamp guard itself is unchanged.

### Exchange-session implementation

Added `market_data/market_sessions.py`.

- NSE (`XNSE`): 09:15–15:30 Asia/Kolkata.
- US equities (`XNYS`): 09:30–16:00 America/New_York.
- Weekends and full exchange holidays are skipped.
- US half-days are read using the lowercase `half_day` category and use
  a 13:00 New York close.
- Holiday calendars are cached by market, year and category.
- Unsupported currencies and invalid timezone-naive test timestamps
  are rejected safely.

The implementation uses `holidays>=0.90,<1`. The installed version
verified on the development server was 0.110. Its XNYS calendar returned
the 2026 half-days 27 November and 24 December.

Special sessions and ad-hoc exchange schedule changes are not automatically
guaranteed by the standard calendar implementation.

### Endpoint and persistence

Added the batch endpoint:

`POST /api/market-data/quotes/refresh`

The route uses a PostgreSQL advisory lock and a 60-second persisted cooldown
in `market_data_refresh_state`.

The migration file is:

`migrations/20261212_add_market_data_refresh_state.sql`

The table and its `refresh_key` and `last_completed_at` columns were
confirmed present during the database preflight. Do not infer deployment
or migration execution solely from the presence of the local migration file.

Expected route outcomes:

- HTTP 200: batch completed.
- HTTP 202: another refresh owns the advisory lock.
- HTTP 429: cooldown is active.
- HTTP 500: refresh execution failed.

### Files changed or added

Modified:
- `market_data/flask_routes.py`
- `market_data/service.py`
- `requirements.txt`
- `tests/test_flask_routes.py`
- `tests/test_service.py`

Added:
- `market_data/market_sessions.py`
- `market_data/quote_batch.py`
- `migrations/20261212_add_market_data_refresh_state.sql`
- `tests/test_market_sessions.py`
- `tests/test_quote_batch.py`
- `tests/test_quote_refresh_route.py`

### Test and validation results

- Market-session tests: 10 passed.
- Full Python unittest suite: **217 tests passed**.
- Python compilation: passed.
- `git diff --check`: passed.
- The route test uses a mocked open market session so it remains
  deterministic on weekends and outside exchange hours.
- Tests cover quote result classification, batch filtering, market
  closures, cooldown, advisory locking and route responses.

### Deployment and Git status

This is a local working-tree checkpoint.

- Flask has not been restarted for this increment.
- No deployment is claimed.
- No commit or push is recorded.
- The dashboard's visibility-aware browser polling is still separate
  frontend work.
- The protected `reset_portfolio_data.sh` remains outside the scope of
  this change and must not be inspected, modified, staged, committed,
  executed or deleted.


### Final review verification — 21 December 2026

- Full Python unittest suite before final hardening: 219 tests passed.
- Database preflight confirmed `portfolio_api` can access the existing
  `market_data_refresh_state` table with the required SELECT, INSERT and
  UPDATE privileges.
- Additional batch validation covers numeric-string security IDs and
  malformed active-association counts.
- No migration execution, service restart, commit or push was performed.

- Final full Python unittest suite: **221 tests passed**.

## 22 December 2026 — Current valuation provider eligibility and Yahoo intraday quotes

### Phase A — Current valuation provider eligibility

- Updated `current_valuation.py` so current valuation can use Yahoo Finance
  quotes for `STOCK` and `ETF` instruments.
- NSE quotes remain eligible only for securities listed on the NSE.
- Quote currency must match the security currency, and future-dated quotes
  are excluded.
- The latest eligible quote is selected. Existing historical price and
  mutual-fund NAV fallback behaviour remains in place.
- Added regression coverage in `tests/test_current_valuation.py`.

### Phase B — Yahoo Finance intraday quotes

- Added `LIVE_QUOTE_INTERVAL = "1m"` in
  `market_data/providers/yfinance_provider.py`.
- `get_latest_quote()` now requests the current day's one-minute bars
  (`period="1d"`, `interval="1m"`) and uses the latest available bar.
- `get_history()` continues to request daily data (`interval="1d"`).
  The historical-price workflow remains independent of dashboard refreshes.
- Intraday timestamps are normalized to UTC. Naive timestamps are
  interpreted using the exchange timezone.
- The returned live quote includes OHLC values from the latest intraday bar.
- Added tests for the daily interval, latest intraday bar selection,
  timezone-aware and naive timestamps, and invalid closing prices.

### Validation and deployment

- Full Python unittest suite: **225 tests passed**.
- `git diff --check` completed successfully.
- Provider smoke tests for AAPL and MSFT returned valid one-minute quote
  data, including OHLC values and UTC timestamps.
- Yahoo Finance emitted a Pandas deprecation warning from its own utility
  code during the smoke test; the provider calls succeeded.
- The Phase A and Phase B changes were deployed following an approved
  service restart. `GET /api/dashboard/current` returned a valid response
  with status `COMPLETE`.
- NSE live quotes updated successfully. Mutual funds continued to use
  daily price history rather than the live-quote workflow.
- A batch refresh outside US market hours successfully refreshed six NSE
  securities. US securities were skipped because the US market was closed;
  mutual funds were skipped because live refresh supports only stocks and
  ETFs. No batch failures or no-data results were reported.

### Remaining verification

- Verify that Yahoo Finance one-minute quotes are persisted and reflected
  by the dashboard for US securities during the next US market session,
  with the dashboard open.
- The provider smoke test confirms intraday data retrieval, but does not
  by itself confirm the complete US batch-refresh persistence path.
- No commit or push has been performed at this checkpoint.
\n

## 22–23 December 2026 — Live XIRR, daily metrics and dashboard performance

### Live performance implementation

Added and integrated:

- `live_performance.py` — current portfolio, account and security XIRR.
- `live_daily_metrics.py` — current daily performance calculations.
- `migrations/20261222_add_live_xirr_solver.sql` — reusable PostgreSQL
  XIRR solver.
- Updated `current_valuation.py` and `static/js/dashboard.js` to expose
  and display the live performance fields.

The live calculation uses historical cash-flow generators with current
terminal valuations. It avoids counting the old terminal valuation and
the current terminal valuation together.

Daily changes compare current values with the previous market-date
values and account for applicable external flows. Account daily changes
were reconciled to the portfolio daily change during verification.

### Validation and Git checkpoint

- Full Python unittest suite: **232 tests passed**.
- Python imports and Node JavaScript syntax checks passed.
- `GET /api/dashboard/current` returned HTTP 200 and `COMPLETE`.
- Dashboard XIRR and daily-change fields were visually verified.
- Commit `982608b` (`Add live XIRR and daily performance metrics`)
  was pushed to `origin/main`.

### Initial dashboard load and refresh timing

The frontend now leaves the historical dashboard undisturbed initially
and schedules the live refresh workflow after 8 seconds. The refresh
interval is 65 seconds. Refresh timers pause while the browser tab is
hidden and resume after a short delay when it becomes visible.

The quote endpoint's 429 response represents its server-side cooldown;
202 represents an already-running batch. These are distinct from
provider failures.

The timing changes are currently local working-tree changes and have
not been committed or pushed at this checkpoint.

### Historical dashboard query profiling

The historical `GET /api/dashboard` endpoint measured approximately
2.74 seconds in the development environment.

The account-summary and classification-summary query plans measured
approximately 948 ms and 827 ms. Their plans show historical XIRR and
cash-flow processing as significant contributors. The investigation
also found that the historical XIRR functions regenerate cash flows
during Newton iterations.

The migration `20261222_optimize_historical_xirr.sql` changes
the account and classification wrappers to generate cash-flow arrays
once and use the shared solver. Exact-result comparisons against the
existing functions matched for the tested account and classification
cases. The migration was subsequently applied to the development database.
PostgreSQL inspection confirmed that both wrapper functions use the
shared solver. The exact-result comparisons remain valid. Five post-migration
GET /api/dashboard requests returned HTTP 200 and averaged 1.413 seconds,
compared with the earlier observed baseline of approximately 2.74 seconds
(an observed improvement of approximately 48.4%). This is not a controlled
benchmark.

### Working-tree state at documentation update

The live XIRR/daily metrics implementation is committed at `982608b`.
The dashboard timing changes and historical-XIRR optimization
migration remain local and uncommitted. Temporary query-profiling
instrumentation has been removed from `app.py`.

The protected `reset_portfolio_data.sh` is outside the scope of this
work and must not be inspected, modified, staged, committed, executed
or deleted.

## 23 December 2026 — Cached quote overlay on initial dashboard load

### Implementation

- Updated `static/js/dashboard.js` so the dashboard renders historical
  data first, then immediately requests `GET /api/dashboard/current`.
- The current endpoint reads the latest persisted quote data; this initial
  request does not trigger a provider refresh.
- The returned current valuation is applied to the dashboard, including
  portfolio metrics and individual holdings.
- If the current-valuation request fails, the successfully rendered
  historical dashboard remains available.
- The existing delayed provider refresh remains in place: 8 seconds after
  initial loading completes, followed by the 65-second refresh cycle.
- Existing visibility-aware pause/resume behaviour is retained.

### Verification

- Full Python unittest suite: **232 tests passed**.
- `node --check static/js/dashboard.js`: passed.
- `git diff --check`: passed.
- Browser hard-refresh validation confirmed that persisted current values
  appear without waiting for the next provider refresh.
- No API or database changes were required.
- No Flask restart was required for this static JavaScript change.

### Git status

The dashboard change and this documentation update are local working-tree
changes. They have not been committed or pushed at this checkpoint.


## 28 December 2026 — Linked security demerger implementation

### Backend and database

- Added `demerger_api.py` and registered the demerger API blueprint.
- Added grouped transaction-event retrieval:
  `GET /api/manage/security-transaction-events`.
- Added atomic create, update and delete endpoints for
  `/api/manage/security-demerger-actions`.
- Added `security_demerger_actions` and the
  `security_transactions.demerger_action_id` relationship.
- Added DEMERGER_OUT and DEMERGER_IN transaction types and updated
  holding calculations and security-level XIRR flow construction.
- Generic transaction update/delete rejects linked demerger legs so that
  the action API controls both legs together.
- Added optional `resulting_quantity_override NUMERIC(20,6)`. A blank
  value preserves ratio-derived quantity; a supplied value records the
  actual credited quantity and cannot exceed the ratio-derived entitlement.

### Frontend

- Added Demerger to the existing Security Transactions workflow.
- Added parent/resulting security selectors, announced share ratio,
  official cost allocation and optional actual resulting quantity.
- Transaction history displays one grouped demerger event.
- Editing restores the stored override; cancel/reset clears it.
- The optional quantity field is enabled for Demerger transactions.
- Existing HUL/KWIL event editing was checked with the override blank.

### Accounting decisions

- Official cost-allocation percentages are used; the application does not
  estimate or infer them.
- Parent quantity remains unchanged; allocated cost basis is transferred
  to the resulting security.
- Security XIRR receives equal-and-opposite generated flows for the
  parent and resulting securities.
- These synthetic flows are excluded from account, classification and
  total-portfolio XIRR.
- The official entitlement ratio remains distinct from actual credited
  quantity so fractional entitlements can be excluded without falsifying
  the announced ratio.

### Production corporate actions

HUL to KWIL:
- Ledger/allotment date 12 December 2025; effective date 1 December 2025;
  record date 5 December 2025.
- Official ratio 1:1; allocation 1.91%; 20 KWIL shares.
- Transferred cost basis INR 909.06.

ITC to ITC Hotels:
- Ledger/record date 6 January 2025; effective date 1 January 2025.
- Official ratio 10:1; allocation 13.51%; actual credited quantity
  override 12 shares.
- The 0.5 fractional entitlement was excluded; no cash-in-lieu amount
  was recorded.
- Transferred cost basis INR 4,053.29.

Both actions and their linked legs were inspected in production.
The ITC/ITC Hotels current holdings were verified at 162/12 shares with
cost bases INR 38,743.85 and INR 4,053.29 respectively.

### Validation and deployment

- Focused and full Python unittest suite: **255 tests passed**.
- `python -m py_compile` passed for the changed Python modules and tests.
- `node --check static/js/transactions.js` passed.
- `git diff --check` passed.
- The production quantity-override migration completed and its column and
  CHECK constraint were verified.
- `portfolio_flask.service` restarted successfully.
- The grouped transaction-events API returned HTTP 200.
- Security XIRR showed two generated demerger flows; account and total
  portfolio XIRR cash-flow checks showed zero demerger-referenced rows.

The feature and documentation changes are being prepared for local
review and commit. No GitHub push is included in this checkpoint.


## 29 December 2026 — ESOP grant support

### Requirement and accounting decision

Added support for recording employee stock-option plan shares as a
zero-cost quantity addition. The selected implementation uses the
`ESOP_GRANT` security transaction type rather than creating a separate
ESOP subsystem.

- Positive grant quantity is required.
- Price and settlement amount are NULL.
- Corporate-action ratio fields and demerger link are NULL.
- Quantity held increases; cost basis is unchanged.
- No account or portfolio cash flow is generated.
- The grant is editable and deletable through the existing transaction
  history workflow.

### XIRR and valuation boundary

Granted shares remain part of account, classification and total-portfolio
market valuations. Individual security XIRR is excluded for the entire
account-security when an ESOP grant exists on or before the valuation date.
This avoids presenting a purchase-based security return for a position
that includes zero-cost granted shares. Aggregate account and portfolio
XIRR continue to use their normal cash-flow generators and terminal
valuations.

### Production implementation

- Added migration `20261229_add_esop_grant_support.sql`.
- Updated transaction constraints, holding/cost-basis calculations and
  security-level XIRR flow functions.
- Added the ESOP option and conditional form behaviour to the existing
  Security Transactions UI.
- Added ESOP support to transaction-event handling.

The production migration completed successfully. The production schema
was inspected after application, and the Flask service was restarted.

### KPIT production verification

Recorded five KPIT Technologies (`KPITTECH`) shares in Zerodha with
grant date 1 January 2020. The stored row has NULL price and settlement
amount. Holding verification returned quantity 5, cost basis 0 and
average cost 0.

As of 28 December 2026, the KPIT price was INR 539.90 and the grant
shares contributed INR 2,699.50 to market value. The Zerodha account
terminal valuation was INR 2,978,364.39 and the total-portfolio terminal
valuation was approximately INR 5,993,764.71. Individual KPIT security
XIRR transaction and valuation flow checks returned zero rows.

### Validation

- Full Python unittest suite: **255 tests passed**.
- Python compilation passed.
- `node --check static/js/transactions.js` passed.
- `git diff --check` passed.
- Production Flask service restarted successfully.
- Browser hard-refresh validation confirmed the quantity field and
  successful grant entry.
- Production schema reference refreshed after the migration.

The application, migration, schema reference and documentation changes
are to be reviewed together before staging, committing and pushing.

## 29 December 2026 — Prepared security return summary optimization

### Investigation and proposed change

The security dashboard query plan showed two independent branches
evaluating `get_security_valuation_as_of_date()` for the same
account-security rows. The existing `security_return_summary` depended
on `security_summary`, which caused its return branch to repeat the
valuation work.

Prepared `migrations/20261229_optimize_security_return_summary.sql`.
The proposed view obtains portfolio account-security identities directly
and uses a materialized `DISTINCT ON` latest-holdings CTE over
`account_security_transaction_calculations`. It retains the nonzero
holding filter and leaves the security XIRR cash-flow function and solver
unchanged.

### Read-only validation

- Current and candidate return-summary views: 88 rows each; zero
  differences in either direction using `EXCEPT ALL`.
- Current security dashboard query: 5,210.116 ms.
- Batched candidate dashboard query: 3,586.987 ms (approximately
  31.2% faster in the observed run).
- Shared buffer hits: 120,032 current versus 85,952 candidate.

The plan and parity checks are read-only. The migration is prepared but
has **not** been applied. No service restart, test-suite run against a
changed database, commit or push is recorded for this optimization.

## 29 December 2026 — Applied security return optimization and API benchmark

Applied `migrations/20261229_optimize_security_return_summary.sql` to
`portfolio_db`. PostgreSQL completed `BEGIN`, `CREATE VIEW` and `COMMIT`.

Post-application verification:
- The view exposes the original seven columns with unchanged data types.
- `security_return_summary` returns 88 rows.
- The deployed definition contains materialized `portfolio_securities`
  and `latest_holdings` CTEs.
- The existing security XIRR cash-flow function and solver are unchanged.

Performance:
- Security dashboard SQL: 5,210.116 ms before versus 3,600.051 ms after
  (approximately 30.9% faster in the observed runs).
- Shared buffer hits: 120,032 before versus 85,954 after.
- `/api/dashboard`: five-run average 16.836 s, compared with the previous
  18.35 s benchmark. All requests returned HTTP 200 and 47,337 bytes.
- `/api/dashboard/current`: five-run average 6.761 s, compared with the
  previous 6.70 s benchmark. All requests returned HTTP 200 and 69,018 bytes.

The API timings are observed averages from five sequential requests.
No Flask restart, commit or push was performed for this validation.

Next investigation: classification summary valuation and XIRR branches.
The previous combined classification query plan measured approximately
4.98 seconds. Inspect the current view and function definitions and
obtain a fresh `EXPLAIN (ANALYZE, BUFFERS)` before proposing changes.


## 2026-12-29 — Classification summary V2 and API benchmark

### Database validation
- Applied `20261229_optimize_classification_summaries_v2.sql` after correcting the currency output type to `bpchar`.
- Verified the deployed view schemas.
- Ran read-only parity validation: `classification_summary` returned 5 live and 5 candidate rows with 0 differences; `classification_return_summary` returned 5 live and 5 candidate rows with 0 differences.
- Confirmed the dependent `portfolio_reporting_reconciliation` view returned one row.
- Existing reconciliation baseline remained unchanged:
  - Valuation date: 2026-12-28.
  - Portfolio value: 5,993,764.7099986059628688.
  - Portfolio XIRR: 21.149580827068176%.
  - Account total: 5,993,764.7100.
  - Holding securities value: 4,331,808.1020.
  - Classification securities value: 4,550,058.6847.
  - Existing account/portfolio, holdings/portfolio and classifications/portfolio comparisons remain false, as before this optimization.

### Database query benchmark
- Classification dashboard query: 2,119.821 ms after V2, compared with 5,023.666 ms before V2.
- Shared buffer hits decreased from 32,373 to 25,329.
- Query execution time improved by approximately 57.8%.

### API benchmark
Five sequential requests per endpoint, all HTTP 200:

| Endpoint | Average | Median | Min | Max | Response bytes |
|---|---:|---:|---:|---:|---:|
| `/api/dashboard` | 13.856 s | 13.861 s | 13.810 s | 13.910 s | 47,337 |
| `/api/dashboard/current` | 6.794 s | 6.797 s | 6.749 s | 6.834 s | 69,018 |

Compared with the previous recorded averages:
- `/api/dashboard`: 16.836 s to 13.856 s, approximately 17.7% faster.
- `/api/dashboard/current`: 6.761 s to 6.794 s, approximately 0.5% slower; effectively unchanged.

Response sizes were unchanged. No Flask restart, Git staging, commit or push was performed as part of this benchmark and documentation update.

### Follow-up investigation
The V3 latest-price optimization has been applied and validated. The full classification summary query improved by approximately 44.2%, and the external sort/temp disk spill was eliminated. The next investigation is converted-position processing and currency conversion. Keep this separate from classification XIRR transaction-flow logic and require exact parity before any further database change.

## 2026-12-29 — Classification summary V3–V5 optimization completion

### V3: indexed latest-price lookup

- Replaced the `DISTINCT ON` latest-price history scan in `classification_summary` with LATERAL backward index lookups.
- Used `uq_security_prices_date` for 88 classified securities.
- Deployed execution improved from 470.196 ms to 262.360 ms.
- Shared buffer hits decreased from 6,342 to 5,019.
- Temporary reads/writes decreased from 790/793 to zero.
- Five-row candidate parity passed with zero differences.

### V4: valuation FX reuse

- Followed up on the converted-position and currency-conversion investigation identified after V3.
- This completed the valuation FX-reuse portion of that investigation.
- Investigated repeated valuation currency conversion.
- The price history contained 188,978 rows but only two distinct currencies.
- Added materialized distinct-currency and FX-rate CTEs to `classification_summary`.
- Preserved missing-rate fallback and NULL behaviour.
- Candidate parity against V3 returned five rows and zero differences.
- Isolated deployed view execution measured 80.558 ms, compared with 262.360 ms after V3.
- Confirmed the LATERAL lookup and valuation FX reuse markers after deployment.

### V5: historical transaction FX reuse

- Investigated repeated historical FX conversion in `classification_return_summary`.
- The transaction set contained 1,167 rows and 527 distinct currency/date pairs.
- Added a materialized distinct transaction FX lookup pipeline, retaining historical transaction dates.
- Combined this with LATERAL latest-price lookup and valuation FX reuse.
- Candidate parity returned five rows and zero differences.
- All five XIRR values matched the deployed view exactly.
- Applied V5 and verified the four-column output schema, five result rows, all optimization markers and the dependent reconciliation view.

### Deployed V5 query plan

| Metric | Before V5 | After V5 |
|---|---:|---:|
| Execution time | 1,675.039 ms | 444.116 ms |
| Shared buffer hits | 18,992 | 5,714 |
| Temporary blocks read | 790 | 0 |
| Temporary blocks written | 793 | 0 |

The deployed execution was approximately 73.5% faster. The pre-deployment candidate measured 438.773 ms.

Plan observations:
- Latest prices: 88 backward index scans through `uq_security_prices_date`.
- Valuation FX: two distinct price currency lookups.
- Historical transaction FX: 527 distinct currency/date lookups.
- Historical FX lookup CTE execution was approximately 208 ms.
- Reporting-date CTE execution was approximately 50.9 ms.
- No temporary disk I/O remained.

### API benchmark after V5

Five sequential requests per endpoint:

| Endpoint | Average | Median | Response bytes | Status |
|---|---:|---:|---:|---|
| `/api/dashboard` | 12.283 s | 12.291 s | 47,337 | All HTTP 200 |
| `/api/dashboard/current` | 6.784 s | 6.772 s | 69,018 | All HTTP 200 |

Compared with the preceding benchmark:
- `/api/dashboard`: 13.690 s to 12.283 s, approximately 10.3% faster.
- `/api/dashboard/current`: 6.744 s to 6.784 s, approximately 0.6% slower; effectively unchanged.

The response sizes remained unchanged. The API results indicate that the classification XIRR optimization benefits the full dashboard endpoint, while the current endpoint remains dominated by other work.

### Next investigation

Profile `/api/dashboard/current` independently. Identify its SQL calls and measure individual query execution times before proposing another optimization. Avoid further classification changes unless new measurements identify a remaining classification bottleneck.

No transaction or financial data was modified. No Flask restart, Git staging, commit or push was performed.

## 29 December 2026 — Batched live security XIRR integration

### Database implementation
- Applied `migrations/20261229_optimize_live_xirr_valuation.sql`.
- Optimized portfolio valuation using set-based latest-holdings selection.
- Added `get_all_security_xirr_cash_flows_as_of_date(date)` to fetch
  historical security XIRR flows in one database call.
- Retained the original single-security function for compatibility.
- Exact parity checks across 16 valuation dates returned zero differences.
- Batched cash-flow function returned 1,258 rows across 87 eligible
  securities.
- No transaction or financial data was modified.

### Python implementation
- Updated `live_performance.py` to fetch security cash flows once per
  live XIRR calculation rather than once per security.
- Grouped batch results by `account_security_id`.
- Kept current terminal values sourced from live valuation data.
- Kept account XIRR, portfolio XIRR and the existing XIRR solver unchanged.
- Updated `tests/test_live_performance.py` to assert the single batch call.
- Full test suite: 255 tests passed.
- `git diff --check` passed.

### API benchmark

Five sequential measured requests after a warm-up; all returned HTTP 200
and 69,018 response bytes.

| Run | `/api/dashboard/current` |
|---|---:|
| 1 | 2.570 s |
| 2 | 2.876 s |
| 3 | 2.734 s |
| 4 | 2.769 s |
| 5 | 2.684 s |
| Average | 2.727 s |

The previous five-request average after V5 was 6.784 seconds.
The new average is approximately 59.8% faster, saving approximately
4.06 seconds per request.

The Flask service was restarted and verified active. The endpoint returned
HTTP 200 on the health check and all five benchmark requests.
No runtime errors appeared in the inspected service logs.

The `/api/dashboard` endpoint was not rebenchmarked during this step.
Its latest recorded five-request average remains 12.283 seconds.

### Next phase

Database optimization is paused. The next phase will focus on application
and API code optimization, using fresh profiling measurements to identify
Python-side orchestration, serialization and endpoint execution costs.
Avoid speculative database changes. Preserve financial-output parity and
the existing regression suite.

No Git commit or push has been performed as part of this work.

## 29 December 2026 — Batched security return summary migration

### Investigation

After the live security XIRR batching work, the dashboard profiler
identified `security_summary` joined with `security_return_summary` as
a significant remaining database cost.

The previous `security_return_summary` implementation called
`get_security_xirr_cash_flows_as_of_date()` separately for each
account-security. The existing batch function already provided the
same cash-flow rows across eligible securities in one call.

### Candidate preparation and validation

Prepared `migrations/20261229_batch_security_return_summary.sql`.

The first candidate used an ordinary `batch_xirr` CTE. PostgreSQL
inlined it, causing the batch aggregation to execute repeatedly.
That candidate was rejected.

The revised candidate declares `batch_xirr AS MATERIALIZED`, ensuring
that the batch cash-flow aggregation is performed once and then joined
to the eligible account-securities.

Rollback-only validation:

- Baseline view rows: 88.
- Candidate view rows: 88.
- Full seven-column comparison: zero differing rows.
- Candidate query plan execution: 1,925.970 ms.
- The validation transaction was rolled back; no changes persisted
  during candidate testing.

### Applied migration

The user approved applying
`20261229_batch_security_return_summary.sql`.
The migration completed successfully with `CREATE VIEW` and `COMMIT`.

Post-application verification:

- `security_return_summary` returned 88 rows.
- 87 rows had non-NULL XIRR values; one remained NULL.
- The view definition uses `get_all_security_xirr_cash_flows_as_of_date`.
- The batch aggregation is materialized.
- The original seven-column view interface is retained.

### API benchmark

Five measured requests per endpoint after warm-up:

| Endpoint | Previous average | New average | Response bytes |
|---|---:|---:|---:|
| `/api/dashboard` | 7.903 s | 6.235 s | 47,337 |
| `/api/dashboard/current` | 2.770 s | 2.819 s | 69,018 |

All requests returned HTTP 200. The full dashboard improved by
approximately 21.1% compared with the preceding benchmark.
The current endpoint remained effectively unchanged.

### Updated dashboard profiler

The subsequent profiler measured:

- Total endpoint time: 6.297 s.
- Total database fetch time: 6.256 s.
- Time outside measured fetches: 0.040 s.
- Total fetch calls: 27.

Largest fetches:

| Query | Time |
|---|---:|
| Account summary and account XIRR | 2.226 s |
| Security summary and security XIRR | 1.945 s |
| Classification summary | 0.550 s |
| Portfolio summary and portfolio XIRR | 0.539 s |

The account summary query is now the next investigation target.
Collect its execution plan and inspect the valuation and account XIRR
branches before proposing another database change.

No transaction or financial data was modified. No Flask restart,
Git staging, commit or push was performed as part of this migration.

## 29 December 2026 — Flask account dashboard query optimization

### Investigation and implementation

The account query profiler measured approximately 2.226 seconds.
The original join to `account_return_summary` caused PostgreSQL to
inline the view and repeatedly evaluate its date and cash-flow branches.

Updated only the account query in `app.py` to use an explicitly
MATERIALIZED `account_returns` CTE. No database objects or financial
data were changed.

### Validation

- Original query plan: 2,225.206 ms; 70,918 shared buffer hits.
- Candidate query plan: 441.624 ms; 9,038 shared buffer hits.
- Query-plan improvement: approximately 80.2%.
- Baseline and candidate: 5 rows each; zero differences using
  bidirectional EXCEPT ALL.
- Full unittest suite: 255 passed in 0.524 seconds.

### Deployment and API benchmark

After approval, restarted `portfolio_flask.service` successfully.
Gunicorn started with two workers.

Five sequential localhost requests per endpoint:

| Endpoint | Previous average | New average | New median | Bytes |
|---|---:|---:|---:|---:|
| `/api/dashboard` | 6.235 s | 4.491 s | 4.480 s | 47,337 |
| `/api/dashboard/current` | 2.819 s | 2.711 s | 2.747 s | 69,018 |

All requests returned HTTP 200. Response sizes were unchanged.
The API averages improved approximately 28.0% and 3.8%.

The SQL-plan and API improvements are separate measurements.
These were sequential localhost requests, not a load test.

### Next step

Run a fresh profiler against the updated `/api/dashboard` endpoint
before selecting the next optimization candidate.

## 29 December 2026 — Security summary valuation optimization

### Investigation and implementation

The dashboard security query was identified as a major remaining
database cost. A set-based replacement was prepared in
`migrations/20261229_optimize_security_summary.sql`.

The candidate reuses the recursive holdings calculation, selects
the latest holding per account-security, and performs indexed
backward price lookups. Existing batch security XIRR logic is
unchanged.

An initial CREATE OR REPLACE VIEW attempt exposed a column-type
difference for `security_name`. The migration was corrected with
an explicit unbounded character varying cast.

### Correctness validation

The candidate was tested inside a transaction and rolled back.

- Dashboard baseline and candidate: 88 rows each.
- Full dashboard parity, including XIRR: zero mismatches.
- Reconciliation view: exact match.
- All 14 security_summary columns retain their original contract.

### Performance validation

Full dashboard security query:

| Metric | Original | Candidate |
|---|---:|---:|
| Execution time | 1,934.631 ms | 571.378 ms |
| Shared buffer hits | 39,704 | 6,212 |

Execution time improved approximately 70.5%.
Candidate planning time was 7.603 ms, with no temporary I/O.

### Deployment status

Migration subsequently applied and verified; see the deployment benchmark below.
No Flask restart or production data modification occurred.

### Deployment and final API benchmark — 29 December 2026

After explicit approval, applied
`20261229_optimize_security_summary.sql` to `portfolio_db`.

Post-deployment verification:
- 88 security_summary rows, all valued.
- All 14 original column names, order and types preserved.
- portfolio_reporting_reconciliation exactly matches its baseline.
- Flask service remained active; no restart required.

Five sequential localhost `/api/dashboard` requests:

| Metric | Result |
|---|---:|
| Average | 3.052 s |
| Median | 3.049 s |
| Minimum | 3.017 s |
| Maximum | 3.081 s |
| Response size | 47,337 bytes |
| HTTP success | 5/5 |

Average improved 32.1% against the previous 4.491 s benchmark.
The overall dashboard average improved approximately 61.4%
against the original 7.903 s baseline.

These are sequential localhost measurements, not a load test.

## 30 December 2026 — Asynchronous dashboard quote refresh

Replaced the synchronous dashboard quote-refresh HTTP operation with a
background worker.

Implementation:
- POST `/api/market-data/quotes/refresh` creates or reuses an active job
  and returns HTTP 202 with its job ID.
- GET `/api/market-data/quotes/refresh/<job_id>` exposes job status.
- `market_data/quote_refresh_worker.py` runs the quote batch in a
  separate process.
- `market_data/quote_refresh_state.py` stores job state using atomic
  JSON replacement and an inter-process file lock.
- State files and lock files use restrictive permissions.
- Stale active jobs are recovered, and updates from an older worker
  cannot overwrite a newer job.
- The worker retains the PostgreSQL advisory lock and existing
  post-completion cooldown behaviour.
- Dashboard JavaScript polls the job endpoint every 1.5 seconds, with
  a maximum wait of 15 minutes, and handles completed, failed,
  cooldown, already-running and missing-job states.

The quote batch continues to use the existing quote provider scope;
mutual-fund NAV history remains part of the historical market-data
refresh workflow.

## 30 December 2026 — MFapi transient-failure retries

Added bounded retries to the MFapi provider for both historical NAV
and latest NAV requests.

- Maximum three attempts.
- Retry delays of 1 second and 2 seconds.
- Retries network errors and HTTP 429, 500, 502, 503 and 504.
- Does not retry non-transient HTTP errors such as 404.
- Invalid JSON and unexpected response formats remain errors.
- Added provider tests for successful retries, exhausted retries,
  retryable HTTP errors and non-retryable HTTP errors.

No database schema or migration changes were required for these
application-level changes.

## 30 December 2026 — Batched NSE and Yahoo Finance dashboard quotes

### Objective

Reduce dashboard quote-refresh duration by avoiding repeated provider
initialization and per-security Yahoo Finance requests. Preserve the
existing quote eligibility rules, provider routing, timestamps,
persistence behaviour and single-security APIs.

### NSE provider optimization

- Added a shared, lazily opened NSE provider session for quote batches.
- The quote batch runner reuses that session across the NSE batch.
- Removed the additional explicit one-second delay between NSE requests.
  The NSE library's built-in request limiter remains responsible for
  pacing.
- Kept the normal single-security NSE quote path available.
- Kept SGB Series GB on NSE only, without Yahoo Finance fallback.

Standalone benchmark:
- 45 of 45 securities succeeded.
- Total duration: 14.99 seconds.
- One shared NSE client was used.

### Yahoo Finance provider optimization

Added a batch quote method that performs two Yahoo Finance downloads
for the complete ticker set:

- Intraday one-minute candles (`period="1d"`, `interval="1m"`) supply
  the latest available close and quote timestamp.
- Daily candles (`period="5d"`, `interval="1d"`) supply current-day
  open, high and low, plus the previous completed trading day's close.

The implementation checks that the daily candle corresponds to the
latest intraday trading date before using it as current-day OHLC.
Per-ticker extraction and validation are independent, so one ticker's
failure does not fail the whole batch.

The existing single-security Yahoo Finance method remains available.

### Service and runner integration

- Added a batch refresh path to the market-data service.
- INDmoney Yahoo Finance requests are collected into one batch.
- Zerodha continues to use NSE as its primary provider.
- Eligible Zerodha securities that fail on NSE are collected into the
  same Yahoo Finance batch as INDmoney securities.
- SGB Series GB is excluded from Yahoo fallback.
- Successful NSE quotes are saved independently.
- Yahoo results are saved independently per security.
- Existing market-session and security eligibility checks are retained.
- The runner uses the batch service path while retaining its legacy
  sequential compatibility fallback for older service/test doubles.
- Existing quote persistence is reused; no database schema changes
  or migrations were introduced.

### Benchmark results

Yahoo Finance sequential versus batch benchmark, using 20 INDmoney
tickers:

| Method | Duration | Successful |
|---|---:|---:|
| Sequential single-security requests | 6.60 s | 20/20 |
| Two batch downloads | 1.68 s | 20/20 |

The batch run was approximately 74.5% faster in this measurement.
Latest close values matched between the two methods, and timestamps
were equivalent in UTC.

Additional live validation:

| Validation | Result |
|---|---|
| NSE standalone batch | 45/45 successful, 14.99 s |
| Yahoo Finance batch | 43/43 successful, 7.56 s |
| Controlled Zerodha Yahoo fallback | 5/5 successful, 1.42 s |
| Live dashboard NSE quote refresh | 45/45 successful, 45 records written, 15.73 s |

The controlled fallback test simulated NSE failures for five eligible
Zerodha securities and verified Yahoo Finance fallback. The successful
quotes were persisted through the normal storage path.

These are benchmark and validation runs, not a concurrent load test.
Provider timings may vary.

### Tests and review

- Added tests for NSE shared-session behaviour and batch execution.
- Added Yahoo Finance batch parsing and validation tests.
- Added service tests for mixed NSE/Yahoo routing, SGB fallback
  exclusion and independent per-ticker failures.
- Added quote batch runner tests for batch dispatch and result handling.
- Full unittest suite: 286 tests passed in 7.488 seconds.
- `git diff --check` passed.

### Scope and follow-up

The daily historical-price refresh was deliberately left unchanged.
The optimization applies to the dashboard latest-quote refresh only.

No database schema changes or migrations were made. The changes have
not yet been committed or pushed.

## 31 December 2026 – 2 January 2027 — Responsive frontend and PWA

### Shared UI redesign

Introduced a responsive, mobile-first shared application layout.

- Refined the desktop header, branding and navigation presentation.
- Added inline SVG navigation icons for Dashboard, Management,
  Securities and Transactions.
- Added a compact mobile header with branding, theme control and
  portfolio status.
- Added fixed mobile bottom navigation with compact icons and labels.
- Added consistent light and dark theme styling.
- Added persistent theme preference using browser local storage.
- Uses the operating system colour preference when no saved preference
  exists.
- Added keyboard focus visibility, skip-to-content navigation and
  reduced-motion handling.
- Retained horizontal scrolling for wide tables on narrow screens.

The shared UI redesign was committed as:

`8a9e591 Redesign shared UI with responsive navigation and themes`

### Progressive Web App support

Added PWA support for compatible browsers, including Android Chrome.

- Added the web app manifest and 192px/512px application icons.
- Added service-worker registration and update handling.
- Added an offline navigation fallback page.
- Added a root-scoped `/service-worker.js` Flask route.
- Added cache versioning for static assets.
- Navigation requests use network-first handling with offline fallback.
- Static resources use network-first handling with cached fallback.
- API responses and application HTML pages are not generally cached.

The dashboard JavaScript also received an initialization guard to
prevent duplicate initialization of its initial dashboard requests.

The PWA changes and shared-header FX removal were committed as:

`895dc14 Add PWA support and remove FX from shared header`

### FX header indicator removal

The USD/INR indicator was removed from the shared header to reduce
header clutter, particularly on mobile screens.

The intraday FX backend, storage, refresh worker, current valuation
selection and `/api/fx/current` endpoint remain available. The
standalone `static/js/fx-header.js` file was retained for possible
future reuse.

### Subsequent visual refinements

After the initial UI commit, additional CSS refinements were made to:

- Improve desktop header spacing, typography and active navigation.
- Reduce mobile navigation icon and label sizing.
- Keep all four mobile navigation items visible.
- Compact the mobile header.
- Keep the theme switcher and status indicator aligned on the right.
- Maintain consistent brand-mark colour across both themes.

These refinements are part of the current local frontend work and
should be reviewed with the pending documentation changes before
the next commit.

Detailed frontend and PWA behaviour is documented in
`docs/FRONTEND_UI_AND_PWA.md`.
