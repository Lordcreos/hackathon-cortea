import json
from uuid import NAMESPACE_URL, uuid5

import duckdb


DETECTOR_NAME = "fictitious_vendor"

VENDOR_CREATION_FIELD_PATTERNS = ["neuanlage%", "%angelegt%", "%created%", "%creation%"]


def detect_fictitious_vendor(
    connection: duckdb.DuckDBPyConnection,
    dossier_id: str,
) -> int:
    creations = connection.execute(
        """
        SELECT change_id, account_id, account_name, change_date, changed_by, approved_by, source_id
        FROM master_data_changes
        WHERE dossier_id = ?
          AND lower(record_type) IN ('kreditor', 'vendor', 'creditor')
          AND (lower(field) LIKE ? OR lower(field) LIKE ? OR lower(field) LIKE ? OR lower(field) LIKE ?)
        ORDER BY change_date
        """,
        [dossier_id, *VENDOR_CREATION_FIELD_PATTERNS],
    ).fetchall()

    connection.execute(
        "DELETE FROM candidates WHERE dossier_id = ? AND detector = ?",
        [dossier_id, DETECTOR_NAME],
    )

    created = 0
    for _, vendor_id, vendor_name, change_date, changed_by, approved_by, mdc_source_id in creations:
        rule_ids: list[str] = ["VENDOR_CREATED_DURING_PERIOD"]
        evidence_ids: list[str] = [mdc_source_id]

        if changed_by and approved_by and changed_by == approved_by:
            rule_ids.append("CREATOR_EQUALS_APPROVER")

        permission = connection.execute(
            """
            SELECT can_post, can_run_payments, can_create_vendor, source_id
            FROM user_permissions
            WHERE dossier_id = ? AND user_id = ?
            """,
            [dossier_id, changed_by],
        ).fetchone()
        if permission and permission[0] and permission[1] and permission[2]:
            rule_ids.append("INCOMPATIBLE_PERMISSIONS")
            evidence_ids.append(permission[3])

        invoices = connection.execute(
            """
            SELECT source_id, amount_eur, entry_text, booking_date
            FROM vendor_ledger_entries
            WHERE dossier_id = ? AND vendor_id = ? AND amount_eur < 0
              AND lower(coalesce(entry_text, '')) NOT LIKE '%saldenvortrag%'
            ORDER BY booking_date
            """,
            [dossier_id, vendor_id],
        ).fetchall()

        receipt_count = connection.execute(
            "SELECT count(*) FROM goods_receipts WHERE dossier_id = ? AND vendor_id = ?",
            [dossier_id, vendor_id],
        ).fetchone()[0]
        if invoices and receipt_count == 0:
            rule_ids.append("NO_GOODS_RECEIPTS")

        prior_activity = connection.execute(
            """
            SELECT count(*) FROM vendor_ledger_entries
            WHERE dossier_id = ? AND vendor_id = ? AND booking_date < ?
            """,
            [dossier_id, vendor_id, change_date],
        ).fetchone()[0]
        if prior_activity == 0:
            rule_ids.append("NO_PRIOR_ACTIVITY")

        if invoices and all(abs(invoice[1]) % 10 == 0 for invoice in invoices):
            rule_ids.append("ROUND_AMOUNT_INVOICES")

        # New vendors are common; only escalate when a hard control breach exists.
        hard_rules = {"CREATOR_EQUALS_APPROVER", "NO_GOODS_RECEIPTS"}
        if not hard_rules.intersection(rule_ids):
            continue
        if len(rule_ids) < 3:
            continue

        evidence_ids.extend(invoice[0] for invoice in invoices)

        total_invoiced = sum(abs(invoice[1]) for invoice in invoices)
        candidate_id = str(
            uuid5(NAMESPACE_URL, f"{dossier_id}:{DETECTOR_NAME}:{vendor_id}")
        )
        risk = "HIGH" if len(rule_ids) >= 4 else "MEDIUM"
        calculated_values = {
            "vendor_created": str(change_date),
            "created_by": changed_by,
            "approved_by": approved_by,
            "invoice_count": len(invoices),
            "total_invoiced_eur": float(total_invoiced),
            "goods_receipt_count": receipt_count,
        }

        connection.execute(
            """
            INSERT INTO candidates (
                candidate_id, dossier_id, detector, title, status, risk,
                entity_type, entity_id, event_date, rule_ids_json,
                evidence_ids_json, calculated_values_json
            ) VALUES (?, ?, ?, ?, 'NEW', ?, 'vendor', ?, ?, ?, ?, ?)
            """,
            [
                candidate_id,
                dossier_id,
                DETECTOR_NAME,
                f"Potentially fictitious vendor {vendor_name or vendor_id}",
                risk,
                vendor_id,
                change_date,
                json.dumps(rule_ids),
                json.dumps(evidence_ids),
                json.dumps(calculated_values),
            ],
        )
        created += 1

    return created
