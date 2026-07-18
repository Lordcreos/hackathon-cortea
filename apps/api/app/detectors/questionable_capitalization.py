import json
from uuid import NAMESPACE_URL, uuid5

import duckdb


DETECTOR_NAME = "questionable_capitalization"

# Generic repair/maintenance vocabulary (DE/EN), per audit methodology — not case IDs.
REPAIR_TERMS = [
    "reparatur",
    "instandsetzung",
    "instandhaltung",
    "austausch",
    "generalüberhol",
    "überholung",
    "wartung",
    "repair",
    "maintenance",
    "replacement",
    "overhaul",
]


def _matches_repair_vocabulary(text: str | None) -> bool:
    if not text:
        return False
    lowered = text.lower()
    return any(term in lowered for term in REPAIR_TERMS)


def detect_questionable_capitalization(
    connection: duckdb.DuckDBPyConnection,
    dossier_id: str,
) -> int:
    acquisitions = connection.execute(
        """
        SELECT b.booking_id, b.asset_or_class, b.booking_date, b.document_number,
               b.amount_eur, b.asset_class, b.source_id,
               a.asset_name, a.source_id AS asset_source_id
        FROM asset_bookings b
        LEFT JOIN assets a
          ON a.dossier_id = b.dossier_id AND a.asset_id = b.asset_or_class
        WHERE b.dossier_id = ?
          AND lower(coalesce(b.booking_type, '')) IN ('acquisition', 'zugang')
          AND b.amount_eur > 0
        ORDER BY b.booking_date
        """,
        [dossier_id],
    ).fetchall()

    connection.execute(
        "DELETE FROM candidates WHERE dossier_id = ? AND detector = ?",
        [dossier_id, DETECTOR_NAME],
    )

    created = 0
    for (
        _,
        asset_id,
        booking_date,
        document_number,
        amount_eur,
        asset_class,
        booking_source_id,
        asset_name,
        asset_source_id,
    ) in acquisitions:
        name_match = _matches_repair_vocabulary(asset_name)
        if not name_match:
            continue

        rule_ids = ["ASSET_ADDITION_IN_PERIOD", "REPAIR_VOCABULARY_IN_ASSET_NAME"]
        evidence_ids = [booking_source_id]
        if asset_source_id:
            evidence_ids.append(asset_source_id)

        invoice_rows = []
        if document_number:
            invoice_rows = connection.execute(
                """
                SELECT source_id, entry_text, vendor_id
                FROM vendor_ledger_entries
                WHERE dossier_id = ? AND document_number = ? AND amount_eur < 0
                """,
                [dossier_id, document_number],
            ).fetchall()
            for invoice_source_id, entry_text, _vendor in invoice_rows:
                evidence_ids.append(invoice_source_id)
                if _matches_repair_vocabulary(entry_text):
                    if "REPAIR_VOCABULARY_IN_INVOICE_TEXT" not in rule_ids:
                        rule_ids.append("REPAIR_VOCABULARY_IN_INVOICE_TEXT")

        candidate_id = str(
            uuid5(NAMESPACE_URL, f"{dossier_id}:{DETECTOR_NAME}:{asset_id}:{document_number}")
        )
        risk = "HIGH" if "REPAIR_VOCABULARY_IN_INVOICE_TEXT" in rule_ids else "MEDIUM"
        calculated_values = {
            "asset_id": asset_id,
            "asset_name": asset_name,
            "asset_class": asset_class,
            "capitalized_amount_eur": float(amount_eur),
            "document_number": document_number,
            "total_eur": float(amount_eur),
        }

        connection.execute(
            """
            INSERT INTO candidates (
                candidate_id, dossier_id, detector, title, status, risk,
                entity_type, entity_id, event_date, rule_ids_json,
                evidence_ids_json, calculated_values_json
            ) VALUES (?, ?, ?, ?, 'NEW', ?, 'asset', ?, ?, ?, ?, ?)
            """,
            [
                candidate_id,
                dossier_id,
                DETECTOR_NAME,
                f"Repair-type cost capitalized: {asset_name or asset_id}",
                risk,
                asset_id,
                booking_date,
                json.dumps(rule_ids),
                json.dumps(evidence_ids),
                json.dumps(calculated_values),
            ],
        )
        created += 1

    return created
