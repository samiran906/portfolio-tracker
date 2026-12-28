# Portfolio Data Migration and Reconciliation

Status date: 28 December 2026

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

## 4. Demerger implementation and reconciliation

Generalized linked demerger support is implemented and production-validated.
The feature records one grouped corporate-action event backed by two linked
security transaction legs.

### HUL to KWIL

- Allotment/ledger date: 12 December 2025.
- Effective date: 1 December 2025.
- Record date: 5 December 2025.
- Official entitlement: 1 KWIL share for every 1 HUL share.
- Official cost allocation to KWIL: 1.91%.
- Actual resulting quantity: 20 KWIL shares.
- Cost transferred from HUL: INR 909.06.
- HUL retained cost basis at the demerger: INR 46,685.94.
- The two linked legs are transaction IDs 1297 and 1298.
- After subsequent HUL purchases, the combined current HUL/KWIL cost basis was INR 58,020.00.

The ledger date uses the confirmed allotment date. The action notes retain
the effective and record dates.

### ITC to ITC Hotels

- Ledger date: 6 January 2025 (record date).
- Scheme effective date: 1 January 2025.
- Official entitlement: 1 ITC Hotels share for every 10 ITC shares.
- Official cost allocation to ITC Hotels: 13.51%; ITC retains 86.49%.
- Actual resulting quantity recorded: 12 ITC Hotels shares.
- The 125-share record-date holding implied a 12.5-share ratio entitlement.
  The optional actual-quantity override records the 12 whole shares;
  the 0.5 fractional entitlement is excluded.
- No fractional cash settlement was recorded because its amount was
  unavailable.
- Pre-demerger ITC cost basis: INR 30,002.13775.
- Cost transferred to ITC Hotels: INR 4,053.29.
- ITC retained cost basis immediately after allocation: INR 25,948.85.
- The two linked legs are transaction IDs 1299 and 1300.

After subsequent ITC purchases, the verified current holdings were:

| Security | Quantity | Cost basis |
|---|---:|---:|
| ITC | 162 | INR 38,743.85 |
| ITC Hotels | 12 | INR 4,053.29 |
| Combined | | INR 42,797.14 |

The combined cost basis is preserved, subject to currency rounding.

### Shared accounting and implementation rules

- The official entitlement ratio is stored independently of the optional
  actual resulting quantity.
- A blank override uses the ratio-derived quantity.
- A supplied override must be positive, have at most six decimal places,
  and not exceed the ratio-derived entitlement.
- Cost allocation is calculated from the parent cost basis immediately
  before the action and the officially disclosed allocation percentage.
- Parent quantity is not reduced by the demerger. The action transfers
  allocated cost basis to the resulting security.
- The parent and resulting security must satisfy the backend's account,
  currency and active leaf-classification validations.
- Create, update and delete operate atomically on the grouped action and
  its two linked transaction legs.
- Fractional cash-in-lieu is not inferred or invented.

### KPITTECH ESOP
Five shares are held through an ESOP acquisition. The acquisition date
and cost details are unavailable. The agreed portfolio treatment is to
record the holding without an external cash outflow and label its
individual XIRR as ESOP. Its market value remains part of portfolio
valuation and portfolio-level performance.

### Demerger implementation status

The generalized linked demerger implementation is complete. Both ITC to
ITC Hotels and HUL to KWIL actions have been entered and validated in the
production `portfolio_db` database. See the reconciliation records above
and the 28 December 2026 development checkpoint.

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

1. Implement and validate the agreed KPITTECH ESOP treatment.
2. Continue the broader portfolio valuation and performance reconciliation
   after the ESOP holding is represented correctly.

The ITC Hotels and KWIL demerger implementation and ledger entries are
complete; they are no longer pending work.
