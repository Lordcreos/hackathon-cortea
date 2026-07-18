import asyncio
import json
import os
from typing import Any

from agents import Agent, RunHooks, Runner
from fastapi import FastAPI, HTTPException
from pydantic import BaseModel

from app.client import AuditDataClient
from app.config import get_settings
from app.context import InvestigationContext
from app.contracts import CaseChatAnswer, CaseChatRequest, Finding, FindingDraft
from app.investigators import build_audit_lead, build_case_assistant
from app.jobs import investigation_jobs


settings = get_settings()
if settings.openai_api_key:
    os.environ.setdefault("OPENAI_API_KEY", settings.openai_api_key)

app = FastAPI(title=settings.app_name, version="0.1.0")
_background_tasks: set[asyncio.Task] = set()


class InvestigateRequest(BaseModel):
    candidate_id: str
    dossier_id: str


@app.get("/health")
def health() -> dict[str, str]:
    return {"status": "ok"}


def _investigation_prompt(request: InvestigateRequest, guard_feedback: str | None = None) -> str:
    prompt = (
        f"Investigate candidate '{request.candidate_id}' in dossier '{request.dossier_id}'. "
        "Follow your workflow: load the candidate, consult the right specialists, always "
        "consult the skeptical auditor, then produce the finding draft."
    )
    if guard_feedback:
        prompt += (
            "\n\nYour previous draft was rejected by the deterministic evidence guard with "
            f"this error: {guard_feedback}\nFix the draft: only cite tool-returned source_id "
            "values, include innocent explanations, and respect the status rules."
        )
    return prompt


class ProgressHooks(RunHooks[InvestigationContext]):
    def __init__(self, job_id: str):
        self.job_id = job_id

    async def on_agent_start(self, context, agent: Agent) -> None:
        del context
        investigation_jobs.event(
            self.job_id,
            "agent_orchestration",
            f"{agent.name} is reviewing the case",
            agent=agent.name,
        )

    async def on_llm_start(self, context, agent: Agent, system_prompt, input_items) -> None:
        del context, system_prompt, input_items
        investigation_jobs.event(
            self.job_id,
            "agent_reasoning",
            f"{agent.name} is calculating the next step",
            agent=agent.name,
        )

    async def on_llm_end(self, context, agent: Agent, response) -> None:
        del context, response
        investigation_jobs.event(
            self.job_id,
            "agent_reasoning",
            f"{agent.name} received a model response",
            agent=agent.name,
        )

    async def on_tool_start(self, context, agent: Agent, tool: Any) -> None:
        del context
        tool_name = getattr(tool, "name", type(tool).__name__)
        specialist = tool_name in {
            "vendor_investigator",
            "accounting_examiner",
            "control_investigator",
            "skeptical_auditor",
        }
        investigation_jobs.event(
            self.job_id,
            "specialist_review" if specialist else "evidence_retrieval",
            f"{agent.name} called {tool_name.replace('_', ' ')}",
            agent=agent.name,
            tool=tool_name,
        )

    async def on_tool_end(self, context, agent: Agent, tool: Any, result: object) -> None:
        del context
        tool_name = getattr(tool, "name", type(tool).__name__)
        summary = str(result)
        investigation_jobs.event(
            self.job_id,
            "evidence_analysis",
            f"{agent.name} received a result from {tool_name.replace('_', ' ')}",
            agent=agent.name,
            tool=tool_name,
            summary=summary,
        )

    async def on_agent_end(self, context, agent: Agent, output: Any) -> None:
        del context
        if hasattr(output, "model_dump"):
            payload = output.model_dump()
            summary = str(
                payload.get("conclusion")
                or payload.get("reasoning")
                or payload.get("explanation")
                or "Assessment complete"
            )
        else:
            summary = str(output)
        investigation_jobs.event(
            self.job_id,
            "agent_synthesis",
            f"{agent.name} completed its assessment",
            agent=agent.name,
            summary=summary,
        )


async def _execute_investigation(
    request: InvestigateRequest, hooks: ProgressHooks | None = None
) -> Finding:
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured")

    data_client = AuditDataClient(settings.audit_api_url)
    context = InvestigationContext(
        dossier_id=request.dossier_id,
        data_client=data_client,
        settings=settings,
    )
    audit_lead = build_audit_lead()

    guard_feedback: str | None = None
    try:
        for attempt in range(2):
            if hooks:
                investigation_jobs.event(
                    hooks.job_id,
                    "candidate_context",
                    "Loading candidate rules, amounts and traceable evidence",
                    progress=10 if attempt == 0 else 86,
                    agent="Audit Lead",
                )
            result = await Runner.run(
                audit_lead,
                _investigation_prompt(request, guard_feedback),
                context=context,
                max_turns=40,
                hooks=hooks,
            )
            draft: FindingDraft = result.final_output
            draft.candidate_id = request.candidate_id

            if hooks:
                investigation_jobs.event(
                    hooks.job_id,
                    "evidence_guard",
                    "Validating every claim against source IDs",
                    progress=92,
                    agent="Evidence Guard",
                    summary=draft.explanation,
                )
            response = await context.data_client.submit_finding(
                json.loads(draft.model_dump_json())
            )
            if response.status_code == 200:
                return Finding.model_validate(response.json())
            if response.status_code == 422:
                guard_feedback = response.json().get("detail", "evidence guard rejection")
                if hooks:
                    investigation_jobs.event(
                        hooks.job_id,
                        "evidence_guard",
                        "Draft rejected; Audit Lead is correcting unsupported claims",
                        progress=94,
                        agent="Evidence Guard",
                        summary=guard_feedback,
                    )
                continue
            raise HTTPException(status_code=502, detail=f"Data backend error: {response.text}")
    finally:
        await data_client.aclose()

    raise HTTPException(
        status_code=422,
        detail=f"Finding rejected by evidence guard after retry: {guard_feedback}",
    )


@app.post("/investigate", response_model=Finding)
async def investigate(request: InvestigateRequest) -> Finding:
    return await _execute_investigation(request)


async def _run_investigation_job(job_id: str, request: InvestigateRequest) -> None:
    try:
        finding = await _execute_investigation(request, ProgressHooks(job_id))
        investigation_jobs.complete(job_id, finding.model_dump(mode="json"))
    except Exception as error:
        investigation_jobs.fail(job_id, error)


@app.post("/investigations")
async def start_investigation(request: InvestigateRequest) -> dict:
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured")
    job = investigation_jobs.create(request.candidate_id)
    task = asyncio.create_task(_run_investigation_job(job["job_id"], request))
    _background_tasks.add(task)
    task.add_done_callback(_background_tasks.discard)
    return job


@app.get("/investigations/{job_id}")
def investigation_status(job_id: str) -> dict:
    job = investigation_jobs.get(job_id)
    if job is None:
        raise HTTPException(status_code=404, detail="Investigation job not found")
    return job


@app.post("/chat", response_model=CaseChatAnswer)
async def case_chat(request: CaseChatRequest) -> CaseChatAnswer:
    if not settings.openai_api_key:
        raise HTTPException(status_code=503, detail="OPENAI_API_KEY is not configured")

    data_client = AuditDataClient(settings.audit_api_url)
    context = InvestigationContext(
        dossier_id=request.dossier_id,
        data_client=data_client,
        settings=settings,
    )
    recent_history = [message.model_dump() for message in request.history[-10:]]
    prompt = (
        f"Candidate: {request.candidate_id}\n"
        f"Dossier: {request.dossier_id}\n"
        f"Recent conversation: {json.dumps(recent_history, ensure_ascii=False)}\n"
        f"User question: {request.message}\n"
        "Answer the question and return only evidence IDs verified through tools."
    )
    try:
        result = await Runner.run(
            build_case_assistant(),
            prompt,
            context=context,
            max_turns=20,
        )
        return CaseChatAnswer.model_validate(result.final_output)
    finally:
        await data_client.aclose()
