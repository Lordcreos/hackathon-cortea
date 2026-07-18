import json
from typing import Any

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel, Field

from app.contracts import Evidence
from app.database import database_connection
from app.services.evidence import fetch_evidence


router = APIRouter(prefix="/api/tools", tags=["agent-tools"])


def _rows(connection, sql: str, params: list[Any]) -> list[dict[str, Any]]:
    cursor = connection.execute(sql, params)
    columns = [description[0] for description in cursor.description]
    results = []
    for row in cursor.fetchall():
        record: dict[str, Any] = {}
        for column, value in zip(columns, row):
            if hasattr(value, "isoformat"):
                value = value.isoformat()
            elif value is not None and type(value).__name__ == "Decimal":
                value = float(value)
            record[column] = value
        results.append(record)
    return results


def _vendor_profile(connection, dossier_id: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    return _rows(
        connection,
        """
        SELECT vendor_id, vendor_name, vat_id, source_id
        FROM vendors WHERE dossier_id = ? AND vendor_id = ?
        """,
        [dossier_id, params["vendor_id"]],
    )


def _vendor_activity(connection, dossier_id: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    return _rows(
        connection,
        """
        SELECT vendor_id, document_number, booking_date, entry_text, amount_eur, currency, source_id
        FROM vendor_ledger_entries
        WHERE dossier_id = ? AND vendor_id = ?
        ORDER BY booking_date
        """,
        [dossier_id, params["vendor_id"]],
    )


def _goods_receipts_for_vendor(
    connection, dossier_id: str, params: dict[str, Any]
) -> list[dict[str, Any]]:
    return _rows(
        connection,
        """
        SELECT receipt_number, receipt_date, invoice_number, vendor_id, vendor_name,
               amount_eur, note, source_id
        FROM goods_receipts
        WHERE dossier_id = ? AND vendor_id = ?
        ORDER BY receipt_date
        """,
        [dossier_id, params["vendor_id"]],
    )


def _user_permissions(connection, dossier_id: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    return _rows(
        connection,
        """
        SELECT user_id, department, can_post, can_release_journal, can_run_payments,
               can_create_vendor, can_manage_periods, is_sysadmin, is_management, note, source_id
        FROM user_permissions
        WHERE dossier_id = ? AND user_id = ?
        """,
        [dossier_id, params["user_id"]],
    )


def _master_data_history(
    connection, dossier_id: str, params: dict[str, Any]
) -> list[dict[str, Any]]:
    return _rows(
        connection,
        """
        SELECT change_date, record_type, account_id, account_name, field, old_value,
               new_value, changed_by, approved_by, approved, source_id
        FROM master_data_changes
        WHERE dossier_id = ? AND account_id = ?
        ORDER BY change_date
        """,
        [dossier_id, params["account_id"]],
    )


def _asset_detail(connection, dossier_id: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    asset = _rows(
        connection,
        """
        SELECT asset_id, asset_name, asset_class, asset_type, status, source_id
        FROM assets WHERE dossier_id = ? AND asset_id = ?
        """,
        [dossier_id, params["asset_id"]],
    )
    bookings = _rows(
        connection,
        """
        SELECT asset_or_class, booking_date, document_number, amount_eur,
               booking_type, asset_class, source_id
        FROM asset_bookings
        WHERE dossier_id = ? AND asset_or_class = ?
        ORDER BY booking_date
        """,
        [dossier_id, params["asset_id"]],
    )
    return asset + bookings


def _accrual_search(connection, dossier_id: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    term = str(params.get("term", "")).lower()
    amount = params.get("amount_eur")
    conditions = ["dossier_id = ?"]
    values: list[Any] = [dossier_id]
    if term:
        conditions.append("lower(coalesce(entry_text, '')) LIKE ?")
        values.append(f"%{term}%")
    if amount is not None:
        conditions.append("abs(amount_eur) = ?")
        values.append(amount)
    if len(conditions) == 1:
        conditions.append(
            "(lower(coalesce(entry_text, '')) LIKE '%rückstellung%'"
            " OR lower(coalesce(entry_text, '')) LIKE '%abgrenzung%'"
            " OR lower(coalesce(entry_text, '')) LIKE '%accrual%')"
        )
    return _rows(
        connection,
        f"""
        SELECT account, booking_type, amount_eur, entry_text, booking_date,
               document_number, reference, user_id, source_id
        FROM gl_lines
        WHERE {" AND ".join(conditions)}
        ORDER BY booking_date
        LIMIT 100
        """,
        values,
    )


def _peer_vendors(connection, dossier_id: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    return _rows(
        connection,
        """
        SELECT m.change_date, m.account_id, m.account_name, m.changed_by, m.approved_by,
               m.source_id,
               (SELECT count(*) FROM goods_receipts g
                 WHERE g.dossier_id = m.dossier_id AND g.vendor_id = m.account_id) AS goods_receipt_count,
               (SELECT count(*) FROM vendor_ledger_entries v
                 WHERE v.dossier_id = m.dossier_id AND v.vendor_id = m.account_id
                   AND v.amount_eur < 0) AS invoice_count
        FROM master_data_changes m
        WHERE m.dossier_id = ?
          AND lower(m.record_type) IN ('kreditor', 'vendor', 'creditor')
          AND lower(m.field) LIKE 'neuanlage%'
          AND m.account_id <> ?
        ORDER BY m.change_date
        """,
        [dossier_id, params.get("vendor_id", "")],
    )


def _control_rule(connection, dossier_id: str, params: dict[str, Any]) -> list[dict[str, Any]]:
    return _rows(
        connection,
        """
        SELECT control_id, control_type, threshold_eur, description, source_id
        FROM control_rules WHERE dossier_id = ?
        ORDER BY control_id
        """,
        [dossier_id],
    )


AUDIT_TESTS = {
    "vendor_profile": (_vendor_profile, ["vendor_id"]),
    "vendor_activity": (_vendor_activity, ["vendor_id"]),
    "goods_receipts_for_vendor": (_goods_receipts_for_vendor, ["vendor_id"]),
    "user_permissions": (_user_permissions, ["user_id"]),
    "master_data_history": (_master_data_history, ["account_id"]),
    "asset_detail": (_asset_detail, ["asset_id"]),
    "accrual_search": (_accrual_search, []),
    "peer_vendors": (_peer_vendors, []),
    "control_rule": (_control_rule, []),
}


class AuditTestRequest(BaseModel):
    test_name: str
    dossier_id: str
    parameters: dict[str, Any] = Field(default_factory=dict)


class AuditTestResult(BaseModel):
    test_name: str
    row_count: int
    rows: list[dict[str, Any]]


@router.post("/run_audit_test", response_model=AuditTestResult)
def run_audit_test(request: AuditTestRequest) -> AuditTestResult:
    entry = AUDIT_TESTS.get(request.test_name)
    if entry is None:
        raise HTTPException(
            status_code=400,
            detail=f"Unknown test '{request.test_name}'. Valid tests: {sorted(AUDIT_TESTS)}",
        )
    runner, required = entry
    missing = [name for name in required if name not in request.parameters]
    if missing:
        raise HTTPException(
            status_code=400,
            detail=f"Test '{request.test_name}' requires parameters: {missing}",
        )
    with database_connection(read_only=True) as connection:
        rows = runner(connection, request.dossier_id, request.parameters)
    return AuditTestResult(test_name=request.test_name, row_count=len(rows), rows=rows)


@router.get("/candidates/{candidate_id}")
def tool_candidate(candidate_id: str) -> dict[str, Any]:
    with database_connection(read_only=True) as connection:
        row = connection.execute(
            """
            SELECT candidate_id, dossier_id, detector, title, status, risk,
                   entity_type, entity_id, event_date, rule_ids_json,
                   evidence_ids_json, calculated_values_json
            FROM candidates WHERE candidate_id = ?
            """,
            [candidate_id],
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Candidate not found")
    return {
        "candidate_id": row[0],
        "dossier_id": row[1],
        "detector": row[2],
        "title": row[3],
        "status": row[4],
        "risk": row[5],
        "entity_type": row[6],
        "entity_id": row[7],
        "event_date": row[8].isoformat() if row[8] else None,
        "rule_ids": json.loads(row[9]),
        "evidence_ids": json.loads(row[10]),
        "calculated_values": json.loads(row[11]),
    }


@router.get("/sources/{source_id:path}", response_model=Evidence)
def tool_source(source_id: str) -> Evidence:
    with database_connection(read_only=True) as connection:
        evidence = fetch_evidence(connection, [source_id])
    if source_id not in evidence:
        raise HTTPException(status_code=404, detail="Source not found")
    return evidence[source_id]


@router.get("/entities/{entity_id}/transactions")
def tool_entity_transactions(entity_id: str, dossier_id: str) -> dict[str, Any]:
    with database_connection(read_only=True) as connection:
        ledger = _vendor_activity(connection, dossier_id, {"vendor_id": entity_id})
        payments = _rows(
            connection,
            """
            SELECT payment_id, vendor_id, payment_date, amount_eur, reference,
                   document_number, user_id, source_id
            FROM payments
            WHERE dossier_id = ? AND vendor_id = ?
            ORDER BY payment_date
            """,
            [dossier_id, entity_id],
        )
    return {"entity_id": entity_id, "ledger_entries": ledger, "payments": payments}
