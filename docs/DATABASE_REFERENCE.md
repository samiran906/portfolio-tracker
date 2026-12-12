# Portfolio Tracker — Database Reference

**Audit date:** 12 December 2026 · **Database:** `portfolio_db` ·
**PostgreSQL:** 16 · **Schema:** `public`

This is the reusable catalogue for SQL development. Search here before writing
a query. The supplied audit exports contained **21 functions, 24 regular
views, and index definitions**. The project inventory records 19 base tables.
The trigger query produced no public-schema trigger rows in the supplied
export. This is a dated audit, not a guarantee that the live database is
unchanged. Use `DATABASE_SCHEMA_REFERENCE.sql` (if present) or live catalogue
queries for exact table DDL and constraints.

## 1. Reuse policy

1. Search this file for an existing function/view before writing SQL.
2. Prefer a function when its date semantics and business rules match.
3. Prefer a view for established joins/aggregations, after checking NULL and
   `COALESCE(..., 0)` behaviour.
4. Do not use historical as-of-date functions for latest/current valuation.
   Phase 2 intentionally has a separate query path.
5. Do not copy SQL function logic into Python just to avoid a function call.
   Propose a reviewed migration if existing logic needs to change.
6. Preserve WALLET, DIRECT_BANK, PORTFOLIO and BALANCE_ONLY distinctions.
7. Missing data is not automatically zero.
8. Use parameterized SQL.
9. Add every new/changed database object to this reference and
   `DATABASE_CHANGELOG.md`, including signature, dependencies, caller and tests.
10. Re-audit live objects if this reference may be stale.

## 2. Base table inventory

| Area | Tables |
|---|---|
| Accounts/holdings | `accounts`, `account_securities`, `securities`, `security_transactions` |
| Classification | `classifications`, `security_classifications` |
| Market data | `security_prices`, `security_quotes`, `fx_rates` |
| Cash/snapshots | `account_cash_transactions`, `account_transfers`, `account_wallet_cash`, `account_wallet_cash_history`, `account_bank_balance_history`, `account_balance_snapshots` |
| Other | `security_dividends`, `xirr_ledgers`, `xirr_ledger_entries`, `xirr_ledger_sources` |

This 19-table list is an inventory aid; it is not a column-level schema.
Check the schema snapshot/live PostgreSQL before changing columns or constraints.

## 3. Historical valuation and currency functions

| Function signature (schema `public`) | Purpose and dependencies |
|---|---|
| `get_current_portfolio_valuation_date()` → `date` | Reporting date from maximum `security_prices.price_date` for securities held by PORTFOLIO accounts; falls back to `CURRENT_DATE`. Not necessarily wall-clock today. |
| `get_security_holding_as_of_date(p_account_security_id bigint, p_valuation_date date)` → `TABLE(account_security_id bigint, quantity_held numeric, cost_basis numeric, average_cost numeric)` | Latest row from `account_security_transaction_calculations` through the requested date, ordered by transaction date and transaction ID. Historical holding state. |
| `get_security_price_as_of_date(p_security_id bigint, p_valuation_date date)` → `TABLE(security_id bigint, price_date date, close_price numeric, currency character)` | Latest `security_prices` row on/before date. Does not use quote cache. |
| `get_security_valuation_as_of_date(p_account_security_id bigint, p_valuation_date date)` → `TABLE(account_security_id bigint, security_id bigint, security_name character varying, valuation_date date, quantity_held numeric, cost_basis numeric, price_date date, price numeric, current_value numeric, unrealized_pnl numeric)` | Combines historical holding and price; calculates market value and unrealized P&L. |
| `get_fx_rate_as_of_date(p_from_currency character, p_to_currency character, p_valuation_date date)` → `numeric` | Same currency = 1; otherwise latest positive direct rate, then reciprocal of latest positive inverse rate. Reads `fx_rates`. |
| `convert_currency_amount_as_of_date(p_amount numeric, p_from_currency character, p_to_currency character, p_valuation_date date)` → `numeric` | NULL amount returns NULL; otherwise multiplies by historical FX. Raises exception when required FX is absent. |
| `get_classification_valuation_as_of_date(p_classification_id bigint, p_valuation_date date)` → `TABLE(classification_id bigint, classification_name character varying, valuation_date date, cost_value numeric, current_value numeric, unrealized_pnl numeric, currency character)` | Aggregates leaf-classification securities using historical holdings/prices and INR conversion. |
| `get_account_wallet_cash_as_of_date(p_account_id bigint, p_valuation_date date)` → `TABLE(cash_balance numeric, currency character, balance_date date)` | Historical wallet snapshot selection; inspect full body for fallback/ledger behaviour before changing callers. |
| `get_account_bank_balance_as_of_date(p_account_id bigint, p_valuation_date date)` → `TABLE(cash_balance numeric, currency character, balance_date date)` | Historical bank snapshot baseline plus eligible movements through valuation date. Uses bank history, cash transactions, transfers and historical FX. Its NULL/COALESCE rules differ from current Phase 2 strict snapshot validation. |
| `get_account_cash_balance_as_of_date(p_account_id bigint, p_valuation_date date)` → `numeric` | Historical account cash calculation with bank/wallet/other-account branches. Inspect function body before modifying or duplicating. |
| `get_account_valuation_as_of_date(p_account_id bigint, p_valuation_date date)` → `TABLE(account_id bigint, account_name character varying, valuation_date date, securities_value numeric, cash_balance numeric, total_value numeric, currency character)` | Historical account securities plus cash. Uses historical valuation and cash helpers. |
| `get_total_portfolio_valuation_as_of_date(p_valuation_date date)` → `TABLE(valuation_date date, securities_value numeric, cash_balance numeric, total_value numeric, currency character)` | Consolidated historical portfolio value in INR. Has independent cash aggregation; it does not simply sum account-function results. |

## 4. XIRR functions

| Function signature | Purpose and dependencies |
|---|---|
| `get_security_xirr_cash_flows_as_of_date(p_account_security_id bigint, p_valuation_date date)` → `TABLE(account_security_id bigint, entry_date date, amount numeric, entry_type character varying, origin character varying, reference character varying, description text, currency character)` | BUY settlement negative, SELL positive, plus terminal security valuation. |
| `get_security_xirr_valuation_flow(p_account_security_id bigint, p_valuation_date date)` → `TABLE(account_security_id bigint, security_id bigint, security_name character varying, entry_date date, amount numeric, entry_type character varying, origin character varying, reference character varying, description text, currency character)` | Terminal market-value flow using `account_security_valuations` and holdings. Verify date semantics: supplied definition uses current valuation view. |
| `get_account_xirr_cash_flows_as_of_date(p_account_id bigint, p_valuation_date date)` → `TABLE(account_id bigint, entry_date date, amount numeric, entry_type character varying, origin character varying, reference character varying, description text, currency character)` | Non-DIRECT_BANK cash-ledger flows; DIRECT_BANK BUY/SELL flows; terminal account value. Converts to INR. |
| `get_total_portfolio_xirr_cash_flows_as_of_date(p_valuation_date date)` → `TABLE(entry_date date, amount numeric, entry_type character varying, origin character varying, reference character varying, description text, currency character)` | Consolidated cash flows excluding DIRECT_BANK ledger flows, adds DIRECT_BANK BUY/SELL and terminal total portfolio value. |
| `get_classification_xirr_cash_flows_as_of_date(p_classification_id bigint, p_valuation_date date)` → `TABLE(entry_date date, amount numeric, entry_type character varying, origin character varying, reference character varying, description text, currency character)` | Classification BUY/SELL flows plus terminal classification value, converted to INR. |
| `get_security_xirr_as_of_date(p_account_security_id bigint, p_valuation_date date)` → `numeric` | Iterative XIRR solver over security flows; NULL without both positive and negative flows; inspect convergence/error behaviour before change. |
| `get_account_xirr_as_of_date(p_account_id bigint, p_valuation_date date)` → `numeric` | Iterative account XIRR solver; NULL without positive and negative flows; can raise on derivative/convergence failure. |
| `get_classification_xirr_as_of_date(p_classification_id bigint, p_valuation_date date)` → `numeric` | Iterative classification XIRR solver; NULL without positive and negative flows. |
| `get_total_portfolio_xirr_as_of_date(p_valuation_date date)` → `numeric` | Iterative consolidated portfolio XIRR solver; NULL where valid flow signs/solution are unavailable. |

## 5. Complete view inventory (24)

| View | Purpose / reuse notes |
|---|---|
| `account_cash_balances` | Current cash projection. Account IDs 1 and 2 use `account_wallet_cash`; other accounts derive cash from DEPOSIT/WITHDRAWAL/DIVIDEND transactions and transfers. Phase 2 uses it for DIRECT_BANK ledger cash. |
| `account_portfolio_valuations` | Per-account security totals plus `account_cash_balances`; absent aggregates are coalesced to zero. |
| `account_return_summary` | Account XIRR percent at `get_current_portfolio_valuation_date()`, gated on positive and negative flows. |
| `account_security_holdings` | Transaction-aggregated quantity and net transaction value per account-security. Not the recursive transaction-sequence view. |
| `account_security_totals` | Aggregates cost/current value/unrealized P&L from `account_security_valuations`. |
| `account_security_transaction_calculations` | Recursive ordered transaction calculation with `transaction_sequence`, `quantity_held`, `cost_basis`, `average_cost`. Phase 2 latest holding source. |
| `account_security_valuations` | Joins holdings to `security_quotes` and calculates current price/value/P&L; not Phase 2 price-selection logic. |
| `account_summary` | Historical account summary using reporting date and `get_account_valuation_as_of_date`. |
| `classification_return_summary` | XIRR percentage for active leaf classifications with both flow signs. |
| `classification_summary` | Historical classification valuation summary at reporting date. |
| `classification_valuations` | Aggregates security values by leaf classification and classification share of total. |
| `current_security_holdings` | Projection over `account_security_holdings`; exposes cost basis and average cost. Not recursive calculation source. |
| `portfolio_reporting_reconciliation` | Cross-checks account, holding, classification, security and portfolio summary totals. |
| `portfolio_return_summary` | Consolidated portfolio XIRR percent at reporting date. |
| `portfolio_summary` | Consolidated historical valuation plus security cost/P&L aggregates. |
| `retirement_account_balances` | Latest dated snapshot per BALANCE_ONLY account from `account_balance_snapshots`. |
| `security_return_summary` | Per-security XIRR percentage, gated on positive and negative flows. |
| `security_summary` | Security historical valuation, quantity, cost, price and P&L at reporting date. |
| `security_xirr_cash_flows` | Union of security transaction and valuation flow views. |
| `security_xirr_transaction_flows` | BUY/SELL settlement flows with generated references. |
| `security_xirr_valuation_flows` | Terminal current market-value flow from current security valuation views. |
| `total_net_worth` | Combines `total_portfolio_valuation` and retirement balances. |
| `total_portfolio_valuation` | Aggregates `account_portfolio_valuations` for PORTFOLIO accounts. |
| `xirr_cash_flows` | Non-zero `xirr_ledger_entries` joined to `xirr_ledgers`. |

## 6. Phase 2 current query map

`current_valuation.py` deliberately does not call historical valuation functions.
It issues read-only SELECTs so current/latest rules do not weaken historical
as-of-date semantics.

| Concern | Source | Rule |
|---|---|---|
| Date/time | PostgreSQL `NOW()` | Asia/Kolkata valuation date + generated timestamp |
| Accounts | `accounts` | Active PORTFOLIO and BALANCE_ONLY |
| Holdings | `account_security_transaction_calculations` | Latest sequence per account-security; quantity > 0 |
| Daily prices/NAV | `security_prices` | Latest date <= valuation date |
| Eligible live quote | `security_quotes` | NSE provider/exchange, non-MF, matching currency, non-future time |
| FX | `fx_rates` | Latest direct or inverse rate on/before valuation date |
| Wallet cash | `account_wallet_cash` | Current snapshot; no age-stale status |
| Bank cash | `account_bank_balance_history` | Latest valid snapshot; newer incomplete warning retained |
| DIRECT_BANK cash | `account_cash_balances` | Derived ledger value; latest event date exposed |
| Retirement | `account_balance_snapshots` | Latest non-NULL snapshot on/before valuation date |

Do not substitute `account_security_holdings`, `current_security_holdings`,
`account_security_valuations` or historical functions without reconciling their
different semantics.

## 7. Important cautions

- `account_cash_balances` hard-codes account IDs 1 and 2 for wallet cash; this
  is a view implementation detail, not a generic funding-model abstraction.
- Historical wallet/bank functions use dated baselines plus movements. Phase 2
  uses latest observations and explicit data-quality reporting.
- `get_total_portfolio_valuation_as_of_date` has its own cash aggregation;
  changing the account function alone may not change consolidated valuation.
- `account_security_valuations` uses `security_quotes`; do not assume it uses
  daily `security_prices` or Phase 2 provider/currency checks.
- Summary views may coalesce missing aggregates to zero; do not use that alone
  to prove an observation exists.
- XIRR sign conventions and DIRECT_BANK treatment must be preserved.

## 8. Index inventory from supplied audit

| Table | Indexes |
|---|---|
| `account_balance_snapshots` | `account_balance_snapshots_pkey`; `idx_account_balance_snapshots_account`; `idx_account_balance_snapshots_date`; `uq_account_balance_snapshots` (account_id, balance_date) |
| `account_bank_balance_history` | `account_bank_balance_history_pk` (account_id, balance_date) |
| `account_cash_transactions` | `account_cash_transactions_pkey` |
| `account_securities` | `account_securities_pkey`; `uq_account_securities` (account_id, security_id) |
| `account_transfers` | `account_transfers_pkey`; `idx_account_transfers_date`; `idx_account_transfers_from_account`; `idx_account_transfers_to_account` |
| `account_wallet_cash` | `account_wallet_cash_pkey` |
| `account_wallet_cash_history` | `account_wallet_cash_history_pkey` (account_id, balance_date) |
| `accounts` | `accounts_pkey`; `uq_accounts_name` |
| `classifications` | `classifications_pkey`; `uq_classifications_name_parent` |
| `fx_rates` | `pk_fx_rates` (base_currency, quote_currency, rate_date) |
| `securities` | `securities_pkey` |
| `security_classifications` | `pk_security_classifications` (security_id, classification_id) |
| `security_dividends` | `security_dividends_pkey` |
| `security_prices` | `security_prices_pkey`; `uq_security_prices_date` (security_id, price_date) |
| `security_quotes` | `security_quotes_pkey` (security_id) |
| `security_transactions` | `security_transactions_pkey` |
| `xirr_ledger_entries` | `uq_xirr_ledger_entries_reference` (xirr_ledger_id, reference); `xirr_ledger_entries_pkey` |
| `xirr_ledger_sources` | `xirr_ledger_sources_pkey` |
| `xirr_ledgers` | `uq_xirr_ledgers_name`; `xirr_ledgers_pkey` |

This records observed indexes; it is not an index recommendation. Review
EXPLAIN plans, selectivity and write overhead before adding indexes.

## 9. Triggers, constraints and exact DDL

The supplied trigger query returned no public-schema trigger rows. Treat this
as an audit result, not a permanent guarantee. The supplied exports did not
include a full constraint catalogue or full table DDL. Use
`DATABASE_SCHEMA_REFERENCE.sql` (if present) or query live PostgreSQL before
changing columns, constraints or triggers. The function export is the audited
source for the 21 function signatures and bodies as of 12 December 2026.

## 10. Read-only audit queries

```sql
-- Functions and procedures
SELECT n.nspname, p.proname,
       pg_get_function_identity_arguments(p.oid) AS arguments,
       pg_get_function_result(p.oid) AS result,
       p.prokind, pg_get_functiondef(p.oid)
FROM pg_proc p
JOIN pg_namespace n ON n.oid = p.pronamespace
WHERE n.nspname = 'public' AND p.prokind IN ('f', 'p')
ORDER BY p.proname, p.oid;

-- Views
SELECT schemaname, viewname, definition
FROM pg_views WHERE schemaname = 'public' ORDER BY viewname;

-- Indexes
SELECT schemaname, tablename, indexname, indexdef
FROM pg_indexes WHERE schemaname = 'public' ORDER BY tablename, indexname;

-- Triggers
SELECT event_object_table, trigger_name, action_timing,
       event_manipulation, action_statement
FROM information_schema.triggers
WHERE trigger_schema = 'public'
ORDER BY event_object_table, trigger_name;
```

## 11. Database-change checklist

For every database change:
- Add/review the migration under `migrations/`.
- Record migration date, intent, objects and applied status in
  `DATABASE_CHANGELOG.md`.
- Update this reference with function signature, return type, dependencies,
  callers, semantics and test coverage.
- Refresh `DATABASE_SCHEMA_REFERENCE.sql` when deliberately capturing a new
  schema-only snapshot.
- Record tests and deployment state in `DEVELOPMENT_LOG.md`.
- Never claim a migration is applied or a service is deployed unless verified.

## Database Query Minimisation Rule

Before running a new database audit query or asking the user to execute one:

1. Search this reference for the required object or information.
2. Inspect relevant application code and existing SQL functions and views.
3. Reuse previously verified results where possible.
4. Query the database only when information is missing, ambiguous, or needs
   live verification.
5. Explain the reason for any necessary query.
6. Update this reference when the query reveals new reusable database facts.
