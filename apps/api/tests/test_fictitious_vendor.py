import json

import duckdb

from app.database import SCHEMA_SQL
from app.detectors.fictitious_vendor import detect_fictitious_vendor


def _connection():
    connection = duckdb.connect(":memory:")
    connection.execute(SCHEMA_SQL)
    return connection


def _seed_vendor_creation(connection, vendor_id, changed_by, approved_by, mdc_id):
    connection.execute(
        """
        INSERT INTO master_data_changes VALUES (
            ?, 'test', DATE '2025-05-12', 'Kreditor', ?, 'Some Vendor',
            'Neuanlage Kreditor', NULL, 'angelegt', ?, ?, TRUE, ?
        )
        """,
        [mdc_id, vendor_id, changed_by, approved_by, mdc_id],
    )


def _seed_invoice(connection, vendor_id, entry_id, amount):
    connection.execute(
        """
        INSERT INTO vendor_ledger_entries VALUES (
            ?, 'test', ?, 'INV-1', DATE '2025-06-01', 'Beratung', ?, 'EUR', ?
        )
        """,
        [entry_id, vendor_id, amount, entry_id],
    )


def test_flags_self_approved_vendor_without_receipts():
    connection = _connection()
    _seed_vendor_creation(connection, "V-BAD", "U-1", "U-1", "mdc:1")
    _seed_invoice(connection, "V-BAD", "vl:1", -50000)
    connection.execute(
        """
        INSERT INTO user_permissions VALUES (
            'test', 'U-1', 'Einkauf', TRUE, FALSE, TRUE, TRUE, FALSE, FALSE, FALSE,
            NULL, 'perm:U-1'
        )
        """
    )

    assert detect_fictitious_vendor(connection, "test") == 1
    row = connection.execute(
        "SELECT entity_id, risk, rule_ids_json FROM candidates"
    ).fetchone()
    assert row[0] == "V-BAD"
    assert row[1] == "HIGH"
    rules = json.loads(row[2])
    assert "CREATOR_EQUALS_APPROVER" in rules
    assert "NO_GOODS_RECEIPTS" in rules
    assert "INCOMPATIBLE_PERMISSIONS" in rules


def test_ignores_four_eyes_vendor_with_goods_receipts():
    connection = _connection()
    _seed_vendor_creation(connection, "V-OK", "U-1", "U-2", "mdc:2")
    _seed_invoice(connection, "V-OK", "vl:2", -40000)
    connection.execute(
        """
        INSERT INTO goods_receipts VALUES (
            'we:1', 'test', 'WE-1', DATE '2025-06-02', 'INV-1', 'V-OK',
            'Honest Vendor', 40000, 'Material', 'we:1'
        )
        """
    )

    assert detect_fictitious_vendor(connection, "test") == 0
