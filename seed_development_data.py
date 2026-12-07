#!/usr/bin/env python3

import argparse
import os
from collections import defaultdict
from datetime import date
from decimal import Decimal, ROUND_HALF_UP

import psycopg


MARKER = "DEV-SEED-20261206"
DATES = [
    date(2026, 11, 12),
    date(2026, 11, 18),
    date(2026, 11, 24),
    date(2026, 12, 1),
    date(2026, 12, 3),
]

TRADE_TYPES = ["BUY", "BUY", "SELL", "BUY", "SELL"]

STOCK_ETF_QUANTITIES = [
    Decimal("10"),
    Decimal("5"),
    Decimal("3"),
    Decimal("4"),
    Decimal("2"),
]

MUTUAL_FUND_QUANTITIES = [
    Decimal("100"),
    Decimal("50"),
    Decimal("30"),
    Decimal("75"),
    Decimal("20"),
]

BANK_ACTIVITY = {
    "Kotak Bank": [
        (date(2026, 11, 12), "DEPOSIT", Decimal("150000")),
        (date(2026, 11, 24), "WITHDRAWAL", Decimal("25000")),
        (date(2026, 12, 3), "DEPOSIT", Decimal("20000")),
    ],
    "SBI Bank": [
        (date(2026, 11, 12), "DEPOSIT", Decimal("100000")),
        (date(2026, 11, 24), "WITHDRAWAL", Decimal("15000")),
        (date(2026, 12, 3), "DEPOSIT", Decimal("10000")),
    ],
}

RETIREMENT_ACTIVITY = {
    "NPS": [
        (date(2026, 11, 12), Decimal("215000")),
        (date(2026, 11, 24), Decimal("223000")),
        (date(2026, 12, 3), Decimal("230000")),
    ],
    "EPS": [
        (date(2026, 11, 12), Decimal("72000")),
        (date(2026, 11, 24), Decimal("74000")),
        (date(2026, 12, 3), Decimal("76000")),
    ],
}


def money(value):
    return Decimal(value).quantize(
        Decimal("0.01"), rounding=ROUND_HALF_UP
    )


def get_rows(cur, sql, params=()):
    cur.execute(sql, params)
    return cur.fetchall()


def get_accounts(cur):
    rows = get_rows(
        cur,
        """
        SELECT id, name, account_type, account_role, base_currency
        FROM accounts
        WHERE is_active = TRUE
        """
    )
    return {row[1]: row for row in rows}


def get_securities(cur):
    return get_rows(
        cur,
        """
        SELECT
            ase.id,
            ase.account_id,
            a.name,
            s.id,
            s.name,
            s.symbol,
            s.instrument_type,
            s.currency
        FROM account_securities ase
        JOIN accounts a ON a.id = ase.account_id
        JOIN securities s ON s.id = ase.security_id
        WHERE ase.is_active = TRUE
          AND a.is_active = TRUE
          AND s.is_active = TRUE
          AND a.name IN ('Zerodha', 'INDmoney', 'Paytm Money')
        ORDER BY a.name, s.name
        """
    )


def get_price(cur, security_id, trade_date):
    cur.execute(
        """
        SELECT close_price, price_date
        FROM security_prices
        WHERE security_id = %s
          AND price_date <= %s
        ORDER BY price_date DESC
        LIMIT 1
        """,
        (security_id, trade_date),
    )
    row = cur.fetchone()

    if not row or row[0] is None:
        raise RuntimeError(
            f"No historical price for security_id={security_id} "
            f"on or before {trade_date}"
        )

    return Decimal(row[0]), row[1]


def build_plan(cur):
    accounts = get_accounts(cur)
    securities = get_securities(cur)

    required_accounts = {
        "Zerodha", "INDmoney", "Paytm Money",
        "Kotak Bank", "SBI Bank", "NPS", "EPS",
    }

    missing = required_accounts - set(accounts)
    if missing:
        raise RuntimeError(f"Missing active accounts: {sorted(missing)}")

    # Validate the funding model before creating development data.
    cur.execute(
        """
        SELECT name, funding_model
        FROM accounts
        WHERE name IN ('Zerodha', 'INDmoney', 'Paytm Money')
        """
    )
    funding_models = dict(cur.fetchall())
    expected_funding_models = {
        "Zerodha": "WALLET",
        "INDmoney": "WALLET",
        "Paytm Money": "DIRECT_BANK",
    }
    if funding_models != expected_funding_models:
        raise RuntimeError(
            "Unexpected broker funding models. "
            f"Expected {expected_funding_models}; got {funding_models}"
        )

    if len(securities) != 10:
        raise RuntimeError(
            f"Expected 10 active account-security associations; "
            f"found {len(securities)}"
        )

    # Do not mix the seed data with existing transactions.
    cur.execute("SELECT COUNT(*) FROM security_transactions")
    if cur.fetchone()[0] != 0:
        raise RuntimeError(
            "Security transactions already exist. "
            "Refusing to mix development data with existing records."
        )

    cur.execute(
        """
        SELECT COUNT(*)
        FROM account_cash_transactions act
        JOIN accounts a ON a.id = act.account_id
        WHERE a.name IN (
            'Zerodha', 'INDmoney', 'Paytm Money',
            'Kotak Bank', 'SBI Bank'
        )
        """
    )
    if cur.fetchone()[0] != 0:
        raise RuntimeError(
            "Cash transactions already exist in target accounts."
        )

    cur.execute(
        """
        SELECT account_id, cash_balance, currency
        FROM account_wallet_cash
        WHERE account_id IN (%s, %s)
        ORDER BY account_id
        """,
        (accounts["Zerodha"][0], accounts["INDmoney"][0]),
    )
    wallets = cur.fetchall()

    if len(wallets) != 2 or any(Decimal(row[1]) != 0 for row in wallets):
        raise RuntimeError(
            "Expected zero balances in Zerodha and INDmoney wallets. "
            "Refusing to overwrite existing wallet balances."
        )

    # Preserve the existing baseline history. Planned dates must be free.
    cur.execute(
        """
        SELECT a.name, h.balance_date
        FROM account_wallet_cash_history h
        JOIN accounts a ON a.id = h.account_id
        WHERE a.name IN ('Zerodha', 'INDmoney')
          AND h.balance_date = ANY(%s)
        """,
        (DATES,),
    )
    conflicts = cur.fetchall()
    if conflicts:
        raise RuntimeError(
            f"Wallet history date conflicts found: {conflicts}"
        )

    for name in RETIREMENT_ACTIVITY:
        account_id = accounts[name][0]
        snapshot_dates = [item[0] for item in RETIREMENT_ACTIVITY[name]]

        cur.execute(
            """
            SELECT balance_date
            FROM account_balance_snapshots
            WHERE account_id = %s
              AND balance_date = ANY(%s)
            """,
            (account_id, snapshot_dates),
        )
        existing = cur.fetchall()
        if existing:
            raise RuntimeError(
                f"Retirement snapshot date conflict for {name}: {existing}"
            )

    # Build five historical trades for every active security.
    trades = []
    account_buy_totals = defaultdict(Decimal)
    account_sell_totals = defaultdict(Decimal)
    account_currency = {}

    for security in securities:
        (
            account_security_id,
            account_id,
            account_name,
            security_id,
            security_name,
            symbol,
            instrument_type,
            currency,
        ) = security

        account_currency[account_name] = currency

        quantities = (
            MUTUAL_FUND_QUANTITIES
            if instrument_type == "MUTUAL_FUND"
            else STOCK_ETF_QUANTITIES
        )

        for index, trade_date in enumerate(DATES):
            transaction_type = TRADE_TYPES[index]
            quantity = quantities[index]

            market_price, price_date = get_price(
                cur, security_id, trade_date
            )

            # Small deterministic execution-price variation.
            factor = (
                Decimal("0.998")
                if transaction_type == "BUY"
                else Decimal("1.002")
            )
            trade_price = money(market_price * factor)
            settlement = money(quantity * trade_price)

            trades.append({
                "account_security_id": account_security_id,
                "account_id": account_id,
                "account_name": account_name,
                "security_id": security_id,
                "security_name": security_name,
                "symbol": symbol,
                "currency": currency,
                "date": trade_date,
                "type": transaction_type,
                "quantity": quantity,
                "price": trade_price,
                "settlement": settlement,
                "source_price_date": price_date,
            })

            if transaction_type == "BUY":
                account_buy_totals[account_name] += settlement
            else:
                account_sell_totals[account_name] += settlement

    # Broker deposits fund purchases. A later withdrawal tests positive
    # XIRR cash flows. Closing wallet cash remains non-negative.
    broker_cash_events = defaultdict(list)
    broker_final_cash = {}

    for broker in ("Zerodha", "INDmoney"):
        deposit = money(account_buy_totals[broker] * Decimal("1.20"))
        withdrawal = money(deposit * Decimal("0.05"))

        broker_cash_events[broker].append(
            (DATES[0], "DEPOSIT", deposit)
        )
        broker_cash_events[broker].append(
            (DATES[-1], "WITHDRAWAL", withdrawal)
        )

        final_cash = (
            deposit
            - account_buy_totals[broker]
            + account_sell_totals[broker]
            - withdrawal
        )

        if final_cash < 0:
            raise RuntimeError(
                f"Calculated negative wallet balance for {broker}"
            )

        broker_final_cash[broker] = money(final_cash)

    # Simulate wallet cash after each date's trades and cash activity.
    wallet_history = []
    for broker in ("Zerodha", "INDmoney"):
        balance = Decimal("0")
        for trade_date in DATES:
            for event_date, event_type, amount in broker_cash_events[broker]:
                if event_date == trade_date:
                    if event_type == "DEPOSIT":
                        balance += amount
                    else:
                        balance -= amount

            for trade in trades:
                if (
                    trade["account_name"] == broker
                    and trade["date"] == trade_date
                ):
                    if trade["type"] == "BUY":
                        balance -= trade["settlement"]
                    else:
                        balance += trade["settlement"]

            if balance < 0:
                raise RuntimeError(
                    f"Negative wallet cash for {broker} on {trade_date}"
                )

            wallet_history.append({
                "account_name": broker,
                "date": trade_date,
                "balance": money(balance),
                "currency": account_currency[broker],
            })

    # Bank activity and retirement snapshots.
    bank_events = []
    for bank, events in BANK_ACTIVITY.items():
        for event_date, event_type, amount in events:
            bank_events.append({
                "account_name": bank,
                "date": event_date,
                "type": event_type,
                "amount": amount,
                "currency": accounts[bank][4],
            })

    retirement = []
    for account_name, events in RETIREMENT_ACTIVITY.items():
        for snapshot_date, balance in events:
            samiran = money(balance * Decimal("0.60"))
            sukhada = balance - samiran
            retirement.append({
                "account_name": account_name,
                "date": snapshot_date,
                "balance": balance,
                "samiran": samiran,
                "sukhada": sukhada,
                "currency": "INR",
            })

    return {
        "accounts": accounts,
        "trades": trades,
        "broker_cash_events": broker_cash_events,
        "broker_final_cash": broker_final_cash,
        "wallet_history": wallet_history,
        "bank_events": bank_events,
        "retirement": retirement,
        "account_currency": account_currency,
    }


def print_plan(plan):
    print("\nDEVELOPMENT DATA PREVIEW")
    print("=" * 72)

    print(f"Security transactions: {len(plan['trades'])}")
    print(f"Broker wallet-history rows: {len(plan['wallet_history'])}")
    print(f"Bank cash transactions: {len(plan['bank_events'])}")
    print(f"Retirement snapshots: {len(plan['retirement'])}")

    print("\nSECURITY TRANSACTIONS")
    for trade in plan["trades"]:
        print(
            f"{trade['date']} | {trade['account_name']:12} | "
            f"{trade['symbol']:12} | {trade['type']:4} | "
            f"{trade['quantity']:>8} @ {trade['price']:>10} "
            f"{trade['currency']} | "
            f"settlement {trade['settlement']}"
        )

    print("\nBROKER CASH ACTIVITY")
    for broker, events in plan["broker_cash_events"].items():
        print(f"\n{broker} ({plan['account_currency'][broker]})")
        for event in events:
            print(f"  {event[0]} | {event[1]:10} | {event[2]}")
        print(f"  Closing wallet cash: {plan['broker_final_cash'][broker]}")

    print("\nPaytm Money uses DIRECT_BANK funding; no cash-ledger or wallet events are seeded.")
    print("\nBANK CASH ACTIVITY")
    for event in plan["bank_events"]:
        print(
            f"{event['date']} | {event['account_name']:12} | "
            f"{event['type']:10} | {event['amount']} {event['currency']}"
        )

    print("\nRETIREMENT SNAPSHOTS")
    for snapshot in plan["retirement"]:
        print(
            f"{snapshot['date']} | {snapshot['account_name']:4} | "
            f"Balance {snapshot['balance']} | "
            f"Samiran {snapshot['samiran']} | "
            f"Sukhada {snapshot['sukhada']}"
        )


def apply_plan(conn, plan):
    with conn.transaction():
        with conn.cursor() as cur:
            # Security transactions.
            for trade in plan["trades"]:
                cur.execute(
                    """
                    INSERT INTO security_transactions (
                        account_security_id,
                        transaction_date,
                        transaction_type,
                        quantity,
                        price,
                        settlement_amount,
                        currency,
                        reference,
                        notes
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        trade["account_security_id"],
                        trade["date"],
                        trade["type"],
                        trade["quantity"],
                        trade["price"],
                        trade["settlement"],
                        trade["currency"],
                        f"{MARKER}-{trade['symbol']}-{trade['date']}",
                        (
                            f"{MARKER}: development transaction; "
                            f"source market price date "
                            f"{trade['source_price_date']}"
                        ),
                    ),
                )

            # Broker account deposits and withdrawals.
            for broker, events in plan["broker_cash_events"].items():
                account_id = plan["accounts"][broker][0]
                currency = plan["account_currency"][broker]

                for event_date, event_type, amount in events:
                    cur.execute(
                        """
                        INSERT INTO account_cash_transactions (
                            account_id,
                            transaction_date,
                            transaction_type,
                            amount,
                            currency,
                            description,
                            reference
                        )
                        VALUES (%s, %s, %s, %s, %s, %s, %s)
                        """,
                        (
                            account_id,
                            event_date,
                            event_type,
                            amount,
                            currency,
                            f"{MARKER}: {event_type.lower()} for test portfolio",
                            f"{MARKER}-{broker}-{event_type}-{event_date}",
                        ),
                    )

            # Bank deposits and withdrawals.
            for event in plan["bank_events"]:
                account_id = plan["accounts"][event["account_name"]][0]
                cur.execute(
                    """
                    INSERT INTO account_cash_transactions (
                        account_id,
                        transaction_date,
                        transaction_type,
                        amount,
                        currency,
                        description,
                        reference
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        account_id,
                        event["date"],
                        event["type"],
                        event["amount"],
                        event["currency"],
                        f"{MARKER}: bank test cash activity",
                        (
                            f"{MARKER}-{event['account_name']}-"
                            f"{event['type']}-{event['date']}"
                        ),
                    ),
                )

            # Broker wallet-history balances.
            for item in plan["wallet_history"]:
                account_id = plan["accounts"][item["account_name"]][0]
                cur.execute(
                    """
                    INSERT INTO account_wallet_cash_history (
                        account_id,
                        balance_date,
                        cash_balance,
                        currency
                    )
                    VALUES (%s, %s, %s, %s)
                    """,
                    (
                        account_id,
                        item["date"],
                        item["balance"],
                        item["currency"],
                    ),
                )

            # Current broker wallet balances.
            for broker in ("Zerodha", "INDmoney"):
                final_cash = plan["broker_final_cash"][broker]
                account_id = plan["accounts"][broker][0]
                currency = plan["account_currency"][broker]

                cur.execute(
                    """
                    INSERT INTO account_wallet_cash (
                        account_id,
                        cash_balance,
                        currency,
                        updated_at
                    )
                    VALUES (%s, %s, %s, now())
                    ON CONFLICT (account_id)
                    DO UPDATE SET
                        cash_balance = EXCLUDED.cash_balance,
                        currency = EXCLUDED.currency,
                        updated_at = now()
                    """,
                    (account_id, final_cash, currency),
                )

            # NPS and EPS balance snapshots.
            for snapshot in plan["retirement"]:
                account_id = plan["accounts"][snapshot["account_name"]][0]
                cur.execute(
                    """
                    INSERT INTO account_balance_snapshots (
                        account_id,
                        balance_date,
                        balance,
                        currency,
                        notes,
                        samiran_balance,
                        sukhada_balance
                    )
                    VALUES (%s, %s, %s, %s, %s, %s, %s)
                    """,
                    (
                        account_id,
                        snapshot["date"],
                        snapshot["balance"],
                        snapshot["currency"],
                        f"{MARKER}: development retirement snapshot",
                        snapshot["samiran"],
                        snapshot["sukhada"],
                    ),
                )


def main():
    parser = argparse.ArgumentParser(
        description="Seed development portfolio test data."
    )
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--preview", action="store_true")
    mode.add_argument("--apply", action="store_true")
    args = parser.parse_args()

    database_url = os.environ.get("DATABASE_URL")
    if not database_url:
        raise SystemExit("DATABASE_URL is not set. Load your .env first.")

    with psycopg.connect(database_url) as conn:
        with conn.cursor() as cur:
            plan = build_plan(cur)

        print_plan(plan)

        if args.preview:
            print("\nPREVIEW ONLY: no database changes were made.")
            return

        print("\nApplying development data...")
        apply_plan(conn, plan)

        # Verify inserted record counts inside the transaction.
        with conn.cursor() as cur:
            cur.execute(
                "SELECT COUNT(*) FROM security_transactions "
                "WHERE reference LIKE %s",
                (f"{MARKER}-%",),
            )
            trade_count = cur.fetchone()[0]

            cur.execute(
                "SELECT COUNT(*) FROM account_cash_transactions "
                "WHERE reference LIKE %s",
                (f"{MARKER}-%",),
            )
            cash_count = cur.fetchone()[0]

            cur.execute(
                "SELECT COUNT(*) FROM account_balance_snapshots "
                "WHERE notes LIKE %s",
                (f"{MARKER}:%",),
            )
            retirement_count = cur.fetchone()[0]

            cur.execute(
                """
                SELECT COUNT(*)
                FROM account_wallet_cash_history h
                JOIN accounts a ON a.id = h.account_id
                WHERE a.name IN ('Zerodha', 'INDmoney')
                  AND h.balance_date = ANY(%s)
                """,
                (DATES,),
            )
            wallet_history_count = cur.fetchone()[0]

            expected = (
                len(plan["trades"]),
                len(plan["broker_cash_events"]["Zerodha"])
                + len(plan["broker_cash_events"]["INDmoney"])
                + len(plan["bank_events"]),
                len(plan["retirement"]),
                len(plan["wallet_history"]),
            )
            actual = (
                trade_count,
                cash_count,
                retirement_count,
                wallet_history_count,
            )

            if actual != expected:
                raise RuntimeError(
                    f"Verification failed. Expected {expected}; got {actual}"
                )

    print("\nSUCCESS: development data committed.")
    print(f"Security transactions: {trade_count}")
    print(f"Cash transactions: {cash_count}")
    print(f"Wallet-history rows: {wallet_history_count}")
    print(f"Retirement snapshots: {retirement_count}")
    print("All records are marked with:", MARKER)


if __name__ == "__main__":
    main()
