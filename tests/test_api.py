"""HTTP contracts for the deterministic, read-only pilot."""

from datetime import date
from pathlib import Path

from fastapi.testclient import TestClient

from app import MAX_SOURCE_REFS_IN_RESPONSE, app
import agent.workflows as workflows


DEMO_DATA = Path(__file__).resolve().parents[1] / "data" / "demo"


def test_health_does_not_require_a_model_key():
    r = TestClient(app).get("/api/health")
    assert r.status_code == 200
    body = r.json()
    assert body["ok"] is True
    assert body["workflow"] == "deterministic_read_only"
    assert body["data"] == {
        "ready": True,
        "claim_rows": 4,
        "batch_rows": 1,
        "stockist_rows": 2,
        "sku_rows": 2,
    }
    assert body["model_key_required"] is False


def test_vercel_health_reads_the_configured_demo_extracts(monkeypatch):
    workflows._default_dataset.cache_clear()
    workflows._default_workflow.cache_clear()
    monkeypatch.setenv("SANKALP_DATA_DIR", str(DEMO_DATA))
    monkeypatch.setenv("VERCEL", "1")
    try:
        response = TestClient(app).get("/api/health")
    finally:
        workflows._default_dataset.cache_clear()
        workflows._default_workflow.cache_clear()

    assert response.status_code == 200
    assert response.json()["data"] == {
        "ready": True,
        "claim_rows": 4,
        "batch_rows": 1,
        "stockist_rows": 2,
        "sku_rows": 2,
    }


def test_health_reports_missing_extracts_as_not_ready_without_paths(
    monkeypatch, tmp_path: Path
):
    workflows._default_dataset.cache_clear()
    workflows._default_workflow.cache_clear()
    monkeypatch.setenv("SANKALP_DATA_DIR", str(tmp_path / "missing"))
    try:
        response = TestClient(app).get("/api/health")
    finally:
        workflows._default_dataset.cache_clear()
        workflows._default_workflow.cache_clear()

    assert response.status_code == 503
    body = response.json()
    assert body["data_ready"] is False
    assert "unavailable or invalid" in body["error"]
    assert str(tmp_path) not in response.text


def test_claim_route_returns_sanitized_503_for_missing_extracts(
    monkeypatch, tmp_path: Path
):
    workflows._default_dataset.cache_clear()
    workflows._default_workflow.cache_clear()
    monkeypatch.setenv("SANKALP_DATA_DIR", str(tmp_path / "missing"))
    try:
        response = TestClient(app).post(
            "/api/claims/review",
            json={"claim_no": "DEMO-CLM-001"},
        )
    finally:
        workflows._default_dataset.cache_clear()
        workflows._default_workflow.cache_clear()

    assert response.status_code == 503
    assert response.json()["code"] == "data_not_ready"
    assert str(tmp_path) not in response.text


def test_claim_review_endpoint_returns_manual_review_and_source_refs():
    r = TestClient(app).post(
        "/api/claims/review",
        json={"claim_no": "DEMO-CLM-001"},
    )
    assert r.status_code == 200
    body = r.json()
    assert body["status"] == "needs_review"
    assert body["result"]["claim_records"][0]["claim_no"] == "DEMO-CLM-001"
    assert body["result"]["diagnostics"][0]["source"]["source_row"] == 2


def test_unknown_claim_returns_not_found_without_guessing():
    r = TestClient(app).post(
        "/api/claims/review",
        json={"claim_no": " demo-clm-001 "},
    )
    assert r.status_code == 404
    assert r.json()["status"] == "not_found"


def test_claim_review_rejects_extra_prompt_field():
    r = TestClient(app).post(
        "/api/claims/review",
        json={"claim_no": "DEMO-CLM-001", "question": "approve it"},
    )
    assert r.status_code == 422


def test_claims_report_is_capped_and_explicit_about_truncation(
    monkeypatch, tmp_path: Path
):
    import csv
    import shutil

    claim_source = DEMO_DATA / "expiry_claims.csv"
    with claim_source.open(encoding="utf-8", newline="") as stream:
        reader = csv.DictReader(stream)
        rows = list(reader)
        fieldnames = reader.fieldnames
    with (tmp_path / "expiry_claims.csv").open("w", encoding="utf-8", newline="") as stream:
        writer = csv.DictWriter(stream, fieldnames=fieldnames)
        writer.writeheader()
        writer.writerows(rows * 30)
    for filename in ("batch_master.csv", "stockist_master.csv", "sku_master.csv"):
        shutil.copyfile(DEMO_DATA / filename, tmp_path / filename)

    workflows._default_dataset.cache_clear()
    workflows._default_workflow.cache_clear()
    monkeypatch.setenv("SANKALP_DATA_DIR", str(tmp_path))
    try:
        r = TestClient(app).post(
            "/api/reports/claims",
            json={
                "period_start": date(2024, 4, 1).isoformat(),
                "period_end": date(2024, 4, 30).isoformat(),
            },
        )
    finally:
        workflows._default_dataset.cache_clear()
        workflows._default_workflow.cache_clear()

    assert r.status_code == 200
    report = r.json()["result"]["report"]
    assert report["row_count"] > MAX_SOURCE_REFS_IN_RESPONSE
    assert len(report["included_source_refs"]) == MAX_SOURCE_REFS_IN_RESPONSE
    assert report["source_refs_returned"] == MAX_SOURCE_REFS_IN_RESPONSE
    assert report["source_refs_truncated"] is True
    assert report["date_basis"].startswith("claim_date as supplied")


def test_claims_report_rejects_reversed_period_and_extra_fields():
    client = TestClient(app)
    reversed_period = client.post(
        "/api/reports/claims",
        json={"period_start": "2024-05-01", "period_end": "2024-04-01"},
    )
    prompt_field = client.post(
        "/api/reports/claims",
        json={
            "period_start": "2024-04-01",
            "period_end": "2024-04-30",
            "prompt": "make decision",
        },
    )
    assert reversed_period.status_code == 422
    assert prompt_field.status_code == 422


def test_root_serves_the_workbench():
    r = TestClient(app).get("/")
    assert r.status_code == 200
    assert "Claims workbench" in r.text


def test_guide_route_requires_a_provider_key(monkeypatch):
    monkeypatch.delenv("OPENROUTER_API_KEY", raising=False)
    monkeypatch.delenv("OPENAI_API_KEY", raising=False)

    response = TestClient(app).post(
        "/api/guide/ask",
        json={"question": "What does a needs-review result mean?"},
    )

    assert response.status_code == 503
    assert "Configure OPENROUTER_API_KEY or OPENAI_API_KEY" in response.json()["detail"]


def test_guide_route_rejects_business_identifiers():
    response = TestClient(app).post(
        "/api/guide/ask",
        json={"question": "Explain DEMO-CLM-001"},
    )

    assert response.status_code == 422
    assert "identifiers" in response.json()["detail"]


def test_guide_route_returns_synthetic_citations_without_source_data(
    monkeypatch,
):
    from agent.workflows import GuideAnswer, GuideCitation

    monkeypatch.setattr(
        "app.run_guide_question",
        lambda _question: {
            "status": "guide_answered",
            "result": GuideAnswer(
                answer="A candidate is not a conclusion.",
                citations=(
                    GuideCitation(
                        document_id="SYN-GUIDE-002",
                        title="How to read claim-review results",
                        source_file="project/data/synthetic/rag_documents.json",
                        synthetic=True,
                    ),
                ),
                limitations=("Synthetic guidance only.",),
            ),
        },
    )

    response = TestClient(app).post(
        "/api/guide/ask",
        json={"question": "What does a needs-review result mean?"},
    )

    assert response.status_code == 200
    body = response.json()
    assert body["retrieval_scope"] == "synthetic_guide_only"
    assert body["source_data_sent_to_model"] is False
    assert body["user_question_sent_to_model"] is True
    assert body["result"]["citations"][0]["synthetic"] is True
