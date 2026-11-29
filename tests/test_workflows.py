from datetime import date
from pathlib import Path

from fastapi.encoders import jsonable_encoder

from agent.data_access import SourceDataset
from agent.workflows import build_workflow


def _workflow():
    data = Path(__file__).resolve().parent / "fixtures" / "demo"
    return build_workflow(SourceDataset.load(data))


def test_claim_review_returns_source_linked_manual_review_outcome():
    result = _workflow().invoke(
        {"task": "claim_review", "claim_no": "DEMO-CLM-001"}
    )

    assert result["status"] == "needs_review"
    review = result["result"]
    assert review.claim_records[0]["claim_no"] == "DEMO-CLM-001"
    assert review.diagnostics[0].source.source_row == 2
    history = next(
        check for check in review.checks
        if check.check_id == "prior_stockist_batch_history"
    )
    assert history.status == "candidate"
    assert history.evidence[0].source_row == 3
    assert "not a duplicate" in history.detail


def test_claim_review_does_not_choose_between_repeated_claim_numbers():
    result = _workflow().invoke(
        {"task": "claim_review", "claim_no": "DEMO-CLM-DUP"}
    )

    assert result["status"] == "needs_review"
    review = result["result"]
    lookup = review.checks[0]
    assert lookup.status == "needs_review"
    assert len(lookup.evidence) == 2
    assert review.diagnostics == ()


def test_claim_review_unknown_identifier_is_exact_not_found():
    result = _workflow().invoke(
        {"task": "claim_review", "claim_no": " demo-clm-001 "}
    )

    assert result["status"] == "not_found"
    assert result["result"].checks[0].status == "not_found"


def test_invalid_claim_request_stops_before_lookup():
    result = _workflow().invoke({"task": "claim_review", "claim_no": " "})

    assert result["status"] == "invalid_request"
    assert result["error"] == "claim_no must be a non-empty string"
    assert "result" not in result


def test_claims_report_is_bounded_descriptive_and_lineage_preserving():
    result = _workflow().invoke(
        {
            "task": "claims_report",
            "period_start": date(2024, 4, 1),
            "period_end": date(2024, 4, 30),
            "stockist_code": "STK-DEMO-01",
        }
    )

    assert result["status"] == "descriptive_report"
    report = result["result"].report
    assert report.stockist_code == "STK-DEMO-01"
    assert report.date_basis.startswith("claim_date as supplied")
    assert report.row_count > 0
    assert all(ref.source_file == "expiry_claims.csv" for ref in report.included_source_refs)
    assert "no deduplication" in report.duplicate_treatment
    assert any(
        "cannot be assigned to the requested period" in limitation
        for limitation in result["result"].limitations
    )
    assert jsonable_encoder(result)["status"] == "descriptive_report"


def test_claims_report_rejects_out_of_coverage_and_overlong_periods():
    graph = _workflow()
    outside = graph.invoke(
        {
            "task": "claims_report",
            "period_start": date(2024, 3, 31),
            "period_end": date(2024, 4, 1),
        }
    )
    too_long = graph.invoke(
        {
            "task": "claims_report",
            "period_start": date(2024, 4, 1),
            "period_end": date(2025, 4, 2),
        }
    )

    assert outside["status"] == "invalid_request"
    assert "documented source coverage" in outside["error"]
    assert too_long["status"] == "invalid_request"
    assert "366 calendar days" in too_long["error"]


def test_unknown_task_is_rejected():
    result = _workflow().invoke({"task": "free_text"})

    assert result["status"] == "invalid_request"
    assert "task must be" in result["error"]


def test_guide_graph_uses_retrieved_synthetic_context(monkeypatch):
    import agent.workflows as workflows

    observed = {}

    def fake_answer(question, documents):
        observed["question"] = question
        observed["documents"] = documents
        return "A candidate requires an authorized person's review."

    monkeypatch.setattr(workflows, "generate_grounded_answer", fake_answer)
    result = _workflow().invoke(
        {"task": "guide_help", "question": "What does a needs-review result mean?"}
    )

    assert result["status"] == "guide_answered"
    assert result["result"].answer.startswith("A candidate")
    assert observed["question"] == "What does a needs-review result mean?"
    assert observed["documents"]
    assert all(document["synthetic"] for document in observed["documents"])
    assert all(citation.synthetic for citation in result["result"].citations)


def test_guide_graph_makes_no_model_call_when_retrieval_has_no_match(monkeypatch):
    import agent.workflows as workflows

    def unexpected_model_call(*_args):
        raise AssertionError("The model must not be called without retrieved context.")

    monkeypatch.setattr(workflows, "generate_grounded_answer", unexpected_model_call)
    result = _workflow().invoke(
        {"task": "guide_help", "question": "quasar orchestration"}
    )

    assert result["status"] == "guide_no_context"
    assert result["result"].citations == ()


def test_guide_graph_rejects_identifier_questions_before_retrieval():
    result = _workflow().invoke(
        {"task": "guide_help", "question": "Explain DEMO-CLM-001"}
    )

    assert result["status"] == "invalid_request"
    assert "identifiers" in result["error"]
