import json

import duckdb

from app.database import SCHEMA_SQL
from app.detectors.cutoff import detect_cutoff


def _connection():
    connection = duckdb.connect(":memory:")
    connection.execute(SCHEMA_SQL)
    connection.execute(
        """
        INSERT INTO gl_lines (
            line_id, dossier_id, account, period, booking_type, is_credit,
            amount_eur, currency, entry_text, booking_date, document_number,
            reference, user_id, source_id
        ) VALUES (
            'gl:1', 'test', '400000', 'Periode 12', 'Kreditorenrechnung', FALSE,
            5000, 'EUR', 'Normalbuchung', DATE '2025-12-31', 'DOC-X', NULL, 'U-2', 'gl:1'
        )
        """
    )
    return connection


def _seed_invoice(connection, invoice_id, number, vendor, invoice_date, service_date, amount):
    connection.execute(
        """
        INSERT INTO subsequent_invoices VALUES (
            ?, 'test', ?, 'Rechnung', ?, 'Vendor GmbH', ?, ?, ?, 'EUR', 'Dez 2025', ?
        )
        """,
        [invoice_id, number, vendor, invoice_date, service_date, amount, invoice_id],
    )


def test_flags_unaccrued_prior_period_invoice():
    connection = _connection()
    _seed_invoice(
        connection, "fj:2", "INV-100", "V-1", "2026-01-15", "2025-12-20", 22000
    )
    connection.execute(
        """
        INSERT INTO goods_receipts VALUES (
            'we:5', 'test', 'WE-5', DATE '2025-12-20', NULL, 'V-1',
            'Vendor GmbH', 22000, 'Dez-Lieferung, Rechnung offen', 'we:5'
        )
        """
    )

    assert detect_cutoff(connection, "test") == 1
    row = connection.execute(
        "SELECT entity_id, risk, rule_ids_json FROM candidates"
    ).fetchone()
    assert row[0] == "INV-100"
    assert row[1] == "HIGH"
    rules = json.loads(row[2])
    assert "NO_MATCHING_ACCRUAL" in rules
    assert "RECEIPT_MARKED_INVOICE_OPEN" in rules


def test_skips_individually_accrued_invoice():
    connection = _connection()
    _seed_invoice(
        connection, "fj:3", "INV-200", "V-2", "2026-01-10", "2025-12-15", 15000
    )
    connection.execute(
        """
        INSERT INTO gl_lines (
            line_id, dossier_id, account, period, booking_type, is_credit,
            amount_eur, currency, entry_text, booking_date, document_number,
            reference, user_id, source_id
        ) VALUES (
            'gl:2', 'test', '677000', 'Periode 12', 'Erstellte Journale', FALSE,
            15000, 'EUR', 'Rückstellung offene Rechnung Dez', DATE '2025-12-31',
            'GJ-1', NULL, 'U-2', 'gl:2'
        )
        """
    )

    assert detect_cutoff(connection, "test") == 0


def test_skips_invoice_for_current_period_service():
    connection = _connection()
    _seed_invoice(
        connection, "fj:4", "INV-300", "V-3", "2026-01-08", "2026-01-05", 9000
    )

    assert detect_cutoff(connection, "test") == 0
