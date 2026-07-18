import json
from typing import Any

import httpx
from agents import RunContextWrapper, function_tool

from app.context import InvestigationContext


def _dump(payload: Any) -> str:
    return json.dumps(payload, ensure_ascii=False, default=str)


def _error(action: str, error: Exception) -> str:
    return _dump({"error": f"{action} failed: {error}"})


@function_tool
async def run_audit_test(
    ctx: RunContextWrapper[InvestigationContext],
    test_name: str,
    parameters_json: str,
) -> str:
    """Run a prepared, deterministic audit query against the dossier.

    Args:
        test_name: One of vendor_profile, vendor_activity, goods_receipts_for_vendor,
            user_permissions, master_data_history, asset_detail, accrual_search,
            peer_vendors, control_rule.
        parameters_json: JSON object with the parameters the test needs, e.g.
            '{"vendor_id": "..."}' or '{}'.
    """
    try:
        parameters = json.loads(parameters_json or "{}")
    except json.JSONDecodeError as error:
        return _error("parsing parameters_json", error)
    try:
        result = await ctx.context.data_client.run_audit_test(
            test_name, ctx.context.dossier_id, parameters
        )
        return _dump(result)
    except httpx.HTTPStatusError as error:
        return _dump({"error": error.response.text})
    except httpx.HTTPError as error:
        return _error(f"run_audit_test({test_name})", error)


@function_tool
async def get_candidate(ctx: RunContextWrapper[InvestigationContext], candidate_id: str) -> str:
    """Fetch a detector candidate: triggered rules, evidence IDs, and calculated values."""
    try:
        return _dump(await ctx.context.data_client.get_candidate(candidate_id))
    except httpx.HTTPError as error:
        return _error("get_candidate", error)


@function_tool
async def get_source(ctx: RunContextWrapper[InvestigationContext], source_id: str) -> str:
    """Resolve an evidence source ID to its exact document location and original passage."""
    try:
        return _dump(await ctx.context.data_client.get_source(source_id))
    except httpx.HTTPError as error:
        return _error("get_source", error)


@function_tool
async def get_related_transactions(
    ctx: RunContextWrapper[InvestigationContext], entity_id: str
) -> str:
    """Fetch every ledger entry and payment for an entity (vendor), not just the flagged ones."""
    try:
        return _dump(
            await ctx.context.data_client.get_related_transactions(
                entity_id, ctx.context.dossier_id
            )
        )
    except httpx.HTTPError as error:
        return _error("get_related_transactions", error)


@function_tool
async def recall_evidence(ctx: RunContextWrapper[InvestigationContext], query: str) -> str:
    """Recall prior investigation memory about entities or patterns (institutional memory)."""
    settings = ctx.context.settings
    if not settings.cognee_base_url or not settings.cognee_api_key:
        return _dump({"status": "memory_not_configured"})
    payload = {
        "searchType": "HYBRID_COMPLETION",
        "datasetIds": [settings.cognee_investigation_dataset_id],
        "query": query,
        "topK": 12,
        "onlyContext": True,
        "includeReferences": True,
    }
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{settings.cognee_base_url.rstrip('/')}/api/v1/search",
                headers={"X-Api-Key": settings.cognee_api_key},
                json=payload,
            )
            response.raise_for_status()
            return _dump(response.json())
    except httpx.HTTPError as error:
        return _error("recall_evidence", error)


@function_tool
async def remember_evidence_pack(
    ctx: RunContextWrapper[InvestigationContext], candidate_id: str, summary: str
) -> str:
    """Store a compact evidence summary for a candidate in investigation memory."""
    settings = ctx.context.settings
    if not settings.cognee_base_url or not settings.cognee_api_key:
        return _dump({"status": "memory_not_configured"})
    try:
        async with httpx.AsyncClient(timeout=60) as client:
            response = await client.post(
                f"{settings.cognee_base_url.rstrip('/')}/api/v1/add",
                headers={"X-Api-Key": settings.cognee_api_key},
                json={
                    "data": f"candidate {candidate_id}: {summary}",
                    "datasetId": settings.cognee_investigation_dataset_id,
                },
            )
            response.raise_for_status()
            return _dump({"status": "stored"})
    except httpx.HTTPError as error:
        return _error("remember_evidence_pack", error)


DATA_TOOLS = [run_audit_test, get_candidate, get_source, get_related_transactions]
MEMORY_TOOLS = [recall_evidence, remember_evidence_pack]
