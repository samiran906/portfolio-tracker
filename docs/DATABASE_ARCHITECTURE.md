# Portfolio Tracker — Database Architecture

**Last updated:** 7 December 2026  
**Database:** PostgreSQL 16, database name \`portfolio_db\`  
**Runtime application role:** \`portfolio_api\` (verified from the application's \`.env\` configuration)

This document describes the established data model and the financial meaning of the main tables. It is deliberately focused on relationships and invariants rather than attempting to replace the live PostgreSQL catalog. Before changing a column, constraint, index, function signature or owner, inspect the actual database.

---

## 1. Architecture overview

The database separates the portfolio into these domains:

1. **Accounts** — where assets and investments are held.
2. **Securities and account-security associations** — what instruments are held in which accounts.
3. **Security transactions** — the event history used to derive quantities held and cost basis.
4. **Account cash transactions and transfers** — cash movement history.
5. **Wallet and bank balance snapshots** — user-entered balance observations for accounts whose live balance is not derived solely from the transaction ledger.
6. **Prices and FX rates** — historical valuation inputs and the latest quote cache.
7. **Classifications and dividends** — reporting dimensions and income records.
8. **XIRR ledgers and valuation functions** — cash-flow construction and return calculations.
9. **Balance-only accounts** — assets such as retirement balances that contribute to net worth but are not treated as security portfolios.

The main relationship is:

~~~text
accounts
  ├── account_securities ── securities
  │       └── security_transactions
  ├── account_cash_transactions
  ├── account_transfers (source and destination account)
  ├── account_wallet_cash / account_wallet_cash_history
  ├── account_bank_balance_history
  └── balance-only account snapshots

securities
  ├── security_prices (dated historical prices)
  ├── security_quotes (latest quote cache)
  ├── security_classifications ── classifications
  └── security_dividends
~~~

The exact foreign-key and index definitions should be read from PostgreSQL before a schema migration.

## 2. Accounts

The accounts table is the central owner of cash and security positions.

Known business fields include:

- ID and unique account name.
- Account type.
- Base currency (three-letter currency code; currently INR for the listed accounts).
- Active/inactive state.
- Account role.
- Funding model.
- Creation/update timestamps.

### Account role

- PORTFOLIO: contributes to investment portfolio value and consolidated portfolio valuation.
- BALANCE_ONLY: contributes to net worth as a reported balance, but is not treated as a securities portfolio account.

### Account type

The current system uses BROKER for broker accounts and BANK for bank accounts. Retirement balances are tracked as BALANCE_ONLY account balances.

### Funding model

The funding model migration adds a constrained field to accounts:

| Value | Meaning |
|---|---|
| WALLET | Broker has an explicit cash wallet. Cash contributions/withdrawals are reflected in the wallet/cash ledger; security trades are not separately counted as external portfolio contributions. |
| DIRECT_BANK | Broker trades are funded directly from the linked bank. BUY/SELL settlement amounts are included as external flows for account and total-portfolio XIRR and dashboard invested-capital/daily-flow logic. |
| NOT_APPLICABLE | The account is not modelled as a broker funding account. |

Current broker configuration:

| Account | Funding model |
|---|---|
| Zerodha | WALLET |
| INDmoney | WALLET |
| Paytm Money | DIRECT_BANK |

The funding model is not the same thing as account role or account type.

## 3. Securities and account-security associations

### Securities

The securities table stores instrument metadata. Known fields include:

- ID.
- Name and symbol.
- Instrument type.
- Currency.
- Exchange.
- Country.
- Active flag.
- Timestamps.

The design intentionally does not require issuer or ISIN fields; those were discussed and omitted from the user's chosen schema.

### Account securities

The account_securities table associates a security with a specific account. It is the key used by security transactions and holding calculations. A single security can be held in more than one account, so the account-security association—not only the security ID—is important when calculating holdings and security-level XIRR.

### Security transactions

The agreed transaction fields are:

- ID.
- account_security_id.
- transaction_date.
- transaction_type.
- quantity.
- price.
- settlement_amount.
- currency.
- reference.
- notes.
- created_at.

The selected transaction types are:

- BUY
- SELL
- BONUS
- SPLIT
- DEMERGER_OUT
- DEMERGER_IN

Important semantics:

- Users enter positive quantity and settlement amounts for BUY and SELL; transaction type determines the direction.
- Quantity supports fractional units.
- Settlement amount represents the actual trade settlement value and does not include a separately calculated charge model.
- Price precision and quantity precision are defined in the database; inspect the actual column types before changing them.
- BONUS and SPLIT are corporate actions affecting quantity and per-unit cost basis. Their treatment is implemented in holding/cost-basis functions and should not be replaced by manually editing prior BUY rows without an approved migration.
- The user-facing transaction type is DEMERGER. It is persisted as
  DEMERGER_OUT and DEMERGER_IN, the two linked ledger legs of one action.
  They are managed through the demerger-action API, not as independent
  ordinary transactions.

### Linked security demergers

`security_demerger_actions` is the master record for a demerger event.
It identifies the account, parent and resulting account-security
associations, ledger date, announced share ratio, official cost-allocation
percentage, allocated cost basis, reference and notes.

`security_transactions.demerger_action_id` links the two ledger legs to
the master action:

- DEMERGER_OUT identifies the parent-side cost-basis allocation.
- DEMERGER_IN records the resulting security's credited quantity and
  transferred cost basis.
- Both legs share the action date, reference and notes.
- The parent share quantity is preserved; the allocated cost basis is
  transferred to the resulting security.
- The action and both legs are created, updated and deleted atomically.
- Generic transaction edit/delete endpoints reject linked demerger legs;
  the action endpoints own their lifecycle.

The master action stores `parent_shares` and `resulting_shares` as the
official entitlement ratio. The optional `resulting_quantity_override`
column stores the actual credited quantity when it differs from the
ratio-derived entitlement, for example when a fractional entitlement is
excluded. It is nullable; NULL retains the ratio-derived behaviour.
Application validation requires a positive override no greater than the
ratio-derived entitlement.

The backend validates the account/security associations, currency and
active leaf classification before creating the action. The v1 workflow
requires the resulting security and its account-security association to
exist before the demerger is entered.

### ESOP grants

`ESOP_GRANT` records shares granted to an account-security association
without recording a purchase payment.

- Quantity must be positive.
- `price` and `settlement_amount` must be NULL.
- Corporate-action ratio fields and `demerger_action_id` must be NULL.
- The grant increases the held quantity but does not increase cost basis.
- The resulting average cost remains unchanged; a holding consisting only
  of granted shares has zero cost basis and zero average cost.
- Grants use the ordinary transaction history and can be edited or deleted
  through the generic transaction workflow.

The transaction is not a cash deposit, withdrawal or external investment
flow. It must not create account or portfolio cash activity.

The current implementation also applies a deliberate security-level XIRR
boundary: when an account-security has an `ESOP_GRANT` dated on or before
the requested valuation date, its individual security XIRR is excluded.
This avoids reporting a conventional purchase-based return for a position
containing granted shares with no recorded acquisition cost. The holding
itself remains eligible for market valuation.

## 4. Cash transactions and account transfers

### Account cash transactions

The cash transaction ledger records cash activity separately from security trades. The transaction types currently used are:

- DEPOSIT
- WITHDRAWAL
- DIVIDEND

Cash amount is entered as a positive amount; the transaction type determines whether it increases or decreases account cash.

For XIRR, the perspective is the investor's portfolio:
- DEPOSIT into an investment account is an external contribution and is negative in XIRR cash-flow convention.
- WITHDRAWAL from an investment account is an external return and is positive.
- DIVIDEND is positive income at the account/portfolio level.

The precise table DDL should be inspected rather than inferred from API payloads.

### Account transfers

The known account_transfers structure includes:

- ID.
- transfer_date.
- from_account_id.
- to_account_id.
- amount (numeric).
- currency (CHAR(3)).
- reference.
- notes.
- created_at.

A transfer is an internal movement between accounts. It must not be counted as a new external contribution to the total portfolio. It decreases the source account cash and increases destination account cash.

**Known design limitation:** the transfer row stores one amount and one currency. It cannot independently represent different source and destination amounts for a cross-currency transfer, such as USD leaving one account and INR arriving in another with a conversion spread or fee. Do not assume the schema fully models cross-currency transfer details. If this becomes necessary, design explicit source amount/currency and destination amount/currency fields, plus any FX rate and fee, before implementing such transfers.

## 5. Wallet cash and history

### Current wallet table

The account_wallet_cash table represents the most recently saved wallet cash for supported broker accounts. It stores the account, cash balance, currency and update timestamp.

Current supported accounts:
- Zerodha (account 1): INR.
- INDmoney (account 2): USD.

### Wallet history

The account_wallet_cash_history table records user-entered balance snapshots with:

- account_id.
- balance_date.
- cash_balance.
- currency.
- recorded_at.

The account/date pair identifies the daily snapshot. Saving again on the same day updates that account/date row rather than producing a second snapshot for the same day.

The helper function:

- public.get_account_wallet_cash_as_of_date(account_id, valuation_date)

returns the latest wallet snapshot dated on or before the requested valuation date. If no history entry exists, valuation functions fall back to the applicable cash transaction/transfer ledger calculation.

Wallet snapshots are not cash-flow events and must not be added to XIRR as deposits or withdrawals.

## 6. Bank balance history

The bank snapshot table was added in migration:

- migrations/20261206_add_bank_balance_history.sql

### Table: account_bank_balance_history

Columns:

| Column | Meaning |
|---|---|
| account_id | Bank account ID; references accounts |
| balance_date | Snapshot calendar date |
| balance | Single total balance, used for Kotak |
| global_market_balance | SBI allocation earmarked for global markets |
| indian_market_balance | SBI allocation earmarked for Indian markets |
| recorded_at | Timestamp when the snapshot was saved |

The primary key is (account_id, balance_date).

Database checks enforce:
- No stored balance component may be negative.
- Either the single total balance is populated and both SBI allocation fields are NULL, or the single total balance is NULL and both allocation fields are populated.

The database shape check does not by itself identify a specific bank account. The application API enforces the supported account mapping:
- ID 8 / Kotak Bank: one balance field.
- ID 9 / SBI Bank: both allocation fields.

SBI total is calculated as:

~~~text
SBI total = global_market_balance + indian_market_balance
~~~

The bank snapshot is an end-of-day/current balance observation for its balance_date. A new same-day save updates that day's row.

### Helper function

- public.get_account_bank_balance_as_of_date(account_id, valuation_date)

The helper:
1. Finds the latest snapshot where balance_date is on or before the valuation date.
2. Uses balance for a single-balance bank, or the sum of the two SBI allocations.
3. Applies only cash transactions dated after that snapshot and on/before the valuation date.
4. Subtracts transfers out and adds transfers in over the same post-snapshot date range.
5. If no snapshot exists, uses zero as the baseline and derives cash from the entire qualifying transaction/transfer ledger up to the valuation date.

A snapshot is not a deposit. It replaces the need to reconstruct the balance from older ledger entries up to that snapshot date. Applying ledger movements dated on or before the snapshot as well would double-count them.

### API routes

Implemented in app.py:

| Method | Route | Purpose |
|---|---|---|
| GET | /api/manage/bank-balances | Return latest saved snapshot for each supported bank |
| PUT | /api/manage/bank-balances/8 | Save Kotak single balance |
| PUT | /api/manage/bank-balances/9 | Save SBI global and Indian allocations |

The API uses the Asia/Kolkata date for the snapshot. It validates finite, non-negative numeric values with at most two decimal places.

### Database permissions

The Flask connection uses runtime role portfolio_api. The role was granted:

- SELECT
- INSERT
- UPDATE

on public.account_bank_balance_history.

If a save returns an insufficient-privilege error, verify grants rather than changing table ownership or granting broad database privileges.

## 7. Classifications

The classifications table supports named classifications and parent-child hierarchy. The security_classifications table associates securities with classifications.

Known classification examples include:
- India Equity.
- International Equity.
- Debt.
- Gold.
- Silver.
- Fixed Income.

Debt-classified securities contribute to the dashboard's debt investment metric and Emergency Fund calculation.

The Emergency Fund rule is a dashboard policy, not an account role:
- Kotak Bank balance is included.
- Debt-classified investments are included.
- SBI Bank balance is excluded because it is earmarked for market opportunities.

The dashboard currently identifies the eligible bank by account name, Kotak Bank. If the policy needs to become configurable, consider a dedicated eligibility attribute rather than scattering account-name conditions.

## 8. Security prices, quotes and currency

### Historical daily prices: security_prices

The known security_prices structure contains a security ID, price date, OHLC price fields and currency. The current historical valuation path calls:

- public.get_security_price_as_of_date(security_id, valuation_date)

This retrieves the applicable historical price on or before the valuation date.

Historical prices are used for date-based valuations and should remain historical records. Do not overwrite them with minute-by-minute quote updates.

### Latest quote cache: security_quotes

The known security_quotes structure is keyed by security_id and stores the latest quote fields, including:
- price.
- quote_time.
- open_price.
- high_price.
- low_price.
- previous_close.
- currency.

This table is a natural place for the most recent quote per security. However, the existence of this table does not mean that a real-time market-data provider or WebSocket feed is already integrated into the dashboard. The current historical valuation path uses the historical security price helper.

### FX rates

The fx_rates table stores dated currency rates. The helper:

- public.get_fx_rate_as_of_date(base_currency, quote_currency, valuation_date)

uses a direct rate where available, or a reciprocal reverse rate where applicable, selecting the latest available rate on or before the requested date. Same-currency conversion is 1.0. Missing FX data should remain visible as a data-quality issue; do not silently invent a rate.

The conversion helper:

- public.convert_currency_amount_as_of_date(amount, from_currency, to_currency, valuation_date)

is used by account and portfolio valuation functions to normalise values.

Consolidated reporting is in INR. INDmoney's securities and wallet cash are USD-denominated and converted using the date-appropriate FX rate.

## 9. Dividends and income

The project has a security_dividends table for dividend details. The user's chosen accounting approach separates dividend income from security performance:

- Dividend income should not be inserted into the security's BUY/SELL XIRR cash flows.
- Dividend income should affect account-level and total-portfolio cash/income performance according to the account cash ledger.
- Dividend cash is received in a bank account, then may later be transferred to an investment broker. Such transfers are internal movements, not a second external contribution.
- The user has described importing dividend details periodically and recording/transferring the cash. Preserve the actual date/amount from the dividend record when entering the associated cash transaction.

Inspect current dividend-related SQL and API paths before altering this treatment.

## 10. XIRR ledgers

The project contains xirr_ledgers and SQL functions that construct dated cash-flow series for:
- A security/account-security association.
- An account.
- The total portfolio.

The XIRR cash-flow functions are described in [VALUATION_DESIGN.md](VALUATION_DESIGN.md). The xirr_ledgers table and solver design should not be bypassed with ad hoc dashboard formulas.

## 11. Balance-only accounts and portfolio groups

NPS and EPS are BALANCE_ONLY accounts. They have balance snapshots rather than security transactions in the main portfolio. Their latest snapshot contributes to retirement balance and net worth, not the security portfolio valuation.

The schema also contains portfolio groups and portfolio group members. Inspect their actual DDL before changing group membership or aggregation logic.

## 12. Inspecting the live schema

Use the following read-only catalog queries before making a database change.

List tables:

~~~sql
SELECT table_schema, table_name
FROM information_schema.tables
WHERE table_schema = 'public'
  AND table_type = 'BASE TABLE'
ORDER BY table_name;
~~~

Inspect columns for one table:

~~~sql
SELECT
    column_name,
    data_type,
    character_maximum_length,
    numeric_precision,
    numeric_scale,
    is_nullable,
    column_default
FROM information_schema.columns
WHERE table_schema = 'public'
  AND table_name = 'account_bank_balance_history'
ORDER BY ordinal_position;
~~~

Inspect function signatures, owners and complete definitions:

~~~sql
SELECT
    p.oid::regprocedure AS function_signature,
    pg_get_userbyid(p.proowner) AS owner,
    pg_get_functiondef(p.oid) AS definition
FROM pg_proc AS p
JOIN pg_namespace AS n ON n.oid = p.pronamespace
WHERE n.nspname = 'public'
  AND p.proname IN (
      'get_account_valuation_as_of_date',
      'get_total_portfolio_valuation_as_of_date',
      'get_account_bank_balance_as_of_date',
      'get_account_wallet_cash_as_of_date'
  )
ORDER BY p.proname;
~~~

Check the current application role and database:

~~~sql
SELECT current_user, current_database();
~~~

Use the DATABASE_URL from .env but never print the connection string itself.

## 13. Migration inventory at the current checkpoint

The following incremental migrations are present in the repository at the documented checkpoint:

| Migration | Purpose |
|---|---|
| 20261206_add_account_funding_model.sql | Add constrained broker funding model to accounts |
| 20261206_set_broker_funding_models.sql | Configure Zerodha/INDmoney as WALLET and Paytm Money as DIRECT_BANK |
| 20261206_add_direct_bank_xirr_flows.sql | Include DIRECT_BANK broker BUY/SELL settlement flows in account and total portfolio XIRR |
| 20261206_use_wallet_history_in_valuations.sql | Use wallet history for date-based account and total portfolio valuation |
| 20261206_add_bank_balance_history.sql | Create bank snapshot history and bank as-of-date helper |
| 20261206_use_bank_balance_history_in_valuations.sql | Wire bank history helper into account and total portfolio valuation |
| 20261227_add_security_demerger_support.sql | Add linked demerger actions, transaction legs and security-only XIRR flows |
| 20261228_add_demerger_quantity_override.sql | Add optional actual resulting quantity for fractional-entitlement handling |

These migration files are part of the source-controlled deployment history. Keep them even after successful application. Do not apply them again blindly; inspect the current schema/function definitions and migration state first.

## 14. Live database object inventory

**Inventory checkpoint:** 8 December 2026
**Database:** development `portfolio_db`
**Schema:** `public`

The live database inventory captured at this checkpoint contains:

- 19 base tables
- 24 views
- 21 SQL functions
- Associated indexes, constraints, sequences and other schema objects

The complete PostgreSQL schema-only snapshot is stored in
`DATABASE_SCHEMA_REFERENCE.sql`. It contains the actual definitions of the
objects, not just their names.

### 14.1 Base tables

| Table | Responsibility |
|---|---|
| `accounts` | Portfolio, bank, wallet and retirement accounts |
| `account_securities` | Security associations with accounts |
| `securities` | Security master data and instrument metadata |
| `security_transactions` | Security purchase, sale and other transactions |
| `account_cash_transactions` | Account cash movements |
| `account_transfers` | Transfers between accounts |
| `account_wallet_cash` | Latest manually maintained wallet cash |
| `account_wallet_cash_history` | Dated wallet cash observations |
| `account_bank_balance_history` | Dated bank balance observations |
| `account_balance_snapshots` | Balance-only account snapshots, including retirement accounts |
| `security_prices` | Historical daily security prices and NAV observations |
| `security_quotes` | One latest accepted quote/NAV observation per security |
| `fx_rates` | Historical foreign exchange rates |
| `classifications` | Portfolio classification definitions |
| `security_classifications` | Security-to-classification associations |
| `security_dividends` | Dividend and income records |
| `xirr_ledgers` | XIRR ledger definitions |
| `xirr_ledger_entries` | XIRR ledger entries |
| `xirr_ledger_sources` | Source associations for XIRR entries |

The list above is the documented inventory. For exact column types,
defaults, nullability, keys, constraints and indexes, consult the SQL
schema reference rather than relying on this summary.

### 14.2 Views

The live inventory contains these 24 public views:

1. `account_cash_balances`
2. `account_portfolio_valuations`
3. `account_return_summary`
4. `account_security_holdings`
5. `account_security_totals`
6. `account_security_transaction_calculations`
7. `account_security_valuations`
8. `account_summary`
9. `classification_return_summary`
10. `classification_summary`
11. `classification_valuations`
12. `current_security_holdings`
13. `portfolio_reporting_reconciliation`
14. `portfolio_return_summary`
15. `portfolio_summary`
16. `retirement_account_balances`
17. `security_return_summary`
18. `security_summary`
19. `security_xirr_cash_flows`
20. `security_xirr_transaction_flows`
21. `security_xirr_valuation_flows`
22. `total_net_worth`
23. `total_portfolio_valuation`
24. `xirr_cash_flows`

`account_security_transaction_calculations` was inspected and confirmed to
be a regular recursive PostgreSQL view, not a materialized view or table.
It calculates transaction-sequence holdings, quantity held, cost basis and
average cost, with transaction ordering based on transaction date and
transaction ID.

Do not replace or duplicate this view's calculation logic without first
reviewing its current definition and the dependent views/functions.

### 14.3 SQL functions

The live inventory contains these 21 public functions:

| Function | Arguments | Return |
|---|---|---|
| `convert_currency_amount_as_of_date` | amount, from currency, to currency, valuation date | numeric |
| `get_account_bank_balance_as_of_date` | account ID, valuation date | cash balance, currency, balance date |
| `get_account_cash_balance_as_of_date` | account ID, valuation date | numeric |
| `get_account_valuation_as_of_date` | account ID, valuation date | account valuation row |
| `get_account_wallet_cash_as_of_date` | account ID, valuation date | cash balance, currency, balance date |
| `get_account_xirr_as_of_date` | account ID, valuation date | numeric |
| `get_account_xirr_cash_flows_as_of_date` | account ID, valuation date | account cash-flow rows |
| `get_classification_valuation_as_of_date` | classification ID, valuation date | classification valuation row |
| `get_classification_xirr_as_of_date` | classification ID, valuation date | numeric |
| `get_classification_xirr_cash_flows_as_of_date` | classification ID, valuation date | classification cash-flow rows |
| `get_current_portfolio_valuation_date` | none | date |
| `get_fx_rate_as_of_date` | from currency, to currency, valuation date | numeric |
| `get_security_holding_as_of_date` | account-security ID, valuation date | quantity, cost basis, average cost |
| `get_security_price_as_of_date` | security ID, valuation date | daily price row |
| `get_security_valuation_as_of_date` | account-security ID, valuation date | security valuation row |
| `get_security_xirr_as_of_date` | account-security ID, valuation date | numeric |
| `get_security_xirr_cash_flows_as_of_date` | account-security ID, valuation date | security cash-flow rows |
| `get_security_xirr_valuation_flow` | account-security ID, valuation date | security valuation-flow rows |
| `get_total_portfolio_valuation_as_of_date` | valuation date | total valuation row |
| `get_total_portfolio_xirr_as_of_date` | valuation date | numeric |
| `get_total_portfolio_xirr_cash_flows_as_of_date` | valuation date | portfolio cash-flow rows |

The exact PostgreSQL argument types, output column types and complete
function bodies are preserved in `DATABASE_SCHEMA_REFERENCE.sql`.

These functions form the historical/as-of-date valuation and return
calculation layer. Preserve their date-boundary semantics. Current/latest
valuation work must use a separate path unless a deliberate design review
approves a change to historical behaviour.

### 14.4 Important database design boundaries

- `security_prices` stores historical daily observations.
- `security_quotes` stores one latest accepted observation per security.
- `account_wallet_cash` is the latest wallet balance; wallet history stores
  dated observations.
- `account_bank_balance_history` stores dated bank balance snapshots.
- `account_balance_snapshots` stores balance-only account observations.
- `fx_rates` stores dated exchange-rate observations.
- The historical valuation functions use as-of-date data and must remain
  reproducible.
- The current valuation path is a separate planned feature; it must not
  silently change historical valuation functions.

### 14.5 Quote provider provenance

The `security_quotes.provider` column was added by
`20261208_add_security_quote_provider.sql`.

Allowed values:

- `NSE`
- `Yahoo Finance`
- `MFapi`
- `NULL` for legacy or unknown provenance

The column is nullable intentionally. Existing quote rows were not
backfilled because their original provider could not always be established
reliably.

The storage upsert updates provider metadata only when the incoming
observation has a strictly newer `quote_time`. Equal or older observations
do not overwrite the stored quote or its provider.

Provider provenance is not itself a freshness classification. In
particular, `Yahoo Finance` does not automatically mean a live quote, and
`MFapi` represents a mutual-fund NAV observation rather than an intraday
exchange quote.

### 14.6 How to use the schema snapshot

`DATABASE_SCHEMA_REFERENCE.sql` is a schema-only reference generated from
the development database after the provider-provenance migration on
8 December 2026.

It is not a migration and must not be executed as a routine update.

Regenerate it when a meaningful database schema change has been applied
and verified. Review the diff before replacing the prior reference.
A code-only change does not require regeneration.

For a feature-specific database question, consult this snapshot and the
database changelog first. Inspect the live database only when the recorded
state is insufficient or potentially out of date.

## 15. XIRR solver extension — 22 December 2026

The 8 December 2026 function inventory above is a historical inventory
snapshot, not a complete list of functions added later.

Migration `20261222_add_live_xirr_solver.sql` adds:

`public.calculate_xirr_from_cash_flows(p_entry_dates date[], p_amounts numeric[])`

This reusable numerical solver accepts paired date and amount arrays.
It returns NULL when the inputs do not contain both positive and negative
cash flows, and raises an exception for mismatched array cardinalities.
The live performance layer uses it for current portfolio, account and
security XIRR calculations.

The migration was applied and verified in the development database.

Migration `20261222_optimize_historical_xirr.sql` was applied to the
development database. Database function definitions were inspected and
confirmed that both account and classification XIRR wrappers use the
shared solver after generating each cash-flow series once.

The detailed function definitions in `DATABASE_SCHEMA_REFERENCE.sql`
remain tied to the snapshot date stated in that file. Regenerate and review that reference as a separate documentation task
when the database function inventory is next refreshed.

## 16. Security return summary performance optimization — 29 December 2026

> Historical preparation record: the migration was subsequently applied and verified; see the applied validation section below.

Migration `20261229_optimize_security_return_summary.sql` has been
prepared for review and is **not applied**.

The existing `security_summary` view obtains each holding through
`get_security_valuation_as_of_date()`. The former
`security_return_summary` view selected from `security_summary`, so a
dashboard query joining both views caused the valuation function to be
evaluated independently in both branches.

The prepared replacement decouples the return-summary row source from
`security_summary`:

- `portfolio_securities` materializes the account, account-security and
  security identity rows for accounts whose role is `PORTFOLIO`.
- `latest_holdings` materializes the latest row from
  `account_security_transaction_calculations` for each account-security
  at or before the reporting date, ordered by transaction date and
  transaction ID descending.
- Only nonzero holdings are included, matching the existing
  `security_summary` population.
- The existing security XIRR cash-flow function and array-based solver
  remain unchanged. This preserves their terminal market-value flow,
  ESOP-grant exclusion and linked demerger flow behaviour.

Read-only `EXCEPT ALL` comparison returned 88 rows from both the current
and candidate views, with zero rows differing in either direction.
The dashboard query plan measured 5,210.116 ms for the current query and
3,586.987 ms for the batched candidate (approximately 31.2% faster in
that single observed run). Shared buffer hits fell from 120,032 to
85,952. These timings are observational, not a controlled benchmark.

At the time of this preparation record, the migration had not yet been
applied. It was subsequently deployed and verified in the applied
validation section below.

## Security return summary optimization — applied validation

The prepared migration `20261229_optimize_security_return_summary.sql`
was subsequently applied successfully to `portfolio_db` on 29 December 2026.

The deployed view preserves the original seven-column interface and
returns 88 rows. Its `portfolio_securities` and `latest_holdings` CTEs
are materialized, while the existing security XIRR cash-flow function
and array-based solver remain unchanged.

The deployed security dashboard query measured 3,600.051 ms and 85,954
shared buffer hits, compared with the prior 5,210.116 ms and 120,032
shared buffer hits. This is an observed single-run improvement of
approximately 30.9%; it is not a controlled benchmark.

The migration is applied. API benchmark results and the next
classification-summary investigation are recorded in the development
log and project context.


## Classification reporting optimization — 2026-12-29

The V2 classification reporting views reuse a shared reporting-date, classification-security, holdings, price, valuation and transaction-flow pipeline. This avoids repeatedly invoking classification valuation and XIRR calculations for each classification.

Compatibility and correctness:
- Existing output columns and types are preserved.
- Both classification views passed parity validation: five rows each and zero differences.
- Valuation comparison was exact. XIRR differences were checked against a tolerance of 0.00000001 percentage points.
- The dependent `portfolio_reporting_reconciliation` view remains operational.

Performance:
- Classification dashboard query: 5,023.666 ms before and 2,119.821 ms after (approximately 57.8% faster).
- Shared buffer hits: 32,373 before and 25,329 after.

The subsequent V3 optimization replaced the latest-price scan and external sort with indexed LATERAL lookups. The remaining significant cost in the classification valuation query is converted-position processing, including currency conversion. This is reserved for a separate investigation; the classification XIRR view and its transaction-flow logic remain unchanged by V3.

## Classification reporting optimizations V3–V5 — 2026-12-29

The classification reporting pipeline received three successive optimizations.

### V3 — Indexed latest-price lookup

- Replaced the `DISTINCT ON` full price-history scan in `classification_summary` with a LATERAL lookup.
- Uses the existing `uq_security_prices_date` index on `(security_id, price_date)`.
- Performs 88 backward index lookups for the 88 classified securities.
- Eliminates the 188,978-row price-history scan, external merge sort and associated temporary disk I/O.
- Preserves all eight output columns and types.

### V4 — Valuation FX-rate reuse

- Added materialized distinct-price-currency and currency-rate CTEs.
- Resolves the valuation-date FX rate once per distinct price currency instead of repeatedly converting each position.
- Reuses the rate when converting cost and current values.
- Preserves NULL handling and the existing missing-FX fallback behaviour.
- Retains the V3 LATERAL latest-price lookup and the existing valuation aggregation and rounding.

The isolated deployed `classification_summary` query measured 80.558 ms after V4, compared with 262.360 ms after V3.

### V5 — Classification XIRR FX-rate reuse

- Optimized `classification_return_summary`.
- Retains the LATERAL latest-price lookup and valuation FX-rate reuse.
- Builds a distinct set of historical transaction currency/date pairs and resolves each FX rate once.
- Reuses those rates across transaction flows sharing the same currency and transaction date.
- The tested data contained 1,167 transaction rows and 527 distinct currency/date pairs.
- Historical FX conversion continues to use each transaction's own date, not the reporting date.
- Preserves transaction signs, transaction dates, NULL behaviour, missing-FX fallback, terminal valuation flows and the existing XIRR solver.

### Compatibility and correctness

- V5 preserves the four-column `classification_return_summary` interface and its output types.
- Candidate-to-live comparison returned five rows on each side and zero differing rows.
- All five XIRR values matched exactly.
- `portfolio_reporting_reconciliation` remained operational.
- No transaction or financial data was modified.

### Deployed performance

- `classification_summary`: 80.558 ms after V4, compared with 262.360 ms after V3.
- `classification_return_summary`: 1,675.039 ms before V5 and 444.116 ms after V5, approximately 73.5% faster.
- V5 shared buffer hits: 5,714, compared with 18,992 before V5.
- V5 temporary disk reads/writes: zero, compared with 790/793 before V5.

The deployed V5 plan confirms 88 indexed latest-price lookups, two valuation currency-rate lookups and 527 historical transaction FX lookups. Historical transaction FX lookup remains a significant part of the view execution time.

These are observed query-plan measurements, not controlled load tests.

## 17. Live portfolio valuation and batched security XIRR — 29 December 2026

Migration `20261229_optimize_live_xirr_valuation.sql` was applied and
verified in `portfolio_db`.

The database changes:
- Replaced repeated per-security holding lookups in
  `get_total_portfolio_valuation_as_of_date(date)` with a set-based
  latest-holdings calculation.
- Added `get_all_security_xirr_cash_flows_as_of_date(date)` to retrieve
  historical security XIRR cash flows for all eligible securities in one
  database call.
- Retained the original single-security cash-flow function for
  compatibility.
- Preserved BUY/SELL, demerger cost-basis, ESOP-grant exclusion and
  valuation-date behaviour.

Validation:
- Batched cash-flow function returned 1,258 rows across 87 securities.
- Portfolio valuation and batched cash-flow parity checks passed across
  16 valuation dates before deployment.
- No transaction or financial data was modified.

The Python integration in `live_performance.py` now invokes the batch
function once and groups the returned rows by account-security ID.
Current terminal values continue to come from live valuation data.
The existing XIRR solver and account/portfolio XIRR paths are unchanged.

The Python integration passed the complete 255-test suite.

## 18. Batched security return summary XIRR — 29 December 2026

Migration `20261229_batch_security_return_summary.sql` replaces the
per-account-security cash-flow retrieval in `security_return_summary`
with a batched calculation using the existing
`get_all_security_xirr_cash_flows_as_of_date(date)` function.

### Implementation

- The reporting date is materialized and shared by the view.
- The batch cash-flow function retrieves historical cash flows for all
  eligible securities in one database call.
- A `batch_xirr` CTE, explicitly declared `MATERIALIZED`, groups the
  returned cash flows by `account_security_id`.
- Entry-date and amount arrays are aggregated in deterministic
  entry-date/reference order.
- The existing `calculate_security_xirr_from_cash_flows(date[], numeric[])`
  solver calculates the XIRR for each account-security.
- The resulting XIRR values are joined to the portfolio-security and
  latest-holdings population.

The explicit materialization is important: without it, PostgreSQL
inlined the CTE and repeated the batch aggregation for each security.
The inlined candidate was rejected. The materialized candidate executes
the batch aggregation once.

### Compatibility and accounting boundaries

- The original seven-column `security_return_summary` interface,
  column order and types are preserved.
- Only nonzero latest holdings are included.
- The existing batch cash-flow function remains responsible for BUY/SELL,
  demerger cost-allocation flows, ESOP-grant exclusion and terminal
  market-value flows.
- The existing security XIRR solver is reused.
- Account-level and total-portfolio XIRR paths are not changed.
- No transaction or financial data is modified.

### Validation and performance

- Baseline and candidate results: 88 rows each.
- Exact comparison across all seven columns: zero differing rows.
- Deployed view: 88 rows, 87 non-NULL XIRR values and one NULL XIRR value.
- The rollback-only candidate query plan measured 1,925.970 ms.
- The earlier security dashboard fetch measurement was 3.593 seconds.
- After deployment, the security dashboard fetch measured 1.945 seconds.

These timings are observed measurements, not a controlled load test.

## 19. Account dashboard XIRR query materialization — 29 December 2026

The `/api/dashboard` account query in `app.py` now reads
`account_return_summary` through an explicitly MATERIALIZED
`account_returns` CTE before joining it to `account_summary`.

This prevents repeated inlining and evaluation of the account-return
view. No database objects, migrations or financial data were changed.

Validation:
- Baseline and candidate: 5 rows each; zero differences using
  bidirectional EXCEPT ALL.
- Query plan: 2,225.206 ms before, 441.624 ms after.
- Shared buffer hits: 70,918 before, 9,038 after.
- Query-level improvement: approximately 80.2%.
- Full unittest suite: 255 passed.

Deployment and API benchmark (five localhost requests each):

| Endpoint | Previous average | New average | New median | Bytes |
|---|---:|---:|---:|---:|
| `/api/dashboard` | 6.235 s | 4.491 s | 4.480 s | 47,337 |
| `/api/dashboard/current` | 2.819 s | 2.711 s | 2.747 s | 69,018 |

All requests returned HTTP 200; response sizes were unchanged.
The API averages improved by approximately 28.0% and 3.8%,
respectively. SQL-plan and API timings are distinct measurements.
The Flask service restarted successfully with two Gunicorn workers.
These were sequential localhost measurements, not a load test.

## 20. Set-based security summary valuation optimization

Prepared migration: `20261229_optimize_security_summary.sql`.

The proposed replacement for `security_summary` calculates portfolio
holdings set-wise using `account_security_transaction_calculations`,
selects the latest holding per account-security, and retrieves the
latest available price using a lateral backward index scan on
`uq_security_prices_date`.

The existing recursive holdings calculation is reused. BUY, SELL,
demerger, BONUS, SPLIT and ESOP-related calculation semantics are
not reimplemented or simplified.

The view retains its original 14-column interface, including the
unbounded `character varying` type for `security_name`. The explicit
cast is required for CREATE OR REPLACE VIEW compatibility.

The dependent `portfolio_reporting_reconciliation` view remains
unchanged. `security_return_summary` and its batch XIRR calculation
also remain unchanged.

Validation (rollback-only transaction):
- Dashboard baseline: 88 rows; candidate: 88 rows.
- Full dashboard comparison, including security XIRR: zero mismatches.
- Reconciliation output: exact match.
- Original view restored by transaction rollback.

Performance:
- Original dashboard security query: 1,934.631 ms.
- Candidate dashboard security query: 571.378 ms.
- Improvement: approximately 70.5%.
- Candidate shared buffer hits: 6,212.
- Candidate planning time: 7.603 ms.
- No temporary I/O.

The migration was subsequently applied and verified; see Deployment verification below.
No production database change or Flask restart has occurred.

### Deployment verification — 29 December 2026

Migration `20261229_optimize_security_summary.sql` was applied
successfully to `portfolio_db`.

Post-deployment verification:
- 88 security_summary rows; all 88 have valued holdings.
- All 14 columns retain their original names, order and types.
- portfolio_reporting_reconciliation matches the pre-migration
  baseline exactly.
- Flask service remained active; no restart was required.

Five sequential localhost `/api/dashboard` requests:
- Average: 3.052 s; median: 3.049 s.
- Minimum: 3.017 s; maximum: 3.081 s.
- All HTTP 200; response size unchanged at 47,337 bytes.
- 32.1% faster than the preceding 4.491 s average.
