import json
from uuid import NAMESPACE_URL, uuid5

from fastapi import APIRouter, HTTPException

from app.contracts import Finding, FindingDraft
from app.database import WRITE_LOCK, database_connection
from app.guardrails.evidence import EvidenceGuardError, validate_finding
from app.services.evidence import fetch_evidence


router = APIRouter(prefix="/api/findings", tags=["findings"])

_STATUS_TO_CANDIDATE = {
    "CORROBORATED": "PROMOTED",
    "PROVEN": "PROMOTED",
    "REJECTED": "REJECTED",
    "INDICATION": "INVESTIGATING",
}


@router.post("", response_model=Finding)
def create_finding(draft: FindingDraft) -> Finding:
    with WRITE_LOCK, database_connection() as connection:
        candidate = connection.execute(
            "SELECT dossier_id FROM candidates WHERE candidate_id = ?",
            [draft.candidate_id],
        ).fetchone()
        if candidate is None:
            raise HTTPException(status_code=404, detail="Candidate not found")
        dossier_id = candidate[0]

        finding = Finding(
            finding_id=str(uuid5(NAMESPACE_URL, f"finding:{draft.candidate_id}")),
            **draft.model_dump(),
        )
        evidence = fetch_evidence(
            connection, finding.evidence_ids + finding.counter_evidence_ids
        )
        try:
            validate_finding(finding, evidence)
        except EvidenceGuardError as error:
            raise HTTPException(status_code=422, detail=str(error)) from error

        connection.execute(
            """
            INSERT OR REPLACE INTO findings (
                finding_id, candidate_id, dossier_id, status, risk, finding_json
            ) VALUES (?, ?, ?, ?, ?, ?)
            """,
            [
                finding.finding_id,
                finding.candidate_id,
                dossier_id,
                finding.status,
                finding.risk,
                finding.model_dump_json(),
            ],
        )
        connection.execute(
            "UPDATE candidates SET status = ? WHERE candidate_id = ?",
            [_STATUS_TO_CANDIDATE[finding.status], finding.candidate_id],
        )
    return finding


@router.get("", response_model=list[Finding])
def list_findings() -> list[Finding]:
    with database_connection(read_only=True) as connection:
        rows = connection.execute(
            "SELECT finding_json FROM findings ORDER BY created_at DESC"
        ).fetchall()
    return [Finding.model_validate(json.loads(row[0])) for row in rows]


@router.get("/{finding_id}", response_model=Finding)
def get_finding(finding_id: str) -> Finding:
    with database_connection(read_only=True) as connection:
        row = connection.execute(
            "SELECT finding_json FROM findings WHERE finding_id = ?",
            [finding_id],
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Finding not found")
    return Finding.model_validate(json.loads(row[0]))
