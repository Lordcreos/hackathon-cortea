import json
from decimal import Decimal
from uuid import NAMESPACE_URL, uuid5

import duckdb


DETECTOR_NAME = "payment_splitting"


def detect_payment_splitting(
    connection: duckdb.DuckDBPyConnection,
    dossier_id: str,
) -> int:
    control = connection.execute(
        """
        SELECT threshold_eur
        FROM control_rules
        WHERE dossier_id = ? AND control_type = 'PAYMENT_SECOND_APPROVAL'
        ORDER BY control_id
        LIMIT 1
        """,
        [dossier_id],
    ).fetchone()
    if control is None:
        return 0

    threshold = Decimal(str(control[0]))
    lower_bound = threshold * Decimal("0.90")

    groups = connection.execute(
        """
        SELECT
            vendor_id,
            payment_date,
            coalesce(reference, '') AS payment_reference,
            count(*) AS payment_count,
            sum(amount_eur) AS total_eur,
            min(amount_eur) AS minimum_payment_eur,
            max(amount_eur) AS maximum_payment_eur
        FROM payments
        WHERE dossier_id = ?
          AND amount_eur >= ?
          AND amount_eur < ?
        GROUP BY vendor_id, payment_date, coalesce(reference, '')
        HAVING count(*) >= 2
           AND sum(amount_eur) >= ?
        ORDER BY total_eur DESC
        """,
        [dossier_id, lower_bound, threshold, threshold],
    ).fetchall()

    connection.execute(
        "DELETE FROM candidates WHERE dossier_id = ? AND detector = ?",
        [dossier_id, DETECTOR_NAME],
    )

    created = 0
    for (
        vendor_id,
        payment_date,
        reference,
        payment_count,
        total_eur,
        minimum_payment,
        maximum_payment,
    ) in groups:
        evidence_rows = connection.execute(
            """
            SELECT source_id
            FROM payments
            WHERE dossier_id = ?
              AND vendor_id = ?
              AND payment_date = ?
              AND coalesce(reference, '') = ?
              AND amount_eur >= ?
              AND amount_eur < ?
            ORDER BY amount_eur DESC, source_id
            """,
            [dossier_id, vendor_id, payment_date, reference, lower_bound, threshold],
        ).fetchall()
        evidence_ids = [row[0] for row in evidence_rows]
        evidence_ids.append("policy:payment-second-approval")

        vendor = connection.execute(
            "SELECT vendor_name FROM vendors WHERE dossier_id = ? AND vendor_id = ?",
            [dossier_id, vendor_id],
        ).fetchone()
        vendor_name = vendor[0] if vendor else vendor_id

        candidate_id = str(
            uuid5(
                NAMESPACE_URL,
                f"{dossier_id}:{DETECTOR_NAME}:{vendor_id}:{payment_date}:{reference}",
            )
        )
        risk = "HIGH" if payment_count >= 3 else "MEDIUM"
        rule_ids = [
            "SAME_VENDOR_AND_DATE",
            "MULTIPLE_PAYMENTS",
            "EACH_BELOW_APPROVAL_THRESHOLD",
            "AGGREGATE_ABOVE_APPROVAL_THRESHOLD",
        ]
        if reference:
            rule_ids.append("COMMON_PAYMENT_REFERENCE")

        calculated_values = {
            "payment_count": payment_count,
            "total_eur": float(total_eur),
            "minimum_payment_eur": float(minimum_payment),
            "maximum_payment_eur": float(maximum_payment),
            "approval_threshold_eur": float(threshold),
            "payment_reference": reference or None,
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
                f"Potential split payments to {vendor_name}",
                risk,
                vendor_id,
                payment_date,
                json.dumps(rule_ids),
                json.dumps(evidence_ids),
                json.dumps(calculated_values),
            ],
        )
        created += 1

    return created

