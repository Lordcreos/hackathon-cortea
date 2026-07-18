from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from threading import RLock
from typing import Any
from uuid import uuid4


class JobStore:
    """Small in-process job registry for UI progress polling."""

    def __init__(self) -> None:
        self._lock = RLock()
        self._jobs: dict[str, dict[str, Any]] = {}

    def create(self, kind: str, stage: str, message: str) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        job = {
            "job_id": str(uuid4()),
            "kind": kind,
            "status": "queued",
            "current_stage": stage,
            "progress": 0,
            "message": message,
            "metrics": {},
            "events": [],
            "result": None,
            "error": None,
            "started_at": now,
            "updated_at": now,
        }
        with self._lock:
            self._jobs[job["job_id"]] = job
        return deepcopy(job)

    def update(
        self,
        job_id: str,
        *,
        stage: str,
        progress: int,
        message: str,
        metrics: dict[str, Any] | None = None,
    ) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job["status"] = "running"
            job["current_stage"] = stage
            job["progress"] = max(job["progress"], min(progress, 99))
            job["message"] = message
            if metrics:
                job["metrics"].update(metrics)
            job["events"].append(
                {
                    "stage": stage,
                    "message": message,
                    "timestamp": datetime.now(UTC).isoformat(),
                    "metrics": metrics or {},
                }
            )
            job["events"] = job["events"][-40:]
            job["updated_at"] = datetime.now(UTC).isoformat()

    def complete(self, job_id: str, result: dict[str, Any]) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job.update(
                status="completed",
                progress=100,
                result=result,
                message="Processing complete",
                updated_at=datetime.now(UTC).isoformat(),
            )

    def fail(self, job_id: str, error: Exception) -> None:
        with self._lock:
            job = self._jobs[job_id]
            job.update(
                status="failed",
                error=str(error),
                message="Processing failed",
                updated_at=datetime.now(UTC).isoformat(),
            )

    def get(self, job_id: str) -> dict[str, Any] | None:
        with self._lock:
            job = self._jobs.get(job_id)
            return deepcopy(job) if job else None


ingestion_jobs = JobStore()
