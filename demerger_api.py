"""API endpoints for atomic, grouped security demerger actions.

The database migration must be applied before registering this blueprint.
"""

from datetime import date
from decimal import Decimal, InvalidOperation, ROUND_HALF_UP

from flask import Blueprint, current_app, jsonify, request
from psycopg import Error as PsycopgError
from psycopg.rows import dict_row

_CENT = Decimal("0.01")
_SHARE = Decimal("0.000001")
_PERCENT = Decimal("0.0001")


class DemergerValidationError(ValueError):
    def __init__(self, message, status=400, details=None):
        super().__init__(message)
        self.status = status
        self.details = details or {}


def _parse_id(payload, field):
    value = payload.get(field)
    if isinstance(value, bool) or value is None:
        raise DemergerValidationError(f"{field} must be a positive integer")
    try:
        parsed = int(value)
    except (TypeError, ValueError):
        raise DemergerValidationError(f"{field} must be a positive integer")
    if parsed <= 0 or str(parsed) != str(value).strip():
        raise DemergerValidationError(f"{field} must be a positive integer")
    return parsed


def _parse_decimal(payload, field):
    value = payload.get(field)
    if value is None or value == "":
        raise DemergerValidationError(f"{field} is required")
    try:
        number = Decimal(str(value))
    except (InvalidOperation, ValueError):
        raise DemergerValidationError(f"{field} must be a valid number")
    if not number.is_finite():
        raise DemergerValidationError(f"{field} must be finite")
    return number


def _parse_payload(payload):
    if not isinstance(payload, dict):
        raise DemergerValidationError("request body must be a JSON object")

    parent_id = _parse_id(payload, "parent_account_security_id")
    resulting_id = _parse_id(payload, "resulting_account_security_id")
    if parent_id == resulting_id:
        raise DemergerValidationError("parent and resulting relationships must differ")

    raw_date = payload.get("transaction_date")
    if not isinstance(raw_date, str) or not raw_date.strip():
        raise DemergerValidationError("transaction_date is required")
    try:
        action_date = date.fromisoformat(raw_date.strip())
    except ValueError:
        raise DemergerValidationError("transaction_date must use YYYY-MM-DD format")

    try:
        parent_shares = _parse_decimal(payload, "parent_shares").quantize(
            _SHARE, rounding=ROUND_HALF_UP
        )
        resulting_shares = _parse_decimal(payload, "resulting_shares").quantize(
            _SHARE, rounding=ROUND_HALF_UP
        )
        allocation_percent = _parse_decimal(payload, "cost_allocation_percent").quantize(
            _PERCENT, rounding=ROUND_HALF_UP
        )
    except InvalidOperation:
        raise DemergerValidationError("share-ratio or allocation value is outside the supported precision")
    if parent_shares <= 0 or resulting_shares <= 0:
        raise DemergerValidationError("share-ratio values must be greater than zero")
    if allocation_percent <= 0 or allocation_percent > 100:
        raise DemergerValidationError(
            "cost_allocation_percent must be greater than 0 and at most 100"
        )

    reference = payload.get("reference")
    notes = payload.get("notes")
    if reference is not None and not isinstance(reference, str):
        raise DemergerValidationError("reference must be text or null")
    if notes is not None and not isinstance(notes, str):
        raise DemergerValidationError("notes must be text or null")
    if reference is not None and len(reference) > 200:
        raise DemergerValidationError("reference cannot exceed 200 characters")

    raw_override = payload.get("resulting_quantity_override")
    resulting_quantity_override = None
    if raw_override is not None and raw_override != "":
        try:
            resulting_quantity_override = Decimal(str(raw_override))
        except (InvalidOperation, ValueError):
            raise DemergerValidationError(
                "resulting_quantity_override must be a valid number"
            )
        if not resulting_quantity_override.is_finite():
            raise DemergerValidationError(
                "resulting_quantity_override must be finite"
            )
        try:
            resulting_quantity_override = resulting_quantity_override.quantize(
                _SHARE, rounding=ROUND_HALF_UP
            )
        except InvalidOperation:
            raise DemergerValidationError(
                "resulting_quantity_override exceeds supported precision"
            )
        if resulting_quantity_override <= 0:
            raise DemergerValidationError(
                "resulting_quantity_override must be greater than zero"
            )

    return {
        "parent_id": parent_id,
        "resulting_id": resulting_id,
        "transaction_date": action_date,
        "parent_shares": parent_shares,
        "resulting_shares": resulting_shares,
        "cost_allocation_percent": allocation_percent,
        "resulting_quantity_override": resulting_quantity_override,
        "reference": reference.strip() if reference else None,
        "notes": notes,
    }


def _calculate_values(state, data):
    try:
        allocated = (
            state["cost_basis"] * data["cost_allocation_percent"] / Decimal("100")
        ).quantize(_CENT, rounding=ROUND_HALF_UP)
        ratio_quantity_exact = (
            state["quantity_held"] * data["resulting_shares"] / data["parent_shares"]
        )
        ratio_quantity = ratio_quantity_exact.quantize(
            _SHARE, rounding=ROUND_HALF_UP
        )
    except InvalidOperation:
        raise DemergerValidationError(
            "calculated cost or resulting quantity exceeds supported precision", 409
        )

    override = data["resulting_quantity_override"]
    if override is not None:
        if override > ratio_quantity_exact:
            raise DemergerValidationError(
                "resulting quantity cannot exceed the ratio-derived entitlement", 409
            )
        child_quantity = override
    else:
        child_quantity = ratio_quantity

    if allocated <= 0 or allocated > state["cost_basis"]:
        raise DemergerValidationError(
            "allocated cost basis must be positive and cannot exceed parent cost basis", 409
        )
    if child_quantity <= 0:
        raise DemergerValidationError("resulting share quantity rounds to zero", 409)
    return allocated, child_quantity


def create_security_demerger_blueprint(connection_factory):

    bp = Blueprint("security_demerger_api", __name__)

    def relationships(cursor, parent_id, resulting_id):
        cursor.execute(
            """
            SELECT ase.id, ase.account_id, ase.security_id,
                   ase.is_active AS relationship_active,
                   a.account_role, a.is_active AS account_active,
                   s.name AS security_name, s.symbol, s.currency,
                   s.is_active AS security_active
            FROM account_securities ase
            JOIN accounts a ON a.id = ase.account_id
            JOIN securities s ON s.id = ase.security_id
            WHERE ase.id = ANY(%s)
            ORDER BY ase.id
            FOR UPDATE OF ase
            """,
            ([parent_id, resulting_id],),
        )
        rows = cursor.fetchall()
        by_id = {row["id"]: row for row in rows}
        if len(by_id) != 2:
            raise DemergerValidationError(
                "parent or resulting account-security relationship not found", 404
            )
        parent, resulting = by_id[parent_id], by_id[resulting_id]
        for row in (parent, resulting):
            if (not row["account_active"] or row["account_role"] != "PORTFOLIO"
                    or not row["relationship_active"] or not row["security_active"]):
                raise DemergerValidationError(
                    "demergers require active securities in an active portfolio account", 409
                )
        if parent["account_id"] != resulting["account_id"]:
            raise DemergerValidationError("both securities must belong to the same account")
        if parent["security_id"] == resulting["security_id"]:
            raise DemergerValidationError("parent and resulting relationships must reference different securities")
        if parent["currency"] != resulting["currency"]:
            raise DemergerValidationError("both securities must use the same currency")

        cursor.execute(
            """
            SELECT sc.security_id, c.id AS classification_id
            FROM security_classifications sc
            JOIN classifications c ON c.id = sc.classification_id
            WHERE sc.security_id = ANY(%s)
              AND c.is_active = TRUE
              AND NOT EXISTS (
                  SELECT 1 FROM classifications child
                  WHERE child.parent_id = c.id AND child.is_active = TRUE
              )
            ORDER BY sc.security_id, c.id
            """,
            ([parent["security_id"], resulting["security_id"]],),
        )
        leaves = {parent["security_id"]: [], resulting["security_id"]: []}
        for row in cursor.fetchall():
            leaves[row["security_id"]].append(row["classification_id"])
        if (len(leaves[parent["security_id"]]) != 1
                or len(leaves[resulting["security_id"]]) != 1
                or leaves[parent["security_id"]] != leaves[resulting["security_id"]]):
            raise DemergerValidationError(
                "parent and resulting securities must have the same single active leaf classification",
                409,
            )
        return parent, resulting

    def parent_state_before_new_action(cursor, parent_id, action_date):
        cursor.execute(
            """
            SELECT quantity_held, cost_basis
            FROM account_security_transaction_calculations
            WHERE account_security_id = %s AND transaction_date <= %s
            ORDER BY transaction_date DESC, transaction_sequence DESC
            LIMIT 1
            """,
            (parent_id, action_date),
        )
        state = cursor.fetchone()
        if state is None or state["quantity_held"] is None or state["cost_basis"] is None:
            raise DemergerValidationError("parent security has no holding on the demerger date", 409)
        if state["quantity_held"] <= 0 or state["cost_basis"] <= 0:
            raise DemergerValidationError(
                "parent security must have positive quantity and cost basis on the demerger date", 409
            )
        return state

    def parent_state_before_existing_action(cursor, parent_leg_id, parent_id):
        cursor.execute(
            """
            SELECT previous.quantity_held, previous.cost_basis
            FROM account_security_transaction_calculations current_calc
            JOIN account_security_transaction_calculations previous
              ON previous.account_security_id = current_calc.account_security_id
             AND previous.transaction_sequence = current_calc.transaction_sequence - 1
            WHERE current_calc.transaction_id = %s
              AND current_calc.account_security_id = %s
            """,
            (parent_leg_id, parent_id),
        )
        state = cursor.fetchone()
        if state is None or state["quantity_held"] is None or state["cost_basis"] is None:
            raise DemergerValidationError(
                "cannot edit this demerger because its parent has no preceding holding state", 409
            )
        if state["quantity_held"] <= 0 or state["cost_basis"] <= 0:
            raise DemergerValidationError(
                "parent security must have positive quantity and cost basis before the demerger", 409
            )
        return state

    def validate_timelines(cursor, parent_id, resulting_id):
        cursor.execute(
            """
            SELECT account_security_id, transaction_id, transaction_date,
                   transaction_type, quantity_held, cost_basis
            FROM account_security_transaction_calculations
            WHERE account_security_id = ANY(%s)
              AND (quantity_held < 0 OR cost_basis < 0)
            ORDER BY transaction_date, transaction_sequence
            LIMIT 1
            """,
            ([parent_id, resulting_id],),
        )
        invalid = cursor.fetchone()
        if invalid:
            raise DemergerValidationError(
                "demerger rejected because it creates a negative quantity or cost basis in transaction history",
                409,
                {
                    "conflicting_account_security_id": invalid["account_security_id"],
                    "conflicting_transaction_date": invalid["transaction_date"].isoformat(),
                    "conflicting_transaction_type": invalid["transaction_type"],
                },
            )

    def insert_legs(cursor, action_id, data, parent, resulting, allocated, child_quantity):
        cursor.execute(
            """
            INSERT INTO security_transactions (
                account_security_id, transaction_date, transaction_type, quantity,
                price, settlement_amount, currency, reference, notes,
                corporate_action_from, corporate_action_to, demerger_action_id
            ) VALUES (%s, %s, 'DEMERGER_OUT', NULL, NULL, NULL, %s, %s, %s, NULL, NULL, %s)
            """,
            (data["parent_id"], data["transaction_date"], parent["currency"],
             data["reference"], data["notes"], action_id),
        )
        cursor.execute(
            """
            INSERT INTO security_transactions (
                account_security_id, transaction_date, transaction_type, quantity,
                price, settlement_amount, currency, reference, notes,
                corporate_action_from, corporate_action_to, demerger_action_id
            ) VALUES (%s, %s, 'DEMERGER_IN', %s, NULL, NULL, %s, %s, %s, NULL, NULL, %s)
            """,
            (data["resulting_id"], data["transaction_date"], child_quantity,
             resulting["currency"], data["reference"], data["notes"], action_id),
        )
        cursor.execute(
            """
            UPDATE security_demerger_actions
            SET allocated_cost_basis = %s, updated_at = now()
            WHERE id = %s
            """,
            (allocated, action_id),
        )

    def create_action(payload):
        data = _parse_payload(payload)
        with connection_factory() as connection:
            with connection.cursor(row_factory=dict_row) as cursor:
                parent, resulting = relationships(cursor, data["parent_id"], data["resulting_id"])
                state = parent_state_before_new_action(cursor, data["parent_id"], data["transaction_date"])
                allocated, child_quantity = _calculate_values(state, data)
                cursor.execute(
                    """
                    INSERT INTO security_demerger_actions (
                        account_id, parent_account_security_id, resulting_account_security_id,
                        transaction_date, parent_shares, resulting_shares,
                        cost_allocation_percent, allocated_cost_basis, reference, notes,
                        resulting_quantity_override
                    ) VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, %s)
                    RETURNING id
                    """,
                    (parent["account_id"], data["parent_id"], data["resulting_id"],
                     data["transaction_date"], data["parent_shares"], data["resulting_shares"],
                     data["cost_allocation_percent"], allocated, data["reference"], data["notes"],
                     data["resulting_quantity_override"]),
                )
                action_id = cursor.fetchone()["id"]
                insert_legs(cursor, action_id, data, parent, resulting, allocated, child_quantity)
                validate_timelines(cursor, data["parent_id"], data["resulting_id"])
        return action_id, allocated, child_quantity

    def update_action(action_id, payload):
        data = _parse_payload(payload)
        with connection_factory() as connection:
            with connection.cursor(row_factory=dict_row) as cursor:
                cursor.execute(
                    "SELECT * FROM security_demerger_actions WHERE id = %s FOR UPDATE",
                    (action_id,),
                )
                old = cursor.fetchone()
                if old is None:
                    raise DemergerValidationError("demerger action not found", 404)
                if (old["parent_account_security_id"] != data["parent_id"]
                        or old["resulting_account_security_id"] != data["resulting_id"]):
                    raise DemergerValidationError(
                        "changing parent or resulting security requires deleting and recreating the demerger", 409
                    )
                if old["transaction_date"] != data["transaction_date"]:
                    raise DemergerValidationError(
                        "changing a demerger date is not supported; delete and recreate it to preserve event ordering", 409
                    )

                # Lock the ledger legs before account-security rows. The generic
                # transaction endpoints lock a ledger row before its relationship;
                # using the same order here avoids a lock-order inversion.
                cursor.execute(
                    """
                    SELECT id, transaction_type
                    FROM security_transactions
                    WHERE demerger_action_id = %s
                    ORDER BY CASE transaction_type WHEN 'DEMERGER_OUT' THEN 0 ELSE 1 END
                    FOR UPDATE
                    """,
                    (action_id,),
                )
                legs = cursor.fetchall()
                parent, resulting = relationships(cursor, data["parent_id"], data["resulting_id"])
                parent_legs = [row for row in legs if row["transaction_type"] == "DEMERGER_OUT"]
                child_legs = [row for row in legs if row["transaction_type"] == "DEMERGER_IN"]
                if len(parent_legs) != 1 or len(child_legs) != 1:
                    raise DemergerValidationError("demerger must have exactly two linked ledger legs", 409)
                state = parent_state_before_existing_action(cursor, parent_legs[0]["id"], data["parent_id"])
                allocated, child_quantity = _calculate_values(state, data)
                cursor.execute(
                    """
                    UPDATE security_demerger_actions
                    SET parent_shares = %s, resulting_shares = %s,
                        cost_allocation_percent = %s, allocated_cost_basis = %s,
                        reference = %s, notes = %s,
                        resulting_quantity_override = %s, updated_at = now()
                    WHERE id = %s
                    """,
                    (data["parent_shares"], data["resulting_shares"],
                     data["cost_allocation_percent"], allocated, data["reference"],
                     data["notes"], data["resulting_quantity_override"], action_id),
                )
                cursor.execute(
                    """
                    UPDATE security_transactions
                    SET reference = %s, notes = %s
                    WHERE id = %s
                    """,
                    (data["reference"], data["notes"], parent_legs[0]["id"]),
                )
                cursor.execute(
                    """
                    UPDATE security_transactions
                    SET quantity = %s, reference = %s, notes = %s
                    WHERE id = %s
                    """,
                    (child_quantity, data["reference"], data["notes"], child_legs[0]["id"]),
                )
                validate_timelines(cursor, data["parent_id"], data["resulting_id"])
        return action_id, allocated, child_quantity

    @bp.get("/api/manage/security-transaction-events")
    def list_security_transaction_events():
        account_id = request.args.get("account_id", type=int)
        security_id = request.args.get("security_id", type=int)
        event_type = request.args.get("transaction_type", "").strip().upper()
        page = request.args.get("page", default=1, type=int)
        page_size = request.args.get("page_size", default=25, type=int)
        if (page is None or page < 1 or page_size is None
                or not 1 <= page_size <= 100):
            return jsonify({"error": "invalid pagination parameters"}), 400
        if account_id is not None and account_id <= 0:
            return jsonify({"error": "account_id must be positive"}), 400
        if security_id is not None and security_id <= 0:
            return jsonify({"error": "security_id must be positive"}), 400
        if event_type and event_type not in {"BUY", "SELL", "BONUS", "SPLIT", "ESOP_GRANT", "DEMERGER"}:
            return jsonify({"error": "unsupported transaction_type"}), 400

        filters, params = [], []
        if account_id is not None:
            filters.append("e.account_id = %s")
            params.append(account_id)
        if security_id is not None:
            filters.append("%s = ANY(e.security_matches)")
            params.append(security_id)
        if event_type:
            filters.append("e.event_type = %s")
            params.append(event_type)
        where_clause = " WHERE " + " AND ".join(filters) if filters else ""
        sql = f"""
            WITH events AS (
                SELECT st.transaction_date, st.id AS sort_id,
                       a.id AS account_id, ARRAY[s.id]::BIGINT[] AS security_matches,
                       st.transaction_type AS event_type,
                       jsonb_build_object(
                           'event_type', st.transaction_type, 'transaction_id', st.id,
                           'account_security_id', st.account_security_id,
                           'transaction_date', st.transaction_date, 'transaction_type', st.transaction_type,
                           'quantity', st.quantity, 'price', st.price, 'settlement_amount', st.settlement_amount,
                           'currency', st.currency, 'reference', st.reference, 'notes', st.notes,
                           'corporate_action_from', st.corporate_action_from,
                           'corporate_action_to', st.corporate_action_to,
                           'account_id', a.id, 'account_name', a.name, 'security_id', s.id,
                           'security_name', s.name, 'symbol', s.symbol,
                           'quantity_held', calc.quantity_held, 'cost_basis', calc.cost_basis,
                           'average_cost', calc.average_cost
                       ) AS item
                FROM security_transactions st
                JOIN account_securities ase ON ase.id = st.account_security_id
                JOIN accounts a ON a.id = ase.account_id
                JOIN securities s ON s.id = ase.security_id
                LEFT JOIN account_security_transaction_calculations calc ON calc.transaction_id = st.id
                WHERE st.demerger_action_id IS NULL
                UNION ALL
                SELECT da.transaction_date,
                       COALESCE(child_calc.transaction_id, parent_calc.transaction_id, da.id) AS sort_id,
                       da.account_id,
                       ARRAY[ps.id, rs.id]::BIGINT[] AS security_matches, 'DEMERGER' AS event_type,
                       jsonb_build_object(
                           'event_type', 'DEMERGER', 'demerger_action_id', da.id,
                           'transaction_date', da.transaction_date, 'account_id', da.account_id,
                           'account_name', a.name,
                           'parent_account_security_id', da.parent_account_security_id,
                           'resulting_account_security_id', da.resulting_account_security_id,
                           'parent_security_id', ps.id, 'parent_security_name', ps.name,
                           'parent_symbol', ps.symbol, 'resulting_security_id', rs.id,
                           'resulting_security_name', rs.name, 'resulting_symbol', rs.symbol,
                           'parent_shares', da.parent_shares, 'resulting_shares', da.resulting_shares,
                           'cost_allocation_percent', da.cost_allocation_percent,
                           'allocated_cost_basis', da.allocated_cost_basis,
                           'currency', ps.currency, 'reference', da.reference, 'notes', da.notes,
                           'parent_quantity_held', parent_calc.quantity_held,
                           'parent_cost_basis', parent_calc.cost_basis,
                           'parent_average_cost', parent_calc.average_cost,
                           'resulting_quantity_held', child_calc.quantity_held,
                           'resulting_cost_basis', child_calc.cost_basis,
                           'resulting_average_cost', child_calc.average_cost
                       ) AS item
                FROM security_demerger_actions da
                JOIN accounts a ON a.id = da.account_id
                JOIN account_securities pase ON pase.id = da.parent_account_security_id
                JOIN account_securities rase ON rase.id = da.resulting_account_security_id
                JOIN securities ps ON ps.id = pase.security_id
                JOIN securities rs ON rs.id = rase.security_id
                LEFT JOIN LATERAL (
                    SELECT leg.id AS transaction_id, c.quantity_held, c.cost_basis, c.average_cost
                    FROM security_transactions leg
                    JOIN account_security_transaction_calculations c ON c.transaction_id = leg.id
                    WHERE leg.demerger_action_id = da.id AND leg.transaction_type = 'DEMERGER_OUT'
                    LIMIT 1
                ) parent_calc ON TRUE
                LEFT JOIN LATERAL (
                    SELECT leg.id AS transaction_id, c.quantity_held, c.cost_basis, c.average_cost
                    FROM security_transactions leg
                    JOIN account_security_transaction_calculations c ON c.transaction_id = leg.id
                    WHERE leg.demerger_action_id = da.id AND leg.transaction_type = 'DEMERGER_IN'
                    LIMIT 1
                ) child_calc ON TRUE
            )
            SELECT item, COUNT(*) OVER() AS total_count
            FROM events e
            {where_clause}
            ORDER BY e.transaction_date DESC, e.sort_id DESC
            LIMIT %s OFFSET %s
        """
        params.extend([page_size, (page - 1) * page_size])
        try:
            with connection_factory() as connection:
                with connection.cursor(row_factory=dict_row) as cursor:
                    cursor.execute(sql, params)
                    rows = cursor.fetchall()
            total = int(rows[0]["total_count"]) if rows else 0
            return jsonify({
                "items": [row["item"] for row in rows], "page": page,
                "page_size": page_size, "total": total,
                "total_pages": (total + page_size - 1) // page_size,
            })
        except PsycopgError:
            current_app.logger.exception("Failed to fetch grouped security transaction events")
            return jsonify({"error": "unable to fetch security transaction events"}), 500

    @bp.post("/api/manage/security-demerger-actions")
    def create_demerger_action():
        try:
            action_id, allocated, child_quantity = create_action(request.get_json(silent=True))
            return jsonify({
                "message": "demerger created", "demerger_action_id": action_id,
                "allocated_cost_basis": str(allocated), "resulting_quantity": str(child_quantity),
            }), 201
        except DemergerValidationError as error:
            return jsonify({"error": str(error), **error.details}), error.status
        except PsycopgError:
            current_app.logger.exception("Failed to create demerger action")
            return jsonify({"error": "unable to create demerger action"}), 400

    @bp.put("/api/manage/security-demerger-actions/<int:action_id>")
    def update_demerger_action(action_id):
        try:
            saved_id, allocated, child_quantity = update_action(
                action_id, request.get_json(silent=True)
            )
            return jsonify({
                "message": "demerger updated", "demerger_action_id": saved_id,
                "allocated_cost_basis": str(allocated), "resulting_quantity": str(child_quantity),
            })
        except DemergerValidationError as error:
            return jsonify({"error": str(error), **error.details}), error.status
        except PsycopgError:
            current_app.logger.exception("Failed to update demerger action")
            return jsonify({"error": "unable to update demerger action"}), 400

    @bp.delete("/api/manage/security-demerger-actions/<int:action_id>")
    def delete_demerger_action(action_id):
        try:
            with connection_factory() as connection:
                with connection.cursor(row_factory=dict_row) as cursor:
                    cursor.execute(
                        "SELECT * FROM security_demerger_actions WHERE id = %s FOR UPDATE",
                        (action_id,),
                    )
                    action = cursor.fetchone()
                    if action is None:
                        raise DemergerValidationError("demerger action not found", 404)
                    parent_id = action["parent_account_security_id"]
                    resulting_id = action["resulting_account_security_id"]
                    # Match the generic transaction endpoints' row-then-relationship
                    # lock order so an individual-leg request cannot deadlock this action.
                    cursor.execute(
                        "SELECT id FROM security_transactions WHERE demerger_action_id = %s ORDER BY id FOR UPDATE",
                        (action_id,),
                    )
                    cursor.fetchall()
                    cursor.execute(
                        "SELECT id FROM account_securities WHERE id = ANY(%s) ORDER BY id FOR UPDATE",
                        ([parent_id, resulting_id],),
                    )
                    cursor.fetchall()
                    cursor.execute(
                        "DELETE FROM security_transactions WHERE demerger_action_id = %s",
                        (action_id,),
                    )
                    cursor.execute(
                        "DELETE FROM security_demerger_actions WHERE id = %s",
                        (action_id,),
                    )
                    validate_timelines(cursor, parent_id, resulting_id)
            return jsonify({"message": "demerger deleted", "demerger_action_id": action_id})
        except DemergerValidationError as error:
            return jsonify({"error": str(error), **error.details}), error.status
        except PsycopgError:
            current_app.logger.exception("Failed to delete demerger action")
            return jsonify({"error": "unable to delete demerger action"}), 400

    return bp
