"""Unit tests for security demerger API validation and DB-free routes."""

import unittest
from datetime import date
from decimal import Decimal
from unittest.mock import Mock

from flask import Flask

from demerger_api import (
    DemergerValidationError,
    _calculate_values,
    _parse_payload,
    create_security_demerger_blueprint,
)


class SecurityDemergerPayloadTests(unittest.TestCase):
    def setUp(self):
        self.payload = {
            "parent_account_security_id": 10,
            "resulting_account_security_id": 20,
            "transaction_date": "2026-12-27",
            "parent_shares": "1",
            "resulting_shares": "10",
            "cost_allocation_percent": "13.5100",
            "reference": "DEMERGER-001",
            "notes": "Official allocation",
        }

    def test_valid_payload_is_normalized(self):
        result = _parse_payload(self.payload)
        self.assertEqual(result["parent_id"], 10)
        self.assertEqual(result["resulting_id"], 20)
        self.assertEqual(result["transaction_date"], date(2026, 12, 27))
        self.assertEqual(result["parent_shares"], Decimal("1.000000"))
        self.assertEqual(result["resulting_shares"], Decimal("10.000000"))
        self.assertEqual(result["cost_allocation_percent"], Decimal("13.5100"))
        self.assertEqual(result["reference"], "DEMERGER-001")

    def test_reference_is_trimmed_and_optional_fields_can_be_null(self):
        self.payload["reference"] = "  DEMERGER-001  "
        self.payload["notes"] = None
        result = _parse_payload(self.payload)
        self.assertEqual(result["reference"], "DEMERGER-001")
        self.assertIsNone(result["notes"])

    def test_rejects_non_object_payload(self):
        with self.assertRaises(DemergerValidationError):
            _parse_payload(None)

    def test_rejects_missing_or_invalid_relationship_ids(self):
        for value in (None, 0, -1, True, "1.5", "abc"):
            with self.subTest(value=value):
                payload = dict(self.payload, parent_account_security_id=value)
                with self.assertRaises(DemergerValidationError):
                    _parse_payload(payload)

    def test_rejects_same_parent_and_resulting_relationship(self):
        payload = dict(self.payload, resulting_account_security_id=10)
        with self.assertRaisesRegex(DemergerValidationError, "must differ"):
            _parse_payload(payload)

    def test_rejects_invalid_date(self):
        for value in (None, "", "2026-02-30", "27-12-2026"):
            with self.subTest(value=value):
                payload = dict(self.payload, transaction_date=value)
                with self.assertRaises(DemergerValidationError):
                    _parse_payload(payload)

    def test_rejects_non_positive_share_ratio(self):
        for field in ("parent_shares", "resulting_shares"):
            for value in ("0", "-1"):
                with self.subTest(field=field, value=value):
                    payload = dict(self.payload, **{field: value})
                    with self.assertRaises(DemergerValidationError):
                        _parse_payload(payload)

    def test_rejects_invalid_cost_allocation_percentage(self):
        for value in ("0", "-0.01", "100.0001", "NaN", "Infinity", "abc"):
            with self.subTest(value=value):
                payload = dict(self.payload, cost_allocation_percent=value)
                with self.assertRaises(DemergerValidationError):
                    _parse_payload(payload)

    def test_rejects_missing_numeric_fields(self):
        for field in ("parent_shares", "resulting_shares", "cost_allocation_percent"):
            payload = dict(self.payload)
            payload.pop(field)
            with self.subTest(field=field):
                with self.assertRaises(DemergerValidationError):
                    _parse_payload(payload)

    def test_resulting_quantity_override_is_optional_and_normalized(self):
        for value in (None, ""):
            payload = dict(self.payload, resulting_quantity_override=value)
            self.assertIsNone(_parse_payload(payload)["resulting_quantity_override"])

        payload = dict(self.payload, resulting_quantity_override="12")
        self.assertEqual(
            _parse_payload(payload)["resulting_quantity_override"],
            Decimal("12.000000"),
        )

    def test_rejects_invalid_resulting_quantity_override(self):
        for value in ("0", "-1", "NaN", "Infinity", "-Infinity", "abc"):
            with self.subTest(value=value):
                payload = dict(self.payload, resulting_quantity_override=value)
                with self.assertRaises(DemergerValidationError):
                    _parse_payload(payload)

    def test_calculation_uses_override_when_fractional_entitlement_is_excluded(self):
        data = _parse_payload(dict(
            self.payload, parent_shares="10", resulting_shares="1",
            resulting_quantity_override="12"
        ))
        allocated, quantity = _calculate_values(
            {
                "quantity_held": Decimal("125"),
                "cost_basis": Decimal("30002.13775"),
            },
            data,
        )
        self.assertEqual(allocated, Decimal("4053.29"))
        self.assertEqual(quantity, Decimal("12.000000"))

    def test_calculation_uses_ratio_when_override_is_omitted_or_null(self):
        for override in (None, ""):
            with self.subTest(override=override):
                payload = dict(
                    self.payload, parent_shares="10", resulting_shares="1"
                )
                if override is not None:
                    payload["resulting_quantity_override"] = override
                data = _parse_payload(payload)
                _, quantity = _calculate_values(
                    {
                        "quantity_held": Decimal("125"),
                        "cost_basis": Decimal("30002.13775"),
                    },
                    data,
                )
                self.assertEqual(quantity, Decimal("12.500000"))

    def test_calculation_rejects_override_above_ratio_entitlement(self):
        data = _parse_payload(
            dict(
                self.payload, parent_shares="10", resulting_shares="1",
                resulting_quantity_override="12.500001"
            )
        )
        with self.assertRaisesRegex(
            DemergerValidationError, "cannot exceed the ratio-derived entitlement"
        ):
            _calculate_values(
                {
                    "quantity_held": Decimal("125"),
                    "cost_basis": Decimal("30002.13775"),
                },
                data,
            )

    def test_calculation_accepts_override_equal_to_ratio_entitlement(self):
        data = _parse_payload(
            dict(
                self.payload, parent_shares="10", resulting_shares="1",
                resulting_quantity_override="12.5"
            )
        )
        _, quantity = _calculate_values(
            {
                "quantity_held": Decimal("125"),
                "cost_basis": Decimal("30002.13775"),
            },
            data,
        )
        self.assertEqual(quantity, Decimal("12.500000"))

    def test_rejects_invalid_reference_and_notes_types(self):
        for field in ("reference", "notes"):
            payload = dict(self.payload, **{field: 123})
            with self.subTest(field=field):
                with self.assertRaises(DemergerValidationError):
                    _parse_payload(payload)

    def test_rejects_overlong_reference(self):
        payload = dict(self.payload, reference="x" * 201)
        with self.assertRaisesRegex(DemergerValidationError, "200 characters"):
            _parse_payload(payload)


class SecurityDemergerRouteTests(unittest.TestCase):
    def setUp(self):
        self.connection_factory = Mock(side_effect=AssertionError("DB must not be called"))
        app = Flask(__name__)
        app.register_blueprint(create_security_demerger_blueprint(self.connection_factory))
        app.testing = True
        self.client = app.test_client()

    def test_routes_are_registered(self):
        rules = {}
        for rule in self.client.application.url_map.iter_rules():
            rules.setdefault(rule.rule, set()).update(rule.methods)
        self.assertIn("POST", rules["/api/manage/security-demerger-actions"])
        self.assertIn("PUT", rules["/api/manage/security-demerger-actions/<int:action_id>"])
        self.assertIn("DELETE", rules["/api/manage/security-demerger-actions/<int:action_id>"])
        self.assertIn("GET", rules["/api/manage/security-transaction-events"])

    def test_create_rejects_invalid_payload_without_database_access(self):
        response = self.client.post(
            "/api/manage/security-demerger-actions",
            json={"parent_account_security_id": 10},
        )
        self.assertEqual(response.status_code, 400)
        self.assertIn("error", response.json)
        self.connection_factory.assert_not_called()

    def test_update_rejects_invalid_payload_without_database_access(self):
        response = self.client.put(
            "/api/manage/security-demerger-actions/1",
            json={"parent_account_security_id": 10},
        )
        self.assertEqual(response.status_code, 400)
        self.connection_factory.assert_not_called()

    def test_events_reject_invalid_pagination_without_database_access(self):
        for query in ("page=0", "page_size=0", "page_size=101"):
            with self.subTest(query=query):
                response = self.client.get(
                    "/api/manage/security-transaction-events?" + query
                )
                self.assertEqual(response.status_code, 400)
        self.connection_factory.assert_not_called()

    def test_events_reject_unsupported_transaction_type_without_database_access(self):
        response = self.client.get(
            "/api/manage/security-transaction-events?transaction_type=UNKNOWN"
        )
        self.assertEqual(response.status_code, 400)
        self.connection_factory.assert_not_called()


if __name__ == "__main__":
    unittest.main()
