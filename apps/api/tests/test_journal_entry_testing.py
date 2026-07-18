import json

import duckdb

from app.database import SCHEMA_SQL
from app.detectors.journal_entry_testing import detect_journal_entry_testing


def _connection():
    connection = duckdb.connect(":memory:")
    connection.execute(SCHEMA_SQL)
    return connection


def _insert_gl_line(
    connection,
    *,
    line_id,
    account,
    amount,
    is_credit,
    document,
    user,
    entry_number,
    entry_date,
    entry_time,
    booking_type="Auftragsabrechnung",
    booking_date="2025-12-31",
    entry_text=None,
):
    connection.execute(
        """
        INSERT INTO gl_lines (
            line_id, dossier_id, account, period, booking_type, is_credit,
            amount_eur, currency, entry_text, booking_date, document_number,
            user_id, entry_number, entry_date, entry_time, is_locked, source_id
        ) VALUES (?, 'test', ?, 'Periode 12', ?, ?, ?, 'EUR', ?, ?, ?, ?, ?, ?, ?, TRUE, ?)
        """,
        [
            line_id,
            account,
            booking_type,
            is_credit,
            amount,
            entry_text,
            booking_date,
            document,
            user,
            entry_number,
            entry_date,
            entry_time,
            line_id,
        ],
    )


def test_nighttime_bonus_invoice_is_high_and_maps_to_customer():
    connection = _connection()
    connection.execute(
        "INSERT INTO customers VALUES ('test', '800291', 'Alpen Technik', NULL, 'customer:800291')"
    )
    connection.execute(
        """
        INSERT INTO customer_ledger_entries VALUES (
            'cl:1', 'test', '800291', 'SI10073726', DATE '2025-12-31', NULL,
            650715.56, 'EUR', 'Sales', NULL, 'cl:1'
        )
        """
    )
    _insert_gl_line(
        connection,
        line_id="gl:1",
        account="230000",
        amount=650715.56,
        is_credit=False,
        document="SI10073726",
        user="BSP-U08",
        entry_number="5641597881",
        entry_date="2025-12-31",
        entry_time="03:19:49",
    )
    _insert_gl_line(
        connection,
        line_id="gl:2",
        account="440020-ZBONUS-800291",
        amount=-546819.80,
        is_credit=True,
        document="SI10073726",
        user="BSP-U08",
        entry_number="5641597881",
        entry_date="2025-12-31",
        entry_time="03:19:49",
    )

    assert detect_journal_entry_testing(connection, "test") == 1
    entity_type, entity_id, risk, rules_raw, evidence_raw = connection.execute(
        """
        SELECT entity_type, entity_id, risk, rule_ids_json, evidence_ids_json
        FROM candidates
        """
    ).fetchone()
    assert (entity_type, entity_id, risk) == ("customer", "800291", "HIGH")
    assert "NIGHT_TIME_ENTRY" in json.loads(rules_raw)
    assert {"cl:1", "customer:800291"}.issubset(json.loads(evidence_raw))


def test_unreleased_management_loan_is_high():
    connection = _connection()
    connection.execute(
        """
        INSERT INTO user_permissions (
            dossier_id, user_id, is_management, source_id
        ) VALUES ('test', 'BSP-U09', TRUE, 'perm:BSP-U09')
        """
    )
    connection.execute(
        """
        INSERT INTO journal_releases (
            dossier_id, entry_number, created_by, entered_date, entered_time,
            status, source_id
        ) VALUES (
            'test', '5641596001', 'BSP-U09', DATE '2025-12-30', TIME '22:47:12',
            'GEBUCHT OHNE FREIGABE', 'freigabe:5641596001'
        )
        """
    )
    _insert_gl_line(
        connection,
        line_id="gl:loan:1",
        account="260000",
        amount=3000000,
        is_credit=False,
        document="GJ001399",
        user="BSP-U09",
        entry_number="5641596001",
        entry_date="2025-12-30",
        entry_time="22:47:12",
        booking_type="Erstellte Journale",
        booking_date="2025-12-30",
        entry_text="Darlehen lt. GF",
    )
    _insert_gl_line(
        connection,
        line_id="gl:loan:2",
        account="274000",
        amount=-3000000,
        is_credit=True,
        document="GJ001399",
        user="BSP-U09",
        entry_number="5641596001",
        entry_date="2025-12-30",
        entry_time="22:47:12",
        booking_type="Erstellte Journale",
        booking_date="2025-12-30",
        entry_text="Darlehen lt. GF",
    )

    assert detect_journal_entry_testing(connection, "test") == 1
    entity_type, entity_id, risk, rules_raw = connection.execute(
        "SELECT entity_type, entity_id, risk, rule_ids_json FROM candidates"
    ).fetchone()
    assert (entity_type, entity_id, risk) == ("journal", "GJ001399", "HIGH")
    rules = json.loads(rules_raw)
    assert "NIGHT_TIME_ENTRY" in rules
    assert "BOOKED_WITHOUT_RELEASE" in rules
    assert "MANAGEMENT_MANUAL_POSTING" in rules


def test_posting_after_lock_date_is_high():
    connection = _connection()
    connection.execute(
        """
        INSERT INTO control_rules VALUES (
            'posting-lock-date', 'test', 'POSTING_LOCK_DATE', NULL,
            'Sperrdatum 15.01.2026', 'policy:posting-lock-date'
        )
        """
    )
    _insert_gl_line(
        connection,
        line_id="gl:late",
        account="260000",
        amount=1265920.32,
        is_credit=False,
        document="GJ001355",
        user="BSP-U02",
        entry_number="5641607598",
        entry_date="2026-01-21",
        entry_time="11:50:50",
        booking_type="Erstellte Journale",
        entry_text="Saldenbereinigung",
    )

    assert detect_journal_entry_testing(connection, "test") == 1
    risk, rules_raw = connection.execute(
        "SELECT risk, rule_ids_json FROM candidates"
    ).fetchone()
    assert risk == "HIGH"
    assert "POSTED_AFTER_LOCK_DATE" in json.loads(rules_raw)
