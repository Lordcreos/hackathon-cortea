import httpx
import pytest

from app.client import AuditDataClient
from app.investigators import build_audit_lead, build_specialists


def test_specialists_and_lead_are_buildable():
    specialists = build_specialists()
    assert set(specialists) == {
        "vendor_investigator",
        "accounting_examiner",
        "control_investigator",
        "skeptical_auditor",
    }
    lead = build_audit_lead()
    tool_names = [tool.name for tool in lead.tools]
    assert "skeptical_auditor" in tool_names
    assert "run_audit_test" in tool_names
    assert "get_source" in tool_names


@pytest.mark.asyncio
async def test_client_calls_tool_contract(monkeypatch):
    captured = {}

    async def fake_send(self, request, **kwargs):
        captured["method"] = request.method
        captured["url"] = str(request.url)
        captured["body"] = request.content
        return httpx.Response(200, json={"ok": True}, request=request)

    monkeypatch.setattr(httpx.AsyncClient, "send", fake_send)
    client = AuditDataClient("http://backend:8000")

    result = await client.run_audit_test("vendor_profile", "d1", {"vendor_id": "V-1"})
    assert result == {"ok": True}
    assert captured["url"] == "http://backend:8000/api/tools/run_audit_test"
    assert b"vendor_profile" in captured["body"]

    await client.get_candidate("cand-1")
    assert captured["url"] == "http://backend:8000/api/tools/candidates/cand-1"

    await client.get_related_transactions("V-1", "d1")
    assert captured["url"].startswith("http://backend:8000/api/tools/entities/V-1/transactions")
