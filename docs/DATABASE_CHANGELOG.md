# Portfolio Tracker — Database Change Register

## 1. Purpose and authority

This document records the database evolution of the Portfolio Tracker.

It is the primary change register for PostgreSQL work. It complements:

- `DATABASE_ARCHITECTURE.md` — conceptual architecture and object inventory.
- `DATABASE_SCHEMA_REFERENCE.sql` — schema-only snapshot of actual PostgreSQL
  definitions at a specific checkpoint.
- `DEVELOPMENT_LOG.md` — combined application and database development history.
- `VALUATION_DESIGN.md` — valuation rules and future SQL design.

Use these documents before requesting broad database inspections in a new
conversation. Do not assume a migration file was applied merely because it
exists in the repository.

## 2. Development database checkpoint

**Checkpoint date:** 8 December 2026
**Database:** `portfolio_db`
**Schema:** `public`
**Schema snapshot:** `DATABASE_SCHEMA_REFERENCE.sql`

The captured live inventory contains:

- 19 base tables
- 24 views
- 21 functions

The schema snapshot was generated using PostgreSQL `pg_dump --schema-only`,
with ownership and privileges excluded. It contains schema definitions,
not portfolio transaction or balance data.

The provider-provenance migration was applied successfully before the
snapshot was generated.

## 3. Migration status rules

Every SQL change must have a distinct lifecycle status:

| Status | Meaning |
|---|---|
| PROPOSED | Design discussed; no migration file or database change yet |
| CREATED | Migration file exists in the repository; not yet confirmed applied |
| APPLIED | Migration command completed successfully against the target database |
| VERIFIED | Resulting schema or behaviour was checked successfully |
| SUPERSEDED | A later migration replaced or changed the earlier implementation |
| ROLLBACK REQUIRED | A known problem requires a corrective or rollback action |

A migration file in Git is not proof that it was applied. A successful
`psql` command is not by itself proof that the resulting behaviour is
correct. Record both application and verification evidence.

## 4. Repository migration inventory

The following migration files were present in the repository at the
8 December 2026 checkpoint:

| Migration | Purpose indicated by migration name and project history |
|---|---|
| `20261027_handle_undefined_total_portfolio_xirr.sql` | Handle undefined total portfolio XIRR cases |
| `20261125_create_fx_rates.sql` | Create FX rate storage |
| `20261201_add_wallet_currency.sql` | Add wallet currency support |
| `20261204_add_fx_conversion_function.sql` | Add date-aware FX conversion logic |
| `20261205_add_wallet_cash_history.sql` | Add dated wallet cash history |
| `20261205_fix_currency_aware_valuations.sql` | Correct currency-aware valuation behaviour |
| `20261205_fix_currency_aware_xirr.sql` | Correct currency-aware XIRR behaviour |
| `20261205_fix_xirr_cash_flow_validation.sql` | Improve XIRR cash-flow validation |
| `20261205_use_wallet_cash_history_in_valuations.sql` | Use wallet history in historical valuation |
| `20261206_add_account_funding_model.sql` | Add account funding-model support |
| `20261206_add_bank_balance_history.sql` | Add bank snapshot history and helper function |
| `20261206_add_direct_bank_xirr_flows.sql` | Include direct-bank-funded broker BUY/SELL flows in XIRR |
| `20261206_set_broker_funding_models.sql` | Configure broker funding models |
| `20261206_use_bank_balance_history_in_valuations.sql` | Integrate bank history into historical valuation |
| `20261206_use_wallet_history_in_valuations.sql` | Integrate wallet history into historical valuation |
| `20261208_add_security_quote_provider.sql` | Add quote-provider provenance to latest quote cache |

The list is a repository inventory. For migrations before 8 December,
the current schema and prior development records show the resulting
features, but this checkpoint did not independently reconstruct the
application timestamp of every individual migration.

### 4.1 Explicitly verified migration

| Migration | Status | Evidence |
|---|---|---|
| `20261208_add_security_quote_provider.sql` | VERIFIED | Applied using `sudo -u postgres psql`; column and constraint queried successfully; live quote refresh persisted provider |

The provider migration:

- Adds nullable `security_quotes.provider TEXT`.
- Allows `NSE`, `Yahoo Finance`, `MFapi`, or `NULL`.
- Leaves legacy rows as `NULL` rather than guessing their provenance.
- Does not change historical daily prices or historical valuation functions.

## 5. Applied SQL change details

### 5.1 Wallet history

The wallet model includes:

- `account_wallet_cash` as the latest manually maintained wallet balance.
- `account_wallet_cash_history` as dated observations.
- Same-day history upsert behaviour from the wallet save route.
- `get_account_wallet_cash_as_of_date(account_id, valuation_date)` for
  historical selection.

Historical valuation functions were updated to use wallet history, with
ledger fallback behaviour as recorded in the migration and architecture
documentation.

### 5.2 Bank balance history

`account_bank_balance_history` stores dated bank snapshots.

The bank helper is:

`get_account_bank_balance_as_of_date(p_account_id bigint, p_valuation_date date)`

The bank snapshot model supports:

- A single `balance` for a standard bank account such as Kotak.
- Separate `global_market_balance` and `indian_market_balance` for SBI.
- SBI's total is derived from both allocation values; a missing allocation
  must not silently be interpreted as zero.

The historical valuation functions use the bank helper through the
corresponding migration.

### 5.3 Account funding model and XIRR

Funding models distinguish:

- `WALLET` — Zerodha and INDmoney.
- `DIRECT_BANK` — Paytm Money.
- `BALANCE_ONLY` — NPS and EPS.

Direct-bank-funded broker security BUY/SELL settlement flows are included
in account and total portfolio XIRR treatment. Preserve these semantics
when changing transaction or cash-flow SQL.

### 5.4 FX and currency-aware valuation

`fx_rates` stores dated currency-pair observations.

The database includes:

- `get_fx_rate_as_of_date(...)`
- `convert_currency_amount_as_of_date(...)`

Same-currency conversion is 1. Missing FX must remain visible as missing;
it must not be replaced with a fabricated rate or zero.

### 5.5 Latest quote provider provenance — 8 December 2026

Migration: `20261208_add_security_quote_provider.sql`

The storage method now accepts:

`save_quote(security_id, quote, provider)`

The actual provider selected by the market-data service is passed to storage.
Supported provider strings are validated before executing SQL.

The upsert stores provider on insert and updates provider only when the
incoming `quote_time` is strictly newer than the stored timestamp.

The live development verification used Reliance Industries, security ID 2:

- HTTP route: `POST /api/market-data/securities/2/quote`
- Response: `status=success`
- Provider returned by service: `NSE`
- Records written: 1
- Stored provider: `NSE`
- Stored currency: INR
- Stored market timestamp: `2026-12-08 10:30:00+00`
- Database update timestamp: `2026-12-08 12:54:14.635279+00`

The quote was persisted successfully after restarting the development
Flask service.

## 6. Planned database work — not implemented

### 6.1 Separate current valuation path

Proposed initial API:

`GET /api/dashboard/current`

The current valuation path should be separate from existing historical
as-of-date functions. Do not change historical functions as a shortcut.

The planned SQL work includes:

- Current holdings from the latest calculated transaction sequence per
  account-security association.
- Latest valid security price selection.
- Provider-aware interpretation of `security_quotes`.
- Daily close versus quote session-time comparison.
- Mutual-fund latest published NAV selection.
- Three-calendar-day freshness threshold for automated security prices.
- Three-calendar-day freshness threshold for automated FX.
- Manual wallet, bank and retirement snapshots selected as latest valid
  observations without an age-based stale status.
- Missing price or FX surfaced as missing, not zero.
- Overall `COMPLETE` or `INCOMPLETE` valuation status.
- INR consolidated values and explicit native-currency values.

No current valuation SQL, view, function, endpoint or migration has been
implemented at this checkpoint.

### 6.2 Future live market-data refresh

The future live refresh architecture is separate from current valuation
SQL. The intended design is a shared backend quote worker, browser updates
while the dashboard is active, and no provider calls from the browser.

No 60-second worker, viewer lease, SSE endpoint or live-refresh migration
has been implemented at this checkpoint.

## 7. Database change procedure

Before proposing a database change:

1. Read this document and `DATABASE_ARCHITECTURE.md`.
2. Review `DATABASE_SCHEMA_REFERENCE.sql` for the current documented
   definitions.
3. Review relevant migration files and application SQL.
4. Determine whether the live database may have changed since the snapshot.
5. Inspect only the specific live objects whose current state is necessary.
6. Record the proposed change before implementation if it affects schema,
   valuation semantics or data integrity.

For every database change:

1. Explain the purpose and affected objects.
2. Create a dated migration file.
3. Make the migration safe to apply and fail clearly on errors.
4. Review the migration before execution.
5. Obtain the user's approval to apply it.
6. Apply it to the intended database.
7. Verify the actual resulting schema.
8. Run relevant application tests.
9. Test runtime behaviour where appropriate.
10. Update this changelog, the architecture document and development log.
11. Regenerate the schema reference after meaningful schema changes and
    review its diff.

Never treat a planned migration as applied. Never execute the schema
reference dump as if it were an incremental migration.

## 8. Inspection policy for future conversations

The documented schema snapshot and change register are the starting point
for future work. A new conversation should not repeat a broad schema
inventory by default.

A targeted live inspection is still required when:

- The live schema may have changed after the documented snapshot.
- The relevant object is absent from the snapshot.
- A migration's application status is unknown and matters to the task.
- A database error suggests drift or a mismatch.
- A feature depends on live data values or distribution not documented here.
- A migration or manual database operation occurred outside the recorded
  workflow.

When inspection is needed, inspect only the relevant tables, functions,
views, constraints or sample rows. Save new findings here.

## 9. Current outstanding database work

- Implement the separate current valuation SQL path after completing the
  remaining Phase 2 design verification.
- Decide and document quote-versus-daily-close selection using provider
  provenance and exchange-local session interpretation.
- Preserve the existing historical valuation and XIRR functions.
- Add any new SQL migration and verification record before considering
  current valuation implementation complete.

## 10. 22 December 2026 — Live XIRR and daily performance

### Applied and verified migration

| Migration | Status | Purpose |
|---|---|---|
| `20261222_add_live_xirr_solver.sql` | APPLIED / VERIFIED | Adds reusable `public.calculate_xirr_from_cash_flows(date[], numeric[])` |

The shared solver was applied to the development database. Its
registration was checked and a smoke test using cash flows of -100 and
+110 one year apart returned 0.10.

The solver supports the live XIRR calculations without changing the
existing historical XIRR functions in this migration.

### Historical XIRR optimization — applied and verified

| Migration | Status | Purpose |
|---|---|---|
| `20261222_optimize_historical_xirr.sql` | APPLIED / VERIFIED | Reuses the shared solver for account and classification historical XIRR |

The migration replaces the repeated Newton-loop implementations
in `get_account_xirr_as_of_date` and
`get_classification_xirr_as_of_date` with wrappers that generate the
cash-flow arrays once and call `calculate_xirr_from_cash_flows`.

Before application, retain the original historical semantics:
the base date is the earliest non-NULL entry date, even if that row's
amount is NULL. NULL amounts are ignored in sign checks and NPV
calculations.

Read-only comparisons against the existing functions matched exactly
for all tested account and classification XIRR values, including NULL
results. The migration was applied to the development database. PostgreSQL
function-definition inspection confirmed that both wrappers use the
shared solver. The earlier exact-result comparisons matched all tested
account and classification values, including NULL results. Five post-migration requests to GET /api/dashboard returned HTTP 200,
with an average response time of 1.413 seconds. The earlier observed
baseline was approximately 2.74 seconds, an improvement of approximately
48.4%. This is an observed before/after comparison in the development
environment, not a controlled benchmark.

### Current database implementation status

The current valuation endpoint now includes live portfolio, account and
security XIRR and daily performance metrics. These are application-layer
calculations using the shared solver and existing cash-flow generators;
they are now backed by the applied shared-solver implementation.
The historical optimization migration is also applied and verified.

The older planned-work entries in Section 6 describe the state at their
original checkpoint. The current valuation and live quote-refresh
implementation is documented in the later development records and
`VALUATION_DESIGN.md`.


## 11. 27–28 December 2026 — Linked security demergers

### Applied migrations

| Migration | Status | Purpose |
|---|---|---|
| `20261227_add_security_demerger_support.sql` | Applied and production schema verified | Adds `security_demerger_actions`, links transaction legs through `demerger_action_id`, adds DEMERGER_OUT/DEMERGER_IN support and updates security-level XIRR flow construction |
| `20261228_add_demerger_quantity_override.sql` | Applied and production schema verified | Adds nullable `resulting_quantity_override NUMERIC(20,6)` with a positive-value CHECK constraint |

The 28 December migration was applied to production `portfolio_db` with
`ON_ERROR_STOP=1` and completed with COMMIT. The new column and constraint
were inspected in PostgreSQL after application.

### Schema and application behaviour

- `security_demerger_actions` stores one master event and its official
  ratio, cost-allocation percentage, allocated cost basis and metadata.
- `security_transactions.demerger_action_id` associates the two linked
  DEMERGER_OUT/DEMERGER_IN legs with that event.
- The optional actual quantity override allows the credited whole-share
  quantity to differ from the ratio-derived entitlement without falsifying
  the official ratio.
- The override is nullable, positive when supplied, limited to six decimal
  places, and validated by the application not to exceed the ratio-derived
  entitlement.
- The API exposes create, update, delete and grouped transaction-event
  operations. Linked legs are managed atomically through the action API.

### Production verification

- Automated Python suite: 255 tests passed before production migration
  and restart.
- Python compilation and JavaScript syntax checks passed.
- Production migration completed and the new column/constraint were
  verified.
- `portfolio_flask.service` restarted successfully; the transaction-event
  endpoint returned HTTP 200.
- Browser validation confirmed the optional field is editable after a
  hard refresh and that the existing HUL action remains editable with a
  blank override.
- HUL/KWIL and ITC/ITC Hotels actions were verified in the production
  database, including their linked transaction legs and resulting
  holdings/cost bases.
- Security XIRR contained the two equal-and-opposite synthetic demerger
  flows. Account-level and total-portfolio XIRR cash-flow queries each
  returned zero demerger-referenced rows.

The detailed corporate-action quantities and reconciliations are recorded
in `PORTFOLIO_DATA_MIGRATION_STATUS.md`. The XIRR accounting boundary is
described in `VALUATION_DESIGN.md`.


## 12. 29 December 2026 — ESOP grant support

### Applied migration

| Migration | Status | Purpose |
|---|---|---|
| `20261229_add_esop_grant_support.sql` | Applied and production schema verified | Adds `ESOP_GRANT` to the supported security transaction types and updates transaction constraints, holding/cost-basis calculations and security-level XIRR flow construction |

The migration was applied to production `portfolio_db` with
`ON_ERROR_STOP=1` and completed with COMMIT.

### Transaction and valuation behaviour

- `ESOP_GRANT` requires a positive quantity.
- `price` and `settlement_amount` are NULL; corporate-action ratio fields
  and `demerger_action_id` are also NULL.
- The grant increases quantity held without increasing cost basis.
- The grant does not create account or portfolio cash flows.
- Granted shares remain included in account, classification and
  total-portfolio securities valuations.
- If an account-security has an ESOP grant on or before the valuation
  date, its individual security XIRR is excluded as a whole.
- ESOP grants can be edited and deleted through the ordinary transaction
  workflow.

### Production verification

The production example is five KPIT Technologies (`KPITTECH`) shares
recorded in Zerodha with grant date 1 January 2020. The transaction was
verified with quantity 5, NULL price and settlement amount, zero cost basis
and zero average cost.

As of 28 December 2026, the KPIT price was INR 539.90, giving the five
shares a market value of INR 2,699.50. The shares were included in the
Zerodha account and total-portfolio terminal valuations. Individual KPIT
security XIRR transaction and valuation flow checks both returned zero
rows. Account and total-portfolio XIRR continued to use their aggregate
terminal valuation flows.

### Application validation and schema reference

- Full Python unittest suite: **255 tests passed**.
- Python compilation and JavaScript syntax checks passed.
- `git diff --check` passed.
- Production Flask service restarted successfully.
- Browser hard-refresh validation confirmed the ESOP quantity field and
  successful recording of the five-share grant.
- `docs/DATABASE_SCHEMA_REFERENCE.sql` was refreshed from the production
  public schema after the migration. It is a schema-only reference
  snapshot, not a migration.
