# Portfolio Tracker — Project Context

**Last updated:** 7 December 2026 (Asia/Kolkata)  
**Repository:** [samiran906/portfolio-tracker](https://github.com/samiran906/portfolio-tracker)  
**Default branch:** \`main\`  
**Last verified application checkpoint:** \`a4a4ccd\` — Add bank balance tracking and portfolio valuation improvements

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
- Security transactions include BUY, SELL, BONUS and SPLIT.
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
- The currently implemented dashboard valuation still uses the historical/as-of-date valuation path; see [VALUATION_DESIGN.md](VALUATION_DESIGN.md) for the resulting freshness/date distinction and the next design decision.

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

### Current uncommitted implementation — quote integrity Phase 1

The following code changes have been implemented in the local working tree
and verified by the full Python unittest suite:

- `market_data/storage.py`: `save_quote()` only inserts or updates a quote
  when its `quote_time` is strictly newer than the stored quote.
- Equal or older quote timestamps are rejected by the PostgreSQL upsert.
- `save_quote()` returns a boolean indicating whether a row was inserted
  or updated.
- `market_data/service.py`: a rejected stale quote is reported as
  `no_data`, with zero records written.
- Zerodha Sovereign Gold Bond (SGB) quote failures do not fall back to
  Yahoo Finance.
- Historical daily-price storage and history-fetch behaviour are unchanged.

Verification:
- Full test suite: 162 tests passed.
- `git diff --check`: passed.
- Four tracked files are modified:
  `market_data/storage.py`, `market_data/service.py`,
  `tests/test_storage.py`, and `tests/test_service.py`.

This is a local implementation checkpoint, not a deployment checkpoint.
The changes have not been committed or pushed. No database migration has
been applied and Flask has not been restarted.

The separate current-valuation path, shared quote-refresh worker, active
viewer tracking and browser SSE updates remain future work. Do not describe
those features as implemented.

## 6. Safe development workflow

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

## 7. Important safety and collaboration rules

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

## 8. Documentation map and how to use this folder

- [DATABASE_ARCHITECTURE.md](DATABASE_ARCHITECTURE.md): entities, tables, relationships, currencies, histories and permissions.
- [VALUATION_DESIGN.md](VALUATION_DESIGN.md): historical valuation, cash treatment, XIRR, dashboard calculations and the proposed current valuation separation.
- [DEVELOPMENT_LOG.md](DEVELOPMENT_LOG.md): chronological record of important changes, migrations, tests, deployment checkpoints and pending work.
- [DEVELOPMENT_WORKFLOW.md](DEVELOPMENT_WORKFLOW.md): agreed GitHub-first source review, SSH editing, testing, Git safety and approval workflow.

### Starting a new ChatGPT conversation

Ask the assistant to read all five documents in the repository's docs folder before making recommendations or changes. Then ask it to inspect the current Git state and relevant source files. Documentation is a handover, not proof that the current checkout or database has not changed since the last update.

A useful opening instruction is:

> Read docs/PROJECT_CONTEXT.md, docs/DATABASE_ARCHITECTURE.md, docs/VALUATION_DESIGN.md, docs/DEVELOPMENT_LOG.md and docs/DEVELOPMENT_WORKFLOW.md first. Treat them as the project handover, verify the current Git status and inspect the actual source/SQL before proposing changes. Follow the safety rules in PROJECT_CONTEXT.md and DEVELOPMENT_WORKFLOW.md. Do not assume that documented future work has already been implemented.
