# Portfolio Tracker — Valuation and Return Design

**Last updated:** 8 December 2026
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

**Historical/as-of-date valuation is implemented. A separate latest/current valuation path is not yet implemented.**

The recommended next change is to add a separate current valuation query/API and make the current dashboard use it. Preserve the existing historical functions unchanged. Do not make historical functions silently select future snapshots or latest quotes.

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

### Solver and validation

The XIRR solver requires appropriate positive and negative dated flows and uses a numerical root-finding approach. Do not infer a valid XIRR merely from a displayed number; check the cash-flow list and terminal valuation. Classification-level XIRR should be tested separately when its cash-flow aggregation changes.

## 9. Current valuation — Phase 2 design

The current dashboard needs a separate latest-available valuation path.
Historical/as-of-date valuation must remain reproducible and must not be
weakened to accommodate current observations.

### 9.1 Separation of valuation paths

- Preserve the existing historical SQL functions and their date semantics.
- Add a separate current/latest valuation query and API.
- Proposed initial endpoint: `GET /api/dashboard/current`.
- Do not replace the existing dashboard endpoint until the new output has
  been compared and verified.
- The current path may combine observations with different timestamps;
  return those timestamps rather than implying a single common valuation time.

### 9.2 Current holdings

Use the latest calculated transaction sequence for each `account_security_id`
and its resulting `quantity_held`.

- Include positive, non-zero quantities.
- Exclude zero-quantity positions from current market value.
- Do not rely on `is_active` alone to determine whether a position has value.
- A non-zero quantity with `closed_on` populated should be flagged for
  investigation.
- `account_security_transaction_calculations` is a regular PostgreSQL view,
  not a materialized view.

These rules still need implementation tests for edge cases.

### 9.3 Security prices

Keep price source and freshness separate:

- `price_source`: `LIVE_QUOTE` or `DAILY_CLOSE`.
- `freshness_status`: `FRESH`, `STALE` or `MISSING`.

For listed shares and ETFs:

- Do not prefer a cached quote merely because a row exists.
- Use a quote only if its market timestamp is valid for the instrument's
  exchange/session and it satisfies the freshness policy.
- Otherwise use the latest eligible daily close.
- Automated security prices older than three calendar days are `STALE`.
- Do not compare a daily price date at midnight directly with an intraday
  quote timestamp without defining the exchange-local session-close rule.

For mutual funds, use the latest published NAV, not an intraday traded quote.
Apply the automated-price freshness policy to the NAV date.

Before writing the SQL, verify actual `instrument_type` values, exchange
conventions and quote timestamp semantics.

### 9.4 Manual wallet and bank balances

Wallet and bank balances are manually maintained observations, not daily
automated market prices.

- Use the latest valid saved balance observation.
- Do not mark a manual wallet or bank balance `STALE` solely because of age.
- Preserve the balance date and recorded/updated timestamp.
- A missing or NULL balance is not zero.
- Verify the application's wallet save path before deciding how to select
  between `account_wallet_cash` and `account_wallet_cash_history`.
- Bank selection must respect each account's balance structure.

SBI is a special case: its total is the sum of Global Market and Indian Market
allocations. Both allocations must be present. A NULL general `balance`
does not mean SBI has no balance, and one missing allocation must not silently
be replaced with zero.

### 9.5 Foreign exchange

- Same-currency conversion is 1.
- Use the latest available automated FX observation for cross-currency values.
- Automated FX older than three calendar days is `STALE`.
- Return the rate date, provider/source and freshness.
- Missing FX means the INR conversion is missing; never fabricate a rate or
  substitute zero.

### 9.6 Missing data and overall status

- Value components for which valid data exists.
- List holdings/components with missing prices or conversions.
- Mark the affected component `MISSING`.
- Mark the overall valuation `INCOMPLETE` if any required component is missing.
- Use `COMPLETE` only when all required components have valid values.
- Never present a partial sum as the complete portfolio value.

Manual wallet and bank balances do not receive an age-based stale status.
Their observation timestamps remain visible.

### 9.7 Account and net-worth boundaries

Preserve the existing account semantics:

- Zerodha and INDmoney are wallet-funded portfolio accounts.
- Paytm Money is direct-bank-funded; do not double-count its trade funding.
- NPS and EPS are `BALANCE_ONLY` retirement assets. Include them in Net Worth,
  not security portfolio valuation.
- Kotak and SBI bank balances contribute to Portfolio Value and Net Worth.
- SBI remains excluded from Emergency Fund.
- Emergency Fund remains Kotak Bank plus Debt-classified investments.
- Internal account transfers cancel at consolidated portfolio level.

Retirement snapshot selection and freshness require separate inspection.
Do not assume the manual wallet/bank policy automatically applies to NPS/EPS.

### 9.8 Proposed current API response

The proposed current endpoint should expose:

- Calculation timestamp.
- Overall `COMPLETE` or `INCOMPLETE` status.
- Per-account and per-security values.
- Native currency and INR value where conversion is available.
- Price/balance source and observation timestamp.
- Automated-price and FX freshness.
- Missing holdings, missing rates and data-quality warnings.
- Portfolio value, bank balance, retirement balance and net worth, while
  preserving existing account-role and Emergency Fund boundaries.

This is a design proposal. No current valuation endpoint, query or dashboard
switch has been implemented as part of Phase 2.

### 9.9 Remaining verification before implementation

1. Inspect actual security instrument types and exchange values.
2. Verify quote timestamps and exchange-local session rules.
3. Verify wallet current/history save consistency and selection rules.
4. Verify bank latest-valid-snapshot handling, including incomplete snapshots.
5. Inspect retirement balance storage and snapshot semantics.
6. Inspect current dashboard SQL and API response shape.
7. Design tests for missing prices, stale prices, missing FX, incomplete SBI
   allocations, zero holdings and non-zero holdings marked closed.

## 10. Real-time market data — future design

The database has:
- security_prices for historical daily prices.
- security_quotes for a latest quote cache.

The current dashboard valuation still uses the historical daily-price path. A streaming market-data provider and a 60-second dashboard refresh have not yet been implemented.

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

The current valuation SQL and API remain unimplemented. Existing
historical/as-of-date functions must retain their reproducible behaviour.
