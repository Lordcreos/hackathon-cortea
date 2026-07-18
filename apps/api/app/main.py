import asyncio
import json
import re
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from zipfile import BadZipFile, ZipFile

import httpx
from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import FileResponse

from app.config import get_settings
from app.contracts import (
    AuditSummary,
    BootstrapResult,
    Candidate,
    CandidateDetail,
    CaseChatAnswer,
    CaseChatRequest,
    DocumentPreview,
    Evidence,
    Finding,
    PaymentItem,
)
from app.database import WRITE_LOCK, database_connection, initialize_database
from app.ingestion.dossier import bootstrap_dossier
from app.ingestion.practice import bootstrap_practice_dossier
from app.routers import findings as findings_router
from app.routers import tools as tools_router
from app.services.document_preview import build_document_preview
from app.services.evidence import fetch_evidence
from app.services.jobs import ingestion_jobs


@asynccontextmanager
async def lifespan(_: FastAPI):
    initialize_database()
    yield


settings = get_settings()
app = FastAPI(title=settings.app_name, version="0.1.0", lifespan=lifespan)
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origins,
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)
app.include_router(tools_router.router)
app.include_router(findings_router.router)

_background_tasks: set[asyncio.Task] = set()


def _retain_task(task: asyncio.Task) -> None:
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)


def _candidate_from_row(row) -> Candidate:
    return Candidate(
        candidate_id=row[0],
        dossier_id=row[1],
        detector=row[2],
        title=row[3],
        status=row[4],
        risk=row[5],
        entity_type=row[6],
        entity_id=row[7],
        event_date=row[8],
        rule_ids=json.loads(row[9]),
        evidence_ids=json.loads(row[10]),
        calculated_values=json.loads(row[11]),
        created_at=row[12],
    )


def _safe_vendor_profiles(
    connection,
    dossier_id: str,
) -> list[Candidate]:
    created_at_row = connection.execute(
        "SELECT created_at FROM dossiers WHERE dossier_id = ?",
        [dossier_id],
    ).fetchone()
    created_at = created_at_row[0] if created_at_row else datetime.now()
    rows = connection.execute(
        """
        WITH payment_stats AS (
            SELECT vendor_id, count(*) AS payment_count,
                   coalesce(sum(amount_eur), 0) AS total_paid_eur,
                   max(payment_date) AS last_payment_date,
                   list(source_id ORDER BY payment_date DESC, source_id) AS source_ids
            FROM payments
            WHERE dossier_id = ?
            GROUP BY vendor_id
        ),
        invoice_stats AS (
            SELECT vendor_id, count(*) AS invoice_count,
                   list(source_id ORDER BY booking_date DESC, source_id) AS source_ids
            FROM vendor_ledger_entries
            WHERE dossier_id = ? AND amount_eur < 0
            GROUP BY vendor_id
        )
        SELECT v.vendor_id, v.vendor_name, v.source_id,
               coalesce(p.payment_count, 0), coalesce(p.total_paid_eur, 0),
               p.last_payment_date, coalesce(i.invoice_count, 0),
               p.source_ids, i.source_ids
        FROM vendors v
        LEFT JOIN payment_stats p ON p.vendor_id = v.vendor_id
        LEFT JOIN invoice_stats i ON i.vendor_id = v.vendor_id
        WHERE v.dossier_id = ?
          AND NOT EXISTS (
              SELECT 1 FROM candidates c
              WHERE c.dossier_id = v.dossier_id
                AND c.entity_type = 'vendor'
                AND c.entity_id = v.vendor_id
          )
        ORDER BY v.vendor_name, v.vendor_id
        """,
        [dossier_id, dossier_id, dossier_id],
    ).fetchall()

    customer_rows = connection.execute(
        """
        WITH activity AS (
            SELECT customer_id, count(*) AS entry_count,
                   coalesce(sum(CASE WHEN amount_eur > 0 THEN amount_eur ELSE 0 END), 0)
                       AS total_invoiced_eur,
                   max(booking_date) AS last_booking_date,
                   list(source_id ORDER BY booking_date DESC, source_id) AS source_ids
            FROM customer_ledger_entries
            WHERE dossier_id = ?
            GROUP BY customer_id
        )
        SELECT c.customer_id, c.customer_name, c.source_id,
               coalesce(a.entry_count, 0), coalesce(a.total_invoiced_eur, 0),
               a.last_booking_date, a.source_ids
        FROM customers c
        LEFT JOIN activity a ON a.customer_id = c.customer_id
        WHERE c.dossier_id = ?
          AND NOT EXISTS (
              SELECT 1 FROM candidates x
              WHERE x.dossier_id = c.dossier_id
                AND x.entity_type = 'customer'
                AND x.entity_id = c.customer_id
          )
        ORDER BY c.customer_name, c.customer_id
        """,
        [dossier_id, dossier_id],
    ).fetchall()

    profiles: list[Candidate] = []
    for row in customer_rows:
        (
            customer_id,
            customer_name,
            customer_source_id,
            entry_count,
            total_invoiced_eur,
            last_booking_date,
            entry_sources,
        ) = row
        elevated = entry_count >= 10 or total_invoiced_eur >= 100_000
        risk = "MEDIUM" if elevated else "LOW"
        profiles.append(
            Candidate(
                candidate_id=f"profile:customer:{customer_id}",
                dossier_id=dossier_id,
                detector="profile_screening",
                title=(
                    f"Elevated activity without a hard signal: {customer_name or customer_id}"
                    if elevated
                    else f"Control-cleared profile: {customer_name or customer_id}"
                ),
                status="MONITORING" if elevated else "CLEARED",
                risk=risk,
                entity_type="customer",
                entity_id=customer_id,
                event_date=last_booking_date,
                rule_ids=(
                    ["ELEVATED_ACTIVITY", "NO_HARD_CONTROL_BREACH"]
                    if elevated
                    else ["NO_MATERIAL_DETECTOR_SIGNAL", "CONTROL_SCREENING_PASSED"]
                ),
                evidence_ids=list(
                    dict.fromkeys([customer_source_id, *(entry_sources or [])])
                )[:40],
                calculated_values={
                    "entry_count": entry_count,
                    "total_eur": float(total_invoiced_eur),
                    "profile_basis": (
                        "Elevated volume; no hard detector match"
                        if elevated
                        else "No material detector match"
                    ),
                },
                created_at=created_at,
            )
        )

    for row in rows:
        (
            vendor_id,
            vendor_name,
            vendor_source_id,
            payment_count,
            total_paid_eur,
            last_payment_date,
            invoice_count,
            payment_sources,
            invoice_sources,
        ) = row
        elevated = payment_count >= 10 or total_paid_eur >= 100_000 or invoice_count >= 10
        risk = "MEDIUM" if elevated else "LOW"
        status = "MONITORING" if elevated else "CLEARED"
        evidence_ids = list(
            dict.fromkeys(
                [vendor_source_id, *(payment_sources or []), *(invoice_sources or [])]
            )
        )[:40]
        rule_ids = (
            ["ELEVATED_ACTIVITY", "NO_HARD_CONTROL_BREACH"]
            if elevated
            else ["NO_MATERIAL_DETECTOR_SIGNAL", "CONTROL_SCREENING_PASSED"]
        )
        profiles.append(
            Candidate(
                candidate_id=f"profile:vendor:{vendor_id}",
                dossier_id=dossier_id,
                detector="profile_screening",
                title=(
                    f"Elevated activity without a hard signal: {vendor_name or vendor_id}"
                    if elevated
                    else f"Control-cleared profile: {vendor_name or vendor_id}"
                ),
                status=status,
                risk=risk,
                entity_type="vendor",
                entity_id=vendor_id,
                event_date=last_payment_date,
                rule_ids=rule_ids,
                evidence_ids=evidence_ids,
                calculated_values={
                    "payment_count": payment_count,
                    "invoice_count": invoice_count,
                    "total_eur": float(total_paid_eur),
                    "profile_basis": (
                        "Elevated volume; no hard detector match"
                        if elevated
                        else "No material detector match"
                    ),
                },
                created_at=created_at,
            )
        )
    return profiles


def _candidate_dossier_id(connection, candidate_id: str) -> str | None:
    row = connection.execute(
        "SELECT dossier_id FROM candidates WHERE candidate_id = ?",
        [candidate_id],
    ).fetchone()
    if row is not None:
        return row[0]
    if not candidate_id.startswith(("profile:vendor:", "profile:customer:")):
        return None
    dossier_row = connection.execute(
        "SELECT dossier_id FROM dossiers ORDER BY created_at DESC LIMIT 1"
    ).fetchone()
    if dossier_row is None:
        return None
    return (
        dossier_row[0]
        if any(
            profile.candidate_id == candidate_id
            for profile in _safe_vendor_profiles(connection, dossier_row[0])
        )
        else None
    )


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


@app.post("/api/practice/bootstrap", response_model=BootstrapResult)
def bootstrap_practice() -> BootstrapResult:
    try:
        with WRITE_LOCK, database_connection() as connection:
            result = bootstrap_practice_dossier(connection, settings.practice_dataset_path)
        return BootstrapResult.model_validate(result)
    except (FileNotFoundError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error


def _run_ingestion_job(job_id: str, root: Path, dossier_id: str, name: str) -> None:
    def progress(stage: str, percent: int, message: str, metrics: dict[str, int]) -> None:
        ingestion_jobs.update(
            job_id, stage=stage, progress=percent, message=message, metrics=metrics
        )

    try:
        with database_connection() as connection:
            result = bootstrap_dossier(
                connection,
                root,
                dossier_id=dossier_id,
                name=name,
                progress=progress,
            )
        ingestion_jobs.complete(job_id, BootstrapResult.model_validate(result).model_dump(mode="json"))
    except Exception as error:
        ingestion_jobs.fail(job_id, error)


@app.post("/api/practice/jobs")
async def start_practice_job() -> dict:
    job = ingestion_jobs.create("ingestion", "file_upload", "Preparing practice dossier")
    task = asyncio.create_task(
        asyncio.to_thread(
            _run_ingestion_job,
            job["job_id"],
            settings.practice_dataset_path,
            "practice",
            "Cortea practice dossier",
        )
    )
    _retain_task(task)
    return job


@app.get("/api/jobs/{job_id}")
def job_status(job_id: str) -> dict:
    job = ingestion_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Job not found")
    return job


def _extract_zip(archive_path: Path, destination: Path) -> None:
    with ZipFile(archive_path) as archive:
        for member in archive.infolist():
            member_path = Path(member.filename)
            if (
                member.is_dir()
                or member_path.is_absolute()
                or ".." in member_path.parts
                or "__MACOSX" in member_path.parts
            ):
                continue
            target = destination / member_path
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(archive.read(member))


@app.post("/api/dossiers", response_model=BootstrapResult)
async def upload_dossier(files: list[UploadFile] = File(...)) -> BootstrapResult:
    if not files:
        raise HTTPException(status_code=422, detail="No files were uploaded")

    dossier_id = f"upload-{datetime.now():%Y%m%d-%H%M%S-%f}"
    root = settings.uploads_path / dossier_id
    root.mkdir(parents=True, exist_ok=True)

    for upload in files:
        name = Path(upload.filename or "file").name
        name = re.sub(r"[^\w.\- ]", "_", name)
        if not name:
            continue
        target = root / name
        target.write_bytes(await upload.read())
        if name.lower().endswith(".zip"):
            try:
                _extract_zip(target, root)
            except BadZipFile as error:
                raise HTTPException(
                    status_code=422, detail=f"'{name}' is not a valid ZIP archive"
                ) from error
            target.unlink()

    try:
        with WRITE_LOCK, database_connection() as connection:
            result = bootstrap_dossier(
                connection, root, dossier_id=dossier_id, name=f"Uploaded dossier {dossier_id}"
            )
    except (FileNotFoundError, ValueError) as error:
        raise HTTPException(status_code=422, detail=str(error)) from error
    return BootstrapResult.model_validate(result)


@app.post("/api/dossiers/jobs")
async def start_upload_job(files: list[UploadFile] = File(...)) -> dict:
    if not files:
        raise HTTPException(status_code=422, detail="No files were uploaded")

    dossier_id = f"upload-{datetime.now():%Y%m%d-%H%M%S-%f}"
    root = settings.uploads_path / dossier_id
    root.mkdir(parents=True, exist_ok=True)
    file_count = 0
    total_bytes = 0
    for upload in files:
        name = Path(upload.filename or "file").name
        name = re.sub(r"[^\w.\- ]", "_", name)
        if not name:
            continue
        payload = await upload.read()
        target = root / name
        target.write_bytes(payload)
        file_count += 1
        total_bytes += len(payload)
        if name.lower().endswith(".zip"):
            try:
                _extract_zip(target, root)
            except BadZipFile as error:
                raise HTTPException(
                    status_code=422, detail=f"'{name}' is not a valid ZIP archive"
                ) from error
            target.unlink()

    job = ingestion_jobs.create("ingestion", "file_upload", "Upload stored; validating files")
    ingestion_jobs.update(
        job["job_id"],
        stage="file_upload",
        progress=6,
        message=f"Received {file_count} file(s)",
        metrics={"files": file_count, "bytes": total_bytes},
    )
    task = asyncio.create_task(
        asyncio.to_thread(
            _run_ingestion_job,
            job["job_id"],
            root,
            dossier_id,
            f"Uploaded dossier {dossier_id}",
        )
    )
    _retain_task(task)
    return ingestion_jobs.get(job["job_id"])


@app.get("/api/summary", response_model=AuditSummary)
def summary() -> AuditSummary:
    with database_connection(read_only=True) as connection:
        dossier = connection.execute(
            "SELECT dossier_id FROM dossiers ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        if not dossier:
            return AuditSummary(dossier_loaded=False)
        dossier_id = dossier[0]
        document_count = connection.execute(
            "SELECT count(*) FROM source_documents WHERE dossier_id = ?", [dossier_id]
        ).fetchone()[0]
        payment_count = connection.execute(
            "SELECT count(*) FROM payments WHERE dossier_id = ?", [dossier_id]
        ).fetchone()[0]
        candidate_count, high_risk_count = connection.execute(
            """
            SELECT count(*), count(*) FILTER (WHERE risk = 'HIGH')
            FROM candidates WHERE dossier_id = ?
            """,
            [dossier_id],
        ).fetchone()
        detectors = [
            row[0]
            for row in connection.execute(
                "SELECT DISTINCT detector FROM candidates WHERE dossier_id = ? ORDER BY detector",
                [dossier_id],
            ).fetchall()
        ]
        return AuditSummary(
            dossier_loaded=True,
            dossier_id=dossier_id,
            document_count=document_count,
            payment_count=payment_count,
            candidate_count=candidate_count,
            high_risk_count=high_risk_count,
            detectors_run=detectors,
        )


@app.get("/api/candidates", response_model=list[Candidate])
def list_candidates() -> list[Candidate]:
    with database_connection(read_only=True) as connection:
        rows = connection.execute(
            """
            SELECT candidate_id, dossier_id, detector, title, status, risk,
                   entity_type, entity_id, event_date, rule_ids_json,
                   evidence_ids_json, calculated_values_json, created_at
            FROM candidates
            WHERE dossier_id = (
                SELECT dossier_id FROM dossiers ORDER BY created_at DESC LIMIT 1
            )
            ORDER BY
                CASE risk WHEN 'HIGH' THEN 1 WHEN 'MEDIUM' THEN 2 ELSE 3 END,
                created_at DESC
            """
        ).fetchall()
    return [_candidate_from_row(row) for row in rows]


@app.get("/api/review-profiles", response_model=list[Candidate])
def list_review_profiles() -> list[Candidate]:
    with database_connection(read_only=True) as connection:
        dossier_row = connection.execute(
            "SELECT dossier_id FROM dossiers ORDER BY created_at DESC LIMIT 1"
        ).fetchone()
        if dossier_row is None:
            return []
        dossier_id = dossier_row[0]
        rows = connection.execute(
            """
            SELECT candidate_id, dossier_id, detector, title, status, risk,
                   entity_type, entity_id, event_date, rule_ids_json,
                   evidence_ids_json, calculated_values_json, created_at
            FROM candidates WHERE dossier_id = ?
            """,
            [dossier_id],
        ).fetchall()
        profiles = [_candidate_from_row(row) for row in rows]
        profiles.extend(_safe_vendor_profiles(connection, dossier_id))
    risk_order = {"HIGH": 0, "MEDIUM": 1, "LOW": 2}
    return sorted(
        profiles,
        key=lambda profile: (
            risk_order[profile.risk],
            profile.title.casefold(),
            profile.candidate_id,
        ),
    )


@app.get("/api/candidates/{candidate_id}", response_model=CandidateDetail)
def candidate_detail(candidate_id: str) -> CandidateDetail:
    with database_connection(read_only=True) as connection:
        row = connection.execute(
            """
            SELECT candidate_id, dossier_id, detector, title, status, risk,
                   entity_type, entity_id, event_date, rule_ids_json,
                   evidence_ids_json, calculated_values_json, created_at
            FROM candidates WHERE candidate_id = ?
            """,
            [candidate_id],
        ).fetchone()
        if row is None:
            dossier_row = connection.execute(
                "SELECT dossier_id FROM dossiers ORDER BY created_at DESC LIMIT 1"
            ).fetchone()
            safe_profiles = (
                _safe_vendor_profiles(connection, dossier_row[0]) if dossier_row else []
            )
            candidate = next(
                (profile for profile in safe_profiles if profile.candidate_id == candidate_id),
                None,
            )
            if candidate is None:
                raise HTTPException(status_code=404, detail="Candidate not found")
        else:
            candidate = _candidate_from_row(row)
        evidence_map = fetch_evidence(connection, candidate.evidence_ids)
        evidence: list[Evidence] = [
            evidence_map[source_id]
            for source_id in candidate.evidence_ids
            if source_id in evidence_map
        ]

        payment_rows = connection.execute(
            """
            SELECT p.payment_id, p.vendor_id, v.vendor_name, p.payment_date,
                   p.amount_eur, p.reference, p.document_number, p.user_id, p.source_id
            FROM payments p
            LEFT JOIN vendors v
              ON v.dossier_id = p.dossier_id AND v.vendor_id = p.vendor_id
            WHERE p.source_id IN (SELECT unnest(?::VARCHAR[]))
            ORDER BY p.payment_date, p.amount_eur DESC
            """,
            [candidate.evidence_ids],
        ).fetchall()
        payments = [
            PaymentItem(
                payment_id=payment[0],
                vendor_id=payment[1],
                vendor_name=payment[2],
                payment_date=payment[3],
                amount_eur=payment[4],
                reference=payment[5],
                document_number=payment[6],
                user_id=payment[7],
                source_id=payment[8],
            )
            for payment in payment_rows
        ]

    return CandidateDetail(**candidate.model_dump(), evidence=evidence, payments=payments)


@app.post("/api/candidates/{candidate_id}/investigate", response_model=Finding)
async def investigate_candidate(candidate_id: str) -> Finding:
    with database_connection(read_only=True) as connection:
        row = connection.execute(
            "SELECT dossier_id FROM candidates WHERE candidate_id = ?",
            [candidate_id],
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Candidate not found")
    dossier_id = row[0]

    try:
        async with httpx.AsyncClient(timeout=600) as client:
            response = await client.post(
                f"{settings.agents_service_url.rstrip('/')}/investigate",
                json={"candidate_id": candidate_id, "dossier_id": dossier_id},
            )
    except httpx.HTTPError as error:
        raise HTTPException(
            status_code=503,
            detail=f"Agents service unavailable at {settings.agents_service_url}: {error}",
        ) from error
    if response.status_code != 200:
        detail = response.json().get("detail", response.text) if response.content else ""
        raise HTTPException(status_code=response.status_code, detail=detail)
    return Finding.model_validate(response.json())


@app.post("/api/candidates/{candidate_id}/investigations")
async def start_candidate_investigation(candidate_id: str) -> dict:
    with database_connection(read_only=True) as connection:
        row = connection.execute(
            "SELECT dossier_id FROM candidates WHERE candidate_id = ?", [candidate_id]
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Candidate not found")
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.post(
                f"{settings.agents_service_url.rstrip('/')}/investigations",
                json={"candidate_id": candidate_id, "dossier_id": row[0]},
            )
            response.raise_for_status()
            return response.json()
    except httpx.HTTPError as error:
        raise HTTPException(status_code=503, detail=f"Agents service unavailable: {error}") from error


@app.get("/api/investigations/{job_id}")
async def candidate_investigation_status(job_id: str) -> dict:
    try:
        async with httpx.AsyncClient(timeout=30) as client:
            response = await client.get(
                f"{settings.agents_service_url.rstrip('/')}/investigations/{job_id}"
            )
    except httpx.HTTPError as error:
        raise HTTPException(status_code=503, detail=f"Agents service unavailable: {error}") from error
    if response.status_code != 200:
        detail = response.json().get("detail", response.text) if response.content else ""
        raise HTTPException(status_code=response.status_code, detail=detail)
    return response.json()


@app.post("/api/candidates/{candidate_id}/chat", response_model=CaseChatAnswer)
async def candidate_chat(candidate_id: str, request: CaseChatRequest) -> CaseChatAnswer:
    with database_connection(read_only=True) as connection:
        dossier_id = _candidate_dossier_id(connection, candidate_id)
    if dossier_id is None:
        raise HTTPException(status_code=404, detail="Candidate not found")

    try:
        async with httpx.AsyncClient(timeout=300) as client:
            response = await client.post(
                f"{settings.agents_service_url.rstrip('/')}/chat",
                json={
                    "candidate_id": candidate_id,
                    "dossier_id": dossier_id,
                    "message": request.message,
                    "history": [message.model_dump() for message in request.history[-10:]],
                },
            )
    except httpx.HTTPError as error:
        raise HTTPException(status_code=503, detail=f"Agents service unavailable: {error}") from error
    if response.status_code != 200:
        detail = response.json().get("detail", response.text) if response.content else ""
        raise HTTPException(status_code=response.status_code, detail=detail)
    return CaseChatAnswer.model_validate(response.json())


@app.get("/api/evidence/{source_id:path}", response_model=Evidence)
def evidence(source_id: str) -> Evidence:
    with database_connection(read_only=True) as connection:
        row = connection.execute(
            """
            SELECT source_id, dossier_id, source_file, source_type, page, sheet,
                   cell, row_number, line_number, paragraph_number, passage, file_hash
            FROM source_locations WHERE source_id = ?
            """,
            [source_id],
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Evidence not found")
    return Evidence(
        source_id=row[0],
        dossier_id=row[1],
        source_file=row[2],
        source_type=row[3],
        page=row[4],
        sheet=row[5],
        cell=row[6],
        row_number=row[7],
        line_number=row[8],
        paragraph_number=row[9],
        passage=row[10],
        file_hash=row[11],
    )


@app.get("/api/source-document", response_class=FileResponse)
def source_document(source_id: str, inline: bool = False) -> FileResponse:
    with database_connection(read_only=True) as connection:
        row = connection.execute(
            """
            SELECT d.source_path, s.source_file
            FROM source_locations s
            JOIN dossiers d ON d.dossier_id = s.dossier_id
            WHERE s.source_id = ?
            """,
            [source_id],
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Evidence source not found")

    root = Path(row[0]).resolve()
    document = (root / row[1]).resolve()
    try:
        document.relative_to(root)
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Invalid source document path") from error
    if not document.is_file():
        raise HTTPException(status_code=404, detail="Original document is not available")
    return FileResponse(
        document,
        filename=document.name,
        content_disposition_type="inline" if inline else "attachment",
    )


@app.get("/api/evidence-preview", response_model=DocumentPreview)
def evidence_preview(source_id: str) -> DocumentPreview:
    with database_connection(read_only=True) as connection:
        row = connection.execute(
            """
            SELECT s.source_id, s.dossier_id, s.source_file, s.source_type,
                   s.page, s.sheet, s.cell, s.row_number, s.line_number,
                   s.paragraph_number, s.passage, s.file_hash, d.source_path
            FROM source_locations s
            JOIN dossiers d ON d.dossier_id = s.dossier_id
            WHERE s.source_id = ?
            """,
            [source_id],
        ).fetchone()
    if row is None:
        raise HTTPException(status_code=404, detail="Evidence source not found")

    evidence_item = Evidence(
        source_id=row[0],
        dossier_id=row[1],
        source_file=row[2],
        source_type=row[3],
        page=row[4],
        sheet=row[5],
        cell=row[6],
        row_number=row[7],
        line_number=row[8],
        paragraph_number=row[9],
        passage=row[10],
        file_hash=row[11],
    )
    root = Path(row[12]).resolve()
    document = (root / evidence_item.source_file).resolve()
    try:
        document.relative_to(root)
    except ValueError as error:
        raise HTTPException(status_code=400, detail="Invalid source document path") from error
    if not document.is_file():
        raise HTTPException(status_code=404, detail="Original document is not available")

    try:
        lines, truncated = build_document_preview(document, evidence_item)
    except (BadZipFile, KeyError, OSError, ValueError) as error:
        raise HTTPException(
            status_code=422,
            detail="Document preview could not be generated",
        ) from error
    return DocumentPreview(
        source_id=evidence_item.source_id,
        source_file=evidence_item.source_file,
        source_type=evidence_item.source_type,
        lines=lines,
        truncated=truncated,
    )
