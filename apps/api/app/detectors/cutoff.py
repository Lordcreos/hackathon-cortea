import json
from uuid import NAMESPACE_URL, uuid5

import duckdb


DETECTOR_NAME = "cutoff"

ACCRUAL_TERMS = ["rückstellung", "abgrenzung", "accrual", "provision"]


def detect_cutoff(
    connection: duckdb.DuckDBPyConnection,
    dossier_id: str,
) -> int:
    year_end_row = connection.execute(
        "SELECT max(booking_date) FROM gl_lines WHERE dossier_id = ?",
        [dossier_id],
    ).fetchone()
    year_end = year_end_row[0] if year_end_row else None
    if year_end is None:
        return 0

    invoices = connection.execute(
        """
        SELECT invoice_id, invoice_number, vendor_id, vendor_name, invoice_date,
               service_date, amount_eur, note, source_id
        FROM subsequent_invoices
        WHERE dossier_id = ?
          AND service_date <= ?
          AND invoice_date > ?
        ORDER BY invoice_date
        """,
        [dossier_id, year_end, year_end],
    ).fetchall()

    connection.execute(
        "DELETE FROM candidates WHERE dossier_id = ? AND detector = ?",
        [dossier_id, DETECTOR_NAME],
    )

    accrual_like = " OR ".join(
        "lower(coalesce(entry_text, '')) LIKE ?" for _ in ACCRUAL_TERMS
    )
    created = 0
    for (
        _,
        invoice_number,
        vendor_id,
        vendor_name,
        invoice_date,
        service_date,
        amount_eur,
        note,
        invoice_source_id,
    ) in invoices:
        rule_ids = ["SERVICE_BEFORE_YEAR_END", "INVOICE_POSTED_AFTER_YEAR_END"]
        evidence_ids = [invoice_source_id]

        receipt = connection.execute(
            """
            SELECT source_id, receipt_number, note
            FROM goods_receipts
            WHERE dossier_id = ? AND vendor_id = ? AND amount_eur = ?
              AND receipt_date <= ?
            ORDER BY receipt_date DESC
            LIMIT 1
            """,
            [dossier_id, vendor_id, amount_eur, year_end],
        ).fetchone()
        if receipt:
            rule_ids.append("GOODS_RECEIPT_BEFORE_YEAR_END")
            evidence_ids.append(receipt[0])
            if receipt[2] and "offen" in receipt[2].lower():
                rule_ids.append("RECEIPT_MARKED_INVOICE_OPEN")

        # Invoice-level accrual search: same amount in an accrual-worded 2025 posting,
        # or any 2025 line referencing the invoice number.
        accrual = connection.execute(
            f"""
            SELECT source_id FROM gl_lines
            WHERE dossier_id = ? AND booking_date <= ?
              AND (
                    coalesce(document_number, '') = ?
                 OR coalesce(reference, '') = ?
                 OR (abs(amount_eur) = ? AND ({accrual_like}))
              )
            LIMIT 1
            """,
            [
                dossier_id,
                year_end,
                invoice_number,
                invoice_number,
                amount_eur,
                *[f"%{term}%" for term in ACCRUAL_TERMS],
            ],
        ).fetchone()
        if accrual is None:
            rule_ids.append("NO_MATCHING_ACCRUAL")
        else:
            continue  # individually accrued: not a cut-off candidate

        candidate_id = str(
            uuid5(NAMESPACE_URL, f"{dossier_id}:{DETECTOR_NAME}:{invoice_number}")
        )
        risk = "HIGH" if "GOODS_RECEIPT_BEFORE_YEAR_END" in rule_ids else "MEDIUM"
        calculated_values = {
            "invoice_number": invoice_number,
            "vendor_id": vendor_id,
            "vendor_name": vendor_name,
            "invoice_date": str(invoice_date),
            "service_date": str(service_date),
            "year_end": str(year_end),
            "amount_eur": float(amount_eur),
            "total_eur": float(amount_eur),
            "note": note,
        }

        connection.execute(
            """
            INSERT INTO candidates (
                candidate_id, dossier_id, detector, title, status, risk,
                entity_type, entity_id, event_date, rule_ids_json,
                evidence_ids_json, calculated_values_json
            ) VALUES (?, ?, ?, ?, 'NEW', ?, 'invoice', ?, ?, ?, ?, ?)
            """,
            [
                candidate_id,
                dossier_id,
                DETECTOR_NAME,
                f"Unaccrued prior-period cost: {invoice_number} ({vendor_name or vendor_id})",
                risk,
                invoice_number,
                invoice_date,
                json.dumps(rule_ids),
                json.dumps(evidence_ids),
                json.dumps(calculated_values),
            ],
        )
        created += 1

    return created
