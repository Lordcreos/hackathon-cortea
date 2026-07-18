import json

import duckdb

from app.database import SCHEMA_SQL
from app.detectors.questionable_capitalization import detect_questionable_capitalization


def _connection():
    connection = duckdb.connect(":memory:")
    connection.execute(SCHEMA_SQL)
    return connection


def _seed_asset(connection, asset_id, name, doc, amount):
    connection.execute(
        "INSERT INTO assets VALUES ('test', ?, ?, '040000', 'Tangible', 'Aktiv', ?)",
        [asset_id, name, f"asset:{asset_id}"],
    )
    connection.execute(
        """
        INSERT INTO asset_bookings VALUES (
            ?, 'test', ?, DATE '2025-03-04', ?, ?, 'Acquisition', '040000', ?
        )
        """,
        [f"ab:{asset_id}", asset_id, doc, amount, f"ab:{asset_id}"],
    )


def test_flags_repair_named_asset_addition():
    connection = _connection()
    _seed_asset(connection, "A-1", "Reparatur Pumpe Halle 1", "DOC-9", 34000)
    connection.execute(
        """
        INSERT INTO vendor_ledger_entries VALUES (
            'vl:9', 'test', 'V-7', 'DOC-9', DATE '2025-03-04',
            'Reparatur Pumpe lt. Auftrag', -34000, 'EUR', 'vl:9'
        )
        """
    )

    assert detect_questionable_capitalization(connection, "test") == 1
    row = connection.execute(
        "SELECT entity_id, risk, rule_ids_json, evidence_ids_json FROM candidates"
    ).fetchone()
    assert row[0] == "A-1"
    assert row[1] == "HIGH"
    assert "REPAIR_VOCABULARY_IN_INVOICE_TEXT" in json.loads(row[2])
    assert "vl:9" in json.loads(row[3])


def test_ignores_genuine_capital_investment():
    connection = _connection()
    _seed_asset(connection, "A-2", "Produktionslinie Typ X", "DOC-10", 480000)

    assert detect_questionable_capitalization(connection, "test") == 0
