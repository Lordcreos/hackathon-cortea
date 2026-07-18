import pytest
from fastapi.testclient import TestClient

import app.config as config
from app.database import database_connection


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AUDIT_DB_PATH", str(tmp_path / "audit.duckdb"))
    config.get_settings.cache_clear()
    from app.main import app as fastapi_app

    with TestClient(fastapi_app) as test_client:
        source_folder = tmp_path / "Sachkonten"
        source_folder.mkdir()
        (source_folder / "S.txt").write_text("payment line\n", encoding="utf-8")
        with database_connection() as connection:
            connection.execute(
                """
                INSERT INTO dossiers (dossier_id, name, source_path)
                VALUES ('test', 'Test', ?)
                """,
                [str(tmp_path)],
            )
            connection.execute(
                """
                INSERT INTO candidates VALUES (
                    'cand-1', 'test', 'payment_splitting', 'Split payments', 'NEW',
                    'HIGH', 'vendor', 'V-1', DATE '2025-10-14',
                    '["SAME_VENDOR_AND_DATE"]', '["gl:1", "policy:1"]',
                    '{"total_eur": 29400.0}', current_timestamp
                )
                """
            )
            connection.execute(
                """
                INSERT INTO source_locations VALUES
                  ('gl:1', 'test', 'doc-1', 'Sachkonten/S.txt', 'txt', NULL, NULL,
                   NULL, NULL, 20, NULL, 'payment line', 'hash-1'),
                  ('policy:1', 'test', 'doc-2', 'Begleitdokumente/P.docx', 'docx', NULL,
                   NULL, NULL, NULL, NULL, 3, 'policy paragraph', 'hash-2'),
                  ('safe:2', 'test', 'doc-1', 'Sachkonten/S.txt', 'txt', NULL, NULL,
                   NULL, NULL, 1, NULL, 'payment line', 'hash-1'),
                  ('safe:3', 'test', 'doc-1', 'Sachkonten/S.txt', 'txt', NULL, NULL,
                   NULL, NULL, 1, NULL, 'payment line', 'hash-1'),
                  ('safe:customer', 'test', 'doc-1', 'Sachkonten/S.txt', 'txt', NULL, NULL,
                   NULL, NULL, 1, NULL, 'payment line', 'hash-1')
                """
            )
            connection.execute(
                """
                INSERT INTO vendors VALUES
                  ('test', 'V-2', 'Safe Vendor', NULL, 'safe:2'),
                  ('test', 'V-3', 'Monitored Vendor', NULL, 'safe:3')
                """
            )
            connection.execute(
                """
                INSERT INTO payments VALUES (
                    'pay-safe-3', 'test', 'V-3', DATE '2025-10-14', 150000,
                    'EUR', 'STANDARD', 'DOC-SAFE', 'MV-U01', TIME '10:00:00', 'safe:3'
                )
                """
            )
            connection.execute(
                """
                INSERT INTO vendor_ledger_entries VALUES (
                    'vl:1', 'test', 'V-1', 'INV-1', DATE '2025-10-01',
                    'Invoice', -9000, 'EUR', 'vl:1'
                )
                """
            )
            connection.execute(
                """
                INSERT INTO customers VALUES (
                    'test', 'C-1', 'Safe Customer', NULL, 'safe:customer'
                )
                """
            )
        yield test_client
    config.get_settings.cache_clear()


def test_run_audit_test_unknown_name_lists_valid_tests(client):
    response = client.post(
        "/api/tools/run_audit_test",
        json={"test_name": "drop_tables", "dossier_id": "test", "parameters": {}},
    )
    assert response.status_code == 400
    assert "vendor_profile" in response.json()["detail"]


def test_run_audit_test_vendor_activity_includes_source_ids(client):
    response = client.post(
        "/api/tools/run_audit_test",
        json={
            "test_name": "vendor_activity",
            "dossier_id": "test",
            "parameters": {"vendor_id": "V-1"},
        },
    )
    assert response.status_code == 200
    payload = response.json()
    assert payload["row_count"] == 1
    assert payload["rows"][0]["source_id"] == "vl:1"


def test_tool_candidate_and_source(client):
    candidate = client.get("/api/tools/candidates/cand-1")
    assert candidate.status_code == 200
    assert candidate.json()["evidence_ids"] == ["gl:1", "policy:1"]

    source = client.get("/api/tools/sources/gl:1")
    assert source.status_code == 200
    assert source.json()["passage"] == "payment line"

    document = client.get("/api/source-document", params={"source_id": "gl:1"})
    assert document.status_code == 200
    assert document.text == "payment line\n"

    inline_document = client.get(
        "/api/source-document",
        params={"source_id": "gl:1", "inline": "true"},
    )
    assert inline_document.headers["content-disposition"].startswith("inline;")

    preview = client.get("/api/evidence-preview", params={"source_id": "gl:1"})
    assert preview.status_code == 200
    assert preview.json()["lines"] == [
        {"label": "1", "content": "payment line", "highlighted": True}
    ]


def test_review_profiles_include_cleared_and_monitored_entities(client):
    response = client.get("/api/review-profiles")
    assert response.status_code == 200
    profiles = response.json()
    risks = {profile["candidate_id"]: profile["risk"] for profile in profiles}
    assert risks["profile:vendor:V-2"] == "LOW"
    assert risks["profile:vendor:V-3"] == "MEDIUM"
    assert risks["profile:customer:C-1"] == "LOW"

    detail = client.get("/api/candidates/profile%3Avendor%3AV-2")
    assert detail.status_code == 200
    assert detail.json()["status"] == "CLEARED"
    assert detail.json()["evidence"][0]["source_id"] == "safe:2"

    customer_detail = client.get("/api/candidates/profile%3Acustomer%3AC-1")
    assert customer_detail.status_code == 200
    assert customer_detail.json()["entity_type"] == "customer"
    assert customer_detail.json()["evidence"][0]["source_id"] == "safe:customer"

    monitored_detail = client.get("/api/candidates/profile%3Avendor%3AV-3")
    assert monitored_detail.status_code == 200
    assert monitored_detail.json()["payments"][0]["payment_id"] == "pay-safe-3"


def test_safe_profile_resolves_to_current_dossier_for_chat(client):
    from app.main import _candidate_dossier_id

    with database_connection(read_only=True) as connection:
        assert _candidate_dossier_id(connection, "profile:vendor:V-2") == "test"
        assert _candidate_dossier_id(connection, "profile:customer:C-1") == "test"
        assert _candidate_dossier_id(connection, "profile:vendor:missing") is None


def _draft(**overrides):
    draft = {
        "candidate_id": "cand-1",
        "title": "Split payments to V-1",
        "status": "CORROBORATED",
        "risk": "HIGH",
        "explanation": "Multiple same-day payments below the threshold.",
        "cash_effect_eur": "29400",
        "evidence_ids": ["gl:1", "policy:1"],
        "innocent_explanations": ["Batch processing of unrelated invoices"],
        "missing_evidence": ["Payment run configuration"],
    }
    draft.update(overrides)
    return draft


def test_post_finding_passes_guardrail_and_updates_candidate(client):
    response = client.post("/api/findings", json=_draft())
    assert response.status_code == 200
    finding = response.json()
    assert finding["finding_id"]

    candidate = client.get("/api/tools/candidates/cand-1")
    assert candidate.json()["status"] == "PROMOTED"

    listed = client.get("/api/findings")
    assert listed.status_code == 200
    assert len(listed.json()) == 1


def test_post_finding_rejected_without_innocent_explanations(client):
    response = client.post("/api/findings", json=_draft(innocent_explanations=[]))
    assert response.status_code == 422
    assert "innocent" in response.json()["detail"].lower()


def test_post_finding_rejected_with_unknown_evidence(client):
    response = client.post("/api/findings", json=_draft(evidence_ids=["gl:1", "fake:9"]))
    assert response.status_code == 422
    assert "fake:9" in response.json()["detail"]
