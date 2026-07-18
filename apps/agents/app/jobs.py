from __future__ import annotations

from copy import deepcopy
from datetime import UTC, datetime
from typing import Any
from uuid import uuid4


class InvestigationJobs:
    def __init__(self) -> None:
        self._jobs: dict[str, dict[str, Any]] = {}

    def create(self, candidate_id: str) -> dict[str, Any]:
        now = datetime.now(UTC).isoformat()
        job = {
            "job_id": str(uuid4()),
            "kind": "investigation",
            "candidate_id": candidate_id,
            "status": "queued",
            "current_stage": "candidate_context",
            "progress": 4,
            "message": "Investigation queued",
            "events": [],
            "result": None,
            "error": None,
            "started_at": now,
            "updated_at": now,
        }
        self._jobs[job["job_id"]] = job
        return deepcopy(job)

    def event(
        self,
        job_id: str,
        stage: str,
        message: str,
        *,
        progress: int | None = None,
        agent: str | None = None,
        tool: str | None = None,
        summary: str | None = None,
    ) -> None:
        job = self._jobs[job_id]
        job["status"] = "running"
        job["current_stage"] = stage
        job["message"] = message
        if progress is None:
            progress = min(88, job["progress"] + 4)
        job["progress"] = max(job["progress"], progress)
        event = {
            "stage": stage,
            "message": message,
            "timestamp": datetime.now(UTC).isoformat(),
        }
        if agent:
            event["agent"] = agent
        if tool:
            event["tool"] = tool
        if summary:
            event["summary"] = summary[:600]
        job["events"].append(event)
        job["events"] = job["events"][-60:]
        job["updated_at"] = datetime.now(UTC).isoformat()

    def complete(self, job_id: str, result: dict[str, Any]) -> None:
        job = self._jobs[job_id]
        job.update(
            status="completed",
            current_stage="finding_ready",
            progress=100,
            message="Finding validated and saved",
            result=result,
            updated_at=datetime.now(UTC).isoformat(),
        )

    def fail(self, job_id: str, error: Exception) -> None:
        job = self._jobs[job_id]
        job.update(
            status="failed",
            message="Investigation failed",
            error=str(error),
            updated_at=datetime.now(UTC).isoformat(),
        )

    def get(self, job_id: str) -> dict[str, Any] | None:
        job = self._jobs.get(job_id)
        return deepcopy(job) if job else None


investigation_jobs = InvestigationJobs()
