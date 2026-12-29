# Portfolio Tracker — Valuation and Return Design

**Last updated:** 12 December 2026
**Primary implementation:** PostgreSQL valuation/XIRR functions plus dashboard_metrics.py

This document explains how quantities, prices, account cash, transfers, bank snapshots, currency conversion, dashboard values and XIRR fit together. The distinction between historical as-of-date valuation and a true current/latest valuation is especially important.

---

## 1. Two different questions: historical value and current value

A portfolio system must answer two different questions:

### Historical / as-of-date question

> What was the portfolio worth on date D, using only data that was valid on or before D?

This calculation must be reproducible. A quote, wallet snapshot or bank snapshot recorded after D must not leak backwards into the result.

### Current / latest-available question

> What is the portfolio worth using the latest available bank balances, wallet balances, security quotes and FX rates right now?

The current path may combine values with different data timestamps:
- Bank balance saved by the user.
- Broker wallet balance last saved by the user.
- Latest available traded quote for listed securities.
- Latest published NAV for a mutual fund.
- Latest available USD/INR rate.

The current result should therefore carry per-source freshness information. It should not imply that all assets were priced at the same instant.

### Current implementation status

**Historical/as-of-date valuation and a separate latest/current valuation path are implemented.** The current path is exposed by `GET /api/dashboard/current`, built in `current_valuation.py`, and reads persisted observations without polling providers or writing snapshots. The existing `GET /api/dashboard` route and historical SQL functions remain unchanged. The frontend has not yet been switched to the current endpoint. Preserve historical functions unchanged; never let future snapshots or quotes leak into an as-of-date result.

## 2. Security holdings and market value

Security holdings are derived from the security transaction history attached to an account-security association.

The historical process is conceptually:

1. Identify the account_security association.
2. Calculate quantity held as of the valuation date using transaction and corporate-action history.
3. Obtain the applicable security price on or before the valuation date.
4. Multiply quantity by price.
5. Convert into the account base currency or INR as required.

The principal helpers include:

- public.get_security_holding_as_of_date(account_security_id, valuation_date)
- public.get_security_price_as_of_date(security_id, valuation_date)
- public.convert_currency_amount_as_of_date(amount, from_currency, to_currency, valuation_date)

The account-level function:

- public.get_account_valuation_as_of_date(account_id, valuation_date)

returns account identity, valuation date, securities value, cash balance, total value and currency.

The consolidated function:

- public.get_total_portfolio_valuation_as_of_date(valuation_date)

returns securities value, cash balance, total value and currency, with consolidated values in INR.

The account and total-portfolio functions calculate cash separately. Both must be kept consistent when adding a new account cash source. Updating only the account function is insufficient because the total-portfolio function has its own cash aggregation logic.

## 3. Historical account cash rules

Account cash is not one universal calculation. It depends on account type and funding model.

### 3.1 Wallet brokers: Zerodha and INDmoney

For current configured accounts:
- Zerodha (ID 1): WALLET, INR.
- INDmoney (ID 2): WALLET, USD.

The historical valuation path calls:

- public.get_account_wallet_cash_as_of_date(account_id, valuation_date)

This returns the latest wallet history row whose balance_date is on or before the requested date.

If a qualifying wallet snapshot exists, it is used as the balance baseline. If no snapshot exists, the valuation function falls back to the account cash transaction and account transfer ledger.

Wallet balances are user-entered balance observations. Saving a wallet balance also writes/updates a dated history record. A wallet snapshot is not a contribution and must not be inserted as an XIRR cash flow.

### 3.2 Direct-bank-funded broker: Paytm Money

Paytm Money is configured as DIRECT_BANK. Its securities are held in the Paytm account, but purchases/redemptions are funded directly from the bank rather than through a broker cash wallet.

Consequences:
- The account-cash transaction UI/API excludes Paytm Money.
- Paytm security BUY and SELL records are included as external investment flows for account XIRR and total portfolio XIRR.
- Dashboard invested-capital and daily external-flow logic also accounts for direct-bank BUY/SELL settlement amounts.
- Do not also record the same Paytm trade as a broker wallet deposit/withdrawal. That would double-count funding.

### 3.3 Bank accounts: Kotak and SBI

Bank accounts are PORTFOLIO accounts and their balances contribute to portfolio value and net worth.

The helper:

- public.get_account_bank_balance_as_of_date(account_id, valuation_date)

uses the latest snapshot on or before the valuation date. The snapshot provides the baseline; only movements after the snapshot date and on/before the valuation date are applied.

For a bank with no snapshot as of the requested date, the helper starts from zero and derives the balance from the entire applicable transaction/transfer ledger.

Bank snapshots:
- Kotak: one total balance.
- SBI: global-market allocation plus Indian-market allocation.
- Saving a same-day balance updates the same account/date record.
- The snapshot is an observation, not a DEPOSIT, WITHDRAWAL or XIRR contribution.

The application API uses Asia/Kolkata to determine the snapshot date.

### 3.4 Other portfolio accounts

For other accounts that are not wallet-history or bank-snapshot accounts, the account valuation cash branch uses the relevant account cash transactions and transfers up to the valuation date. Inspect the live SQL before changing these branches.

## 4. Snapshot semantics and avoiding double counting

A snapshot represents the balance as observed for its balance_date. The current helper applies only ledger events with a date strictly greater than that snapshot date.

Example:

| Date | Event | Amount | Balance |
|---|---|---:|---:|
| 12 Nov | Deposit | ₹1,50,000 | ₹1,50,000 |
| 24 Nov | Withdrawal | -₹25,000 | ₹1,25,000 |
| 3 Dec | Deposit | +₹20,000 | ₹1,45,000 |
| 6 Dec | User records current bank balance | Snapshot ₹1,50,000 | ₹1,50,000 |

For a valuation on 4 December, the 6 December snapshot is in the future and must be ignored. The ledger-derived balance is ₹1,45,000.

For a valuation on 6 December, the snapshot supplies ₹1,50,000. Transactions dated 6 December are considered included in the snapshot (the helper only adds transactions with transaction_date greater than balance_date).

If a later transaction occurs on 7 December, a 7 December valuation uses the 6 December snapshot plus that 7 December movement.

This logic prevents the old ledger history from being added a second time on top of the saved balance.

### Example: SBI

The user's saved 6 December allocations were:

- Global Market: ₹10,000.
- Indian Market: ₹1,00,000.
- Total SBI: ₹1,10,000.

A historical 4 December valuation correctly ignores this later snapshot. The previously observed 4 December ledger balance was ₹95,000.

## 5. Total portfolio valuation

The consolidated function returns:

- securities_value.
- cash_balance.
- total_value.
- currency (INR).

Conceptually:

~~~text
Total Portfolio Value
    = INR value of all eligible security holdings
    + INR value of cash for all active PORTFOLIO accounts
~~~

Securities are converted using the historical FX rate appropriate to the valuation date. Account cash is first calculated in the account's base currency and then converted to INR for the consolidated total.

The total-portfolio SQL has independent logic for:
- Wallet brokers.
- Bank accounts.
- Other portfolio cash accounts.
- Securities holdings.

It does not simply sum all account function outputs. This is why both account-level and consolidated functions were explicitly updated when wallet and bank history were introduced.

## 6. Currency conversion

Consolidated portfolio reporting is in INR.

- Zerodha wallet: INR.
- INDmoney wallet and its US securities: USD.
- Paytm Money securities: INR.
- Kotak and SBI: INR.

Historical valuation uses:

- public.get_fx_rate_as_of_date(base_currency, quote_currency, valuation_date)
- public.convert_currency_amount_as_of_date(amount, from_currency, to_currency, valuation_date)

The FX lookup uses an applicable direct rate or reciprocal reverse rate as implemented in the database function. Same-currency conversion is 1. Missing FX data should be handled as a data-quality error or explicitly surfaced condition, not replaced with an arbitrary rate.

A future current valuation path needs a separate latest-rate lookup. It must not change historical conversion behaviour.

## 7. Dashboard metrics

The dashboard metrics are assembled in dashboard_metrics.py.

Important query/calculation components include:
- INVESTED_CAPITAL_SQL.
- PORTFOLIO_EXTERNAL_FLOWS_SQL.
- ACCOUNT_DAILY_FLOWS_SQL.
- BANK_VALUE_SQL.
- KOTAK_BANK_VALUE_SQL.
- DEBT_CLASSIFICATION_SQL.
- Retirement balance SQL.
- Historical portfolio valuation and XIRR lookups.

### Current definitions

| Metric | Meaning |
|---|---|
| Portfolio Value | Current implementation's consolidated portfolio valuation result for its valuation date |
| Invested Capital | Contributions/external investment flows calculated up to the valuation date, including DIRECT_BANK security trade treatment |
| Portfolio Return | Portfolio value minus invested capital |
| Portfolio Return % | Portfolio return divided by invested capital, according to dashboard helper logic |
| Bank Balance | Sum of eligible active PORTFOLIO bank-account valuations; includes Kotak and SBI |
| Debt Investments | Current valuation of securities classified as Debt |
| Emergency Fund | Kotak Bank value plus Debt investments; SBI excluded |
| Retirement Balance | NPS + EPS balance-only values |
| Net Worth | Portfolio value plus retirement/balance-only assets as assembled by dashboard logic |
| Daily Change | Current-versus-previous valuation comparison adjusted for external flows according to the dashboard SQL |

The Emergency Fund rule is intentional:
- Kotak money is treated as emergency/liquid reserve.
- SBI money is earmarked for Indian/global market opportunities, so it is excluded from Emergency Fund.
- SBI remains part of total bank balance, Portfolio Value and Net Worth.

The Kotak-only query currently identifies the eligible account by its name, Kotak Bank. If there will be several eligible bank accounts in future, replace the hard-coded name policy with an explicit account configuration field and migration.

## 8. Historical XIRR design

XIRR is based on dated external cash flows and a terminal valuation.

The system has three levels:
- Security XIRR: one account-security association/security position.
- Account XIRR: an account's external cash flows and terminal account value.
- Total portfolio XIRR: external cash flows for all relevant portfolio accounts and terminal total portfolio value.

The function families include:
- get_security_xirr_cash_flows_as_of_date(...)
- get_account_xirr_cash_flows_as_of_date(...)
- get_total_portfolio_xirr_cash_flows_as_of_date(...)
- XIRR solver functions.

### Investor cash-flow sign convention

For the investor's portfolio:
- BUY/investment/contribution: negative.
- SELL/redemption/withdrawal: positive.
- DIVIDEND income: positive at the account/portfolio level.
- Terminal valuation: positive.

### Wallet-funded brokers

For Zerodha and INDmoney, cash ledger contributions/withdrawals provide external account/portfolio flows. Security BUY/SELL activity is not separately treated as an external contribution at the total portfolio level, because it uses funds already inside the broker wallet. Including both wallet funding and every security purchase would double-count capital.

### Direct-bank-funded broker

For Paytm Money:
- BUY settlement amount is a negative external investment flow.
- SELL settlement amount is a positive external flow.
- The same trade must not also be represented as Paytm wallet cash activity.

### Bank and balance snapshots

Bank account deposits and withdrawals remain ledger cash flows. A bank balance snapshot itself is not an XIRR cash flow. The snapshot changes the terminal/current balance, not the dated contribution history.

### Security XIRR and dividends

Security-level XIRR is based on the security's BUY/SELL settlement flows and terminal security value. Dividend income is not included in security XIRR under the user's selected design. Dividends are accounted for at cash/account and total-portfolio levels according to the cash ledger.

### Linked demerger treatment

A demerger transfers cost basis between securities without introducing
external investor cash. The grouped demerger action creates two
security-only synthetic investment flows dated on the action's ledger date:

- Parent security: positive flow equal to the cost basis allocated away.
- Resulting security: matching negative flow equal to the cost basis
  received.

The opposite signs reflect the security-level perspective: the parent
position releases cost basis while the resulting position inherits it.
These generated flows are used only in security-level XIRR. They must not
be included in account, classification or total-portfolio XIRR, where
including them would incorrectly create external contributions or
withdrawals.

The official entitlement ratio is stored separately from the optional
actual resulting quantity. When the override is NULL, the resulting
quantity is derived from the announced ratio. When supplied, it represents
the actual credited quantity (for example, whole shares after excluding a
fractional entitlement); the cost allocation still uses the official
company-disclosed percentage.

Production verification on 28 December 2026 confirmed two generated
security-level flows for the ITC demerger: +INR 4,053.29 for ITC and
-INR 4,053.29 for ITC Hotels. The account-level and total-portfolio
cash-flow functions returned zero rows with demerger references. This
checks the cash-flow boundary; it does not assert that the numerical
account or portfolio XIRR values were recalculated and compared before
and after the action.

### ESOP grant treatment

An ESOP grant adds shares to the holding without adding acquisition cost.
The grant quantity is included in the historical holding calculation, and
the resulting shares are valued using the applicable security price just
like other held shares:

- Account valuation includes the grant shares in securities value.
- Classification valuation includes them under the security's active leaf
  classification.
- Total-portfolio valuation includes them in consolidated securities value.
- The grant does not create a cash contribution or withdrawal.

The selected individual-security XIRR treatment is intentionally different.
If an account-security has an ESOP grant dated on or before the requested
valuation date, the individual security XIRR flow generator excludes that
account-security's XIRR flows as a whole. It does not attempt to calculate
a purchase-based return using a zero-cost grant as an investor cash flow.
This exclusion does not remove the holding from account, classification
or total-portfolio valuation, nor does it remove the aggregate account or
portfolio terminal valuation.

This is a deliberate boundary for the current implementation, not a
general ESOP tax or employee-return calculation.

### Solver and validation

The XIRR solver requires appropriate positive and negative dated flows and uses a numerical root-finding approach. Do not infer a valid XIRR merely from a displayed number; check the cash-flow list and terminal valuation. Classification-level XIRR should be tested separately when its cash-flow aggregation changes.

## 9. Current valuation — Phase 2 implementation

The current dashboard has a separate latest-available valuation path.
Historical/as-of-date valuation remains reproducible and unchanged.

### 9.1 Separation of paths

- Historical path: existing SQL functions and `GET /api/dashboard`.
- Current path: `GET /api/dashboard/current`, implemented in
  `current_valuation.py` and called from `app.py`.
- Current valuation reads persisted observations only; it does not poll
  providers or write data.
- Existing dashboard/frontend has not been switched.
- Component timestamps may differ. The response exposes dates/timestamps.
- XIRR, historical daily change and historical performance are outside this
  first current-valuation increment.

### 9.2 Current holdings

The builder selects the latest calculated transaction row per
`account_security_id` from `account_security_transaction_calculations`, using
descending `transaction_sequence`. Positive quantities are valued; zero or
negative quantities are excluded. `is_active` alone does not determine value.
A non-zero holding with `closed_on` populated is retained and flagged
`NONZERO_HOLDING_WITH_CLOSED_DATE`. The calculation object is a regular view,
not a materialized view.

### 9.3 Security price selection

- Daily observations and mutual-fund NAVs come from `security_prices`.
- Quote cache is considered only for NSE-exchange, non-mutual-fund securities
  with `provider = 'NSE'`, matching currency and a non-future quote timestamp.
- Price currency must match the security currency.
- Price must be finite and strictly positive.
- Newer eligible observation date wins; quote wins a same-date tie.
- Invalid/mismatched quote does not displace a valid daily price.
- Invalid/mismatched daily observation is rejected.
- Warnings include `DAILY_PRICE_CURRENCY_MISMATCH`,
  `QUOTE_CURRENCY_MISMATCH`, `INVALID_DAILY_PRICE` and `INVALID_QUOTE_PRICE`.
- `price_source` is `LIVE_QUOTE` or `DAILY_CLOSE`.
- `freshness_status` is `FRESH`, `STALE` or `MISSING`.
- Three calendar days is the automated price freshness threshold. Stale
  last-known values remain visible but overall status becomes incomplete.
- Legacy quote rows with NULL provider and non-NSE provider rows are not
  eligible as live quotes in this implementation.

### 9.4 Wallet, direct-bank and bank balances

- Zerodha and INDmoney use current `account_wallet_cash` observations.
- Paytm Money (`DIRECT_BANK`) uses `account_cash_balances` as derived ledger
  cash; latest transaction/transfer event date is exposed.
- Do not add Paytm security BUY/SELL funding again as broker wallet cash.
- Bank accounts use latest valid `account_bank_balance_history` row.
- A valid row has either a non-NULL single `balance`, or both split allocation
  fields populated.
- SBI requires both Global Market and Indian Market allocations.
- Newer incomplete bank row: retain latest older valid row, expose
  `NEWER_INCOMPLETE_BANK_SNAPSHOT`, and mark overall valuation `INCOMPLETE`.
- Missing valid bank balance is missing, not zero.
- Manual wallet/bank balances have no age-based stale threshold; dates and
  timestamps remain visible.

### 9.5 Retirement

`BALANCE_ONLY` accounts (currently NPS/EPS) use the latest non-NULL
`account_balance_snapshots` row on or before valuation date, ordered by
`balance_date DESC, created_at DESC`. No age-based stale threshold is applied.
Retirement contributes to net worth, not portfolio value. Missing balance or
required FX is reported.

### 9.6 FX

- Consolidated currency is INR; INR identity rate is 1.
- Latest direct rate is preferred; otherwise the inverse rate is inverted.
- Only rates dated on/before valuation date are eligible.
- FX older than three calendar days is stale.
- Rate, date, provider and status are exposed.
- Missing FX means no INR conversion, not zero.
- Missing security price does not generate an additional false FX-missing
  component because no native value exists to convert.

### 9.7 Missing data and overall status

Available components continue to be valued. Missing prices, balances or FX
are listed in `data_quality.missing_components`; stale security prices/FX are
listed in `stale_components`. Stale values may contribute to the total but
make the result incomplete. A newer incomplete bank snapshot also makes the
result incomplete. `COMPLETE` is used only when there are no missing or stale
components and no newer incomplete bank snapshot warning. A partial sum is
never labelled complete.

### 9.8 Account and net-worth boundaries

| Account | ID | Role/funding | Current treatment |
|---|---:|---|---|
| Zerodha | 1 | PORTFOLIO/WALLET | Securities + wallet cash |
| INDmoney | 2 | PORTFOLIO/WALLET | Securities + USD wallet cash converted to INR |
| Paytm Money | 3 | PORTFOLIO/DIRECT_BANK | Securities + derived ledger cash |
| NPS | 5 | BALANCE_ONLY | Retirement only |
| EPS | 6 | BALANCE_ONLY | Retirement only |
| Kotak Bank | 8 | PORTFOLIO/BANK | Bank balance in portfolio/net worth |
| SBI Bank | 9 | PORTFOLIO/BANK | Both allocations; portfolio/net worth, not Emergency Fund |

Portfolio value is securities plus cash/bank values for active PORTFOLIO
accounts. Net worth is portfolio value plus retirement. Emergency Fund remains
Kotak Bank plus Debt-classified investments; SBI remains excluded. Internal
transfers must not be double-counted as external capital.

### 9.9 API and implementation boundary

`GET /api/dashboard/current` returns valuation date/generated timestamp,
overall status, portfolio/retirement/net-worth totals, per-account cash,
per-security holdings/prices, retirement snapshots and data-quality lists.
Source, provider, observation date/time, currency, freshness, FX and warnings
are exposed where relevant.

This is a read-only latest-observation snapshot, not a live feed. Provider
polling, 60-second refresh, SSE/WebSocket and visibility-aware browser refresh
are future work requiring separate design/approval.

### 9.10 Verification — 12 December 2026

The current valuation module and tests compiled. The full Python unittest
suite passed: **191 tests** after invalid-price validation, correction of
false missing-FX reporting when price is absent, and overall incomplete status
for newer incomplete bank snapshots. No Phase 2 migration or DB write was
required. No service restart, deployment, commit, push or frontend switch is
recorded by this checkpoint.

## 10. Real-time market data — future design

The database has:
- security_prices for historical daily prices.
- security_quotes for a latest quote cache.

The current valuation endpoint can select eligible persisted quote-cache observations, but it does not initiate provider polling. A streaming market-data provider and a 60-second browser refresh have not yet been implemented.

### Phase 1 — latest quote-cache integrity

The quote-integrity changes are committed and pushed in GitHub commit
`508a0f8` (`Protect latest quote cache integrity`). They protect the existing
`security_quotes` latest-quote cache; they do not implement a live quote feed
or current dashboard valuation.

The storage upsert now applies this timestamp condition:

~~~sql
WHERE EXCLUDED.quote_time > security_quotes.quote_time
~~~

Consequences:

- A quote is inserted when no quote exists for that security.
- An incoming quote updates the stored quote only when its market timestamp
  is strictly newer.
- An equal or older timestamp does not overwrite the stored quote.
- `save_quote()` returns `True` when PostgreSQL inserts or updates a row,
  and `False` when the timestamp guard rejects the incoming quote.
- The service reports a rejected quote as `no_data`, with zero records written.
- Historical `security_prices` rows are not modified by quote refreshes.

For Zerodha SGB instruments, an NSE quote failure is reported as a failure
without attempting a Yahoo Finance quote fallback. The existing historical
price-fetch path has not been changed by this Phase 1 restriction.

Verification for committed Phase 1:
- Full Python unittest suite: 162 tests passed.
- Storage tests cover newer, older and equal quote timestamps.
- Service tests cover SGB fallback prevention and stale-quote reporting.
- No database schema migration was required for this change.

The changes are committed and pushed. Deployment/restart status has not
been verified. No database migration was required. This section does not
mean that the current valuation endpoint, shared polling worker, viewer
leases, SSE endpoint or browser refresh has been implemented.

Candidate provider directions discussed (not selected or integrated):
- Zerodha Kite Connect for Indian listed shares and ETFs.
- A market-data provider such as Twelve Data for US-listed holdings (MSFT and VOO).
- Official/latest published NAV data for mutual funds; NAV is not a minute-by-minute traded price.
- A latest USD/INR rate source for INR consolidation.

Recommended separation:
1. Backend provider integration and instrument mapping.
2. Validate quote payloads and preserve provider timestamps.
3. Upsert latest values into security_quotes.
4. Keep security_prices as historical daily records; never overwrite historical closes with minute quotes.
5. Build a current valuation endpoint using latest quotes.
6. Browser requests updated valuation approximately every 60 seconds while visible; pause while hidden.
7. Display quote timestamps, stale state, provider/source and market-closed/previous-close status.
8. Retain the last valid quote if a provider fails; never substitute zero for a missing quote.

A one-minute browser refresh is not the same as a one-minute exchange feed. Show the actual data timestamp.

## 11. Valuation invariants to preserve

Before accepting a valuation change, verify:

1. A historical date never uses a snapshot or quote from a later date.
2. A snapshot is not counted as a deposit or withdrawal.
3. A post-snapshot transaction is applied exactly once.
4. A same-day bank snapshot includes same-day movements observed before saving; the helper does not re-add same-date ledger rows.
5. An internal account transfer cancels at consolidated portfolio level.
6. Direct-bank security BUY/SELL cash flows are counted once.
7. Wallet-funded security trades do not duplicate wallet funding flows.
8. USD-denominated values use the correct dated FX rate in historical views.
9. SBI contributes to total bank balance, Portfolio Value and Net Worth, but not Emergency Fund.
10. Debt-classified investments contribute to the Emergency Fund according to the current policy.
11. Balance-only retirement accounts contribute to Net Worth but not security portfolio XIRR.
12. Missing prices/rates are not silently converted to zero or a fabricated value.

## 12. Useful verification queries

Historical bank value:

~~~sql
SELECT *
FROM public.get_account_bank_balance_as_of_date(8, DATE '2026-12-04');

SELECT *
FROM public.get_account_bank_balance_as_of_date(9, DATE '2026-12-04');
~~~

Latest saved bank snapshots:

~~~sql
SELECT DISTINCT ON (h.account_id)
    h.account_id,
    a.name,
    h.balance,
    h.global_market_balance,
    h.indian_market_balance,
    COALESCE(h.balance, h.global_market_balance + h.indian_market_balance)
        AS total_balance,
    h.balance_date,
    h.recorded_at
FROM public.account_bank_balance_history AS h
JOIN public.accounts AS a ON a.id = h.account_id
ORDER BY h.account_id, h.balance_date DESC, h.recorded_at DESC;
~~~

Historical account valuation:

~~~sql
SELECT *
FROM public.get_account_valuation_as_of_date(8, DATE '2026-12-04');

SELECT *
FROM public.get_account_valuation_as_of_date(9, DATE '2026-12-04');
~~~

Historical consolidated valuation:

~~~sql
SELECT *
FROM public.get_total_portfolio_valuation_as_of_date(DATE '2026-12-04');
~~~

Before using these examples for a later date, replace the date deliberately and verify that price/FX data exists for that date.

## 13. Quote provider provenance and current-price interpretation

The latest quote cache now stores the actual provider that supplied each
accepted observation in `security_quotes.provider`.

Supported values are:

- `NSE`
- `Yahoo Finance`
- `MFapi`
- `NULL` for legacy or unknown provenance

Provider provenance and freshness are different concepts.

A provider label identifies where the observation came from; it does not
by itself prove that the observation is live, current or suitable for a
particular valuation calculation.

Examples:

- An NSE observation may be an intraday exchange quote.
- A Yahoo Finance observation may be delayed or daily-derived, depending
  on the instrument and provider response.
- An MFapi observation is a published mutual-fund NAV, not an intraday
  traded quote.

The current valuation engine must therefore consider at least:

1. Instrument type.
2. Provider provenance.
3. Observation timestamp.
4. Exchange-local trading session and close time.
5. Whether a newer valid daily close or NAV exists.
6. The existing three-calendar-day freshness policy for automated prices.

Do not prefer a cached quote merely because it exists. Do not infer
provider provenance for legacy NULL rows.

The provider-provenance migration and live persistence verification are
recorded in `DATABASE_CHANGELOG.md` and `DEVELOPMENT_LOG.md`.

The current valuation builder and API are implemented as described in Section 9. They are a read-only latest-observation snapshot, not a live feed. Existing historical/as-of-date functions must retain their reproducible behaviour.

## 10. Live XIRR and daily performance — 22 December 2026

The current dashboard now combines the separate latest/current valuation
path with live performance metrics. This extends the earlier Phase 2
implementation; it does not replace historical as-of-date valuation.

### Live XIRR

- `migrations/20261222_add_live_xirr_solver.sql` adds the reusable
  `public.calculate_xirr_from_cash_flows(date[], numeric[])` solver.
- The migration was applied to the development database and verified.
  A one-year cash flow of -100 followed by +110 returned 10%.
- `live_performance.py` calculates current XIRR for the portfolio, accounts
  and securities using the relevant historical cash-flow generators and
  current terminal valuations.
- The existing terminal valuation row is not counted twice: the live
  calculation uses the historical cash flows and supplies the current
  terminal value.
- Historical XIRR functions were not changed by the live-XIRR migration.

### Live daily performance

`live_daily_metrics.py` calculates daily changes against the previous
market-date valuation, accounting for applicable external flows. The
current response includes portfolio, account and security daily metrics,
as well as retirement and net-worth daily changes.

The account daily changes were reconciled to the portfolio daily change
during development verification. Balance-only retirement accounts are
included in net-worth reporting, not portfolio value.

### API and frontend integration

`GET /api/dashboard/current` now returns current valuation together with
live XIRR and daily performance fields. `current_valuation.py` assembles
the response; `live_performance.py` and `live_daily_metrics.py` supply
the performance calculations.

The historical `GET /api/dashboard` endpoint remains a separate path.
The frontend renders its historical dashboard first, then schedules the
live quote-refresh workflow after an 8-second initial delay. The intended
polling interval is 65 seconds. Refresh timers are paused while the
browser tab is hidden and resume after a short delay when visible again.

The quote-refresh endpoint has a 60-second server-side cooldown:
HTTP 200 means the batch completed, HTTP 202 means another batch holds
the lock, and HTTP 429 means the cooldown is active. A 429 cooldown
response is not by itself evidence of a provider failure.

### Verification

- Full Python unittest suite at commit `982608b`: 232 tests passed.
- `GET /api/dashboard/current` returned HTTP 200 with status `COMPLETE`.
- Portfolio, account and security XIRR and daily-change fields were
  visually checked in the dashboard.
- The live-XIRR SQL solver was smoke-tested in PostgreSQL.

### Historical XIRR performance investigation

Profiling of `GET /api/dashboard` measured approximately 2.74 seconds
for the endpoint in the development environment. The account-summary
and classification-summary SQL plans took approximately 948 ms and
827 ms respectively. The plans indicated that historical XIRR calculations
and repeated cash-flow generation were major contributors.

The historical XIRR optimization migration
`migrations/20261222_optimize_historical_xirr.sql` changes the account
and classification XIRR wrappers to generate their cash-flow arrays
once and call the shared solver. It also preserves the earliest
non-NULL cash-flow date as the base date.

The migration was applied to the development database. PostgreSQL
function-definition inspection confirmed that both historical wrappers
use the shared solver. Exact-result comparisons against the original
functions matched for all tested account and classification cases,
including matching NULL results. Five post-migration GET /api/dashboard requests returned HTTP 200
and averaged 1.413 seconds, compared with the earlier observed baseline
of approximately 2.74 seconds (an observed improvement of approximately
48.4%). This is an observed before/after comparison in the development
environment, not a controlled benchmark.
