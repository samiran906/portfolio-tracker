# Portfolio Data Migration and Reconciliation

Status date: 27 December 2026

This document records the portfolio data migration work completed after
commit `789d9c6` (`Standardize ten-year market data history`).

## 1. Paytm Money

### Mutual fund securities
- Created 19 active mutual fund securities for the Paytm Money account.
- Fully exited schemes were excluded.
- Partially redeemed schemes retain both purchase and redemption history.
- Scheme codes and Growth ISIN mappings were validated against MFapi.
- All 19 securities received NAV history successfully.

### Transactions
- Imported 292 transactions:
  - 278 purchases: INR 24,28,250.00
  - 14 redemptions: INR 94,606.13
- Net active-fund investment: INR 23,33,643.87.
- Ending units were validated for all 19 schemes.
- Individual security commissions were intentionally excluded.

### Valuation and performance snapshot
As of 24 December 2026:
- Market value: approximately INR 26,90,584.
- Cost basis: approximately INR 23,36,500.
- Unrealized gain: approximately INR 3,54,084.
- Simple return: approximately 15.15%.
- Account XIRR: approximately 10.23%.

Simple return and XIRR are different measures and should not be conflated.

## 2. Zerodha

### Securities and market history
- Created 45 securities from the current holdings statement.
- All 45 securities received market price history.
- The current holdings statement was used as the source for the active
  holdings list.
- Ten fully exited securities were deliberately excluded from the import.

### Account funding
Imported 93 account transactions:
- 92 deposits totalling INR 13,55,516.
- One withdrawal of INR 23,957.
- Net funding: INR 13,31,559.

The original 93-entry funding list was selected as the source of truth.
A separate cleaned bank ledger was not used because it included dividends
and other entries that did not reconcile cleanly to account funding.

### Exchange transactions
- Imported 483 transactions in Phase 1.
- This included 475 exchange executions, six sells, and two SGB
  subscription transactions.
- The trade exports contained a duplicate trade ID; the duplicate was
  excluded during preparation.
- Ten fully exited securities were excluded from the active portfolio
  import.

### Corporate actions
The following corporate actions were imported and reconciled:
- ASTRAL: 1:3 bonus.
- BAJFINANCE: 2:1 split followed by 1:4 bonus.
- GARFIBRES: 4:1 bonus.
- LALPATHLAB: 1:1 bonus.
- MOLDTKPAC: 1:1 bonus.
- NESTLEIND: 10:1 split followed by 1:1 bonus.
- PIDILITIND: 1:1 bonus.
- TRENT: 1:2 bonus; four whole shares were recorded. The fractional
  entitlement and cash-in-lieu were excluded.
- GMMPFAUDLR: 2:1 bonus.

Final quantities were reconciled for the imported corporate-action
securities, including TRENT and GMMPFAUDLR.

## 3. Transaction price precision migration

Migration:
`migrations/20261224_increase_security_transaction_price_precision.sql`

The `security_transactions.price` column was changed from
`NUMERIC(20,2)` to `NUMERIC(20,8)` to retain NAV and transaction price
precision.

The migration initially encountered dependent database views. The
migration was subsequently completed by dropping and recreating the
13 dependent views, restoring their ownership and grants, and committing
the migration without using CASCADE.

The resulting column definition was verified as:
- Type: numeric
- Precision: 20
- Scale: 8

## 4. Special holdings and pending backend work

### ITC Hotels demerger
ITC Hotels shares were received through the ITC demerger. The entitlement
and cost allocation were reconciled from the supplied holdings and
transaction information. Fractional cash-in-lieu was not included because
the amount was unavailable.

### KWIL demerger
KWIL shares were received through the HUL demerger. The share entitlement
and 1.91% cost allocation were reconciled against the supplied figures.

### KPITTECH ESOP
Five shares are held through an ESOP acquisition. The acquisition date
and cost details are unavailable. The agreed portfolio treatment is to
record the holding without an external cash outflow and label its
individual XIRR as ESOP. Its market value remains part of portfolio
valuation and portfolio-level performance.

### Required future enhancement
The backend currently supports BUY, SELL, BONUS and SPLIT transactions,
but not a linked demerger transaction.

A generalized demerger implementation is still pending. It should
atomically:
- Reduce the parent security's cost basis by the allocated amount.
- Create the child security's allotted quantity and transferred cost basis.
- Preserve the parent and child quantities correctly.
- Record the entitlement ratio, relevant dates, allocation percentage,
  and fractional-share/cash-in-lieu details where available.
- Avoid treating either side of the demerger as an external XIRR cash flow.

The demerger feature should support both ITC to ITC Hotels and HUL to KWIL.

## 5. Import and operational notes

- The Paytm Money and Zerodha import scripts were one-off migration
  utilities and are not retained in the working tree.
- Raw broker CSV exports and temporary SQL view-export files were removed
  from the working tree after successful imports and migration.
- The database reset scripts were intentionally left untouched.
- The migration SQL is retained under `migrations/` as a permanent
  schema-change record.
- No database reset, application restart, or new data import is part of
  this documentation checkpoint.

## 6. Next planned work

1. Implement generalized linked demerger support in the backend and
   transaction calculation views.
2. Import and reconcile the ITC Hotels and KWIL demerger entries.
3. Implement the agreed KPITTECH ESOP treatment.
4. Reconcile overall portfolio valuation and performance after these
   remaining holdings are represented correctly.
