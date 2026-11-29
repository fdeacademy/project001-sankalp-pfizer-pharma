"""FastAPI entrypoint for deterministic business workflows and a synthetic guide."""

import logging
import os
from datetime import date
from pathlib import Path

from fastapi import FastAPI, HTTPException
from fastapi.encoders import jsonable_encoder
from fastapi.responses import FileResponse, JSONResponse
from pydantic import BaseModel, ConfigDict, Field
from dotenv import load_dotenv

from agent.data_access import DataSourceError
from agent.rag import (
    GuideNotConfiguredError,
    GuideProviderError,
    SyntheticCorpusError,
    is_guide_configured,
)
from agent.workflows import (
    data_readiness,
    run_claim_review,
    run_claims_report,
    run_guide_question,
)

app = FastAPI(title="Project Sankalp read-only pilot")
ROOT = Path(__file__).resolve().parent
load_dotenv(ROOT / ".env", override=False)
logger = logging.getLogger(__name__)


class StrictRequest(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ClaimReviewRequest(StrictRequest):
    claim_no: str = Field(min_length=1, max_length=80)


class ClaimsReportRequest(StrictRequest):
    period_start: date
    period_end: date
    stockist_code: str | None = Field(default=None, min_length=1, max_length=80)


class GuideQuestionRequest(StrictRequest):
    question: str = Field(min_length=1, max_length=500)


MAX_SOURCE_REFS_IN_RESPONSE = 100


@app.get("/api/health")
def health():
    """Confirm the app is alive and its required source extracts are loadable."""
    try:
        sources = data_readiness()
    except DataSourceError:
        logger.exception("Readiness check failed while loading source extracts")
        return JSONResponse(
            status_code=503,
            content={
                "ok": False,
                "workflow": "deterministic_read_only",
                "data_ready": False,
                "error": "Required source data is unavailable or invalid.",
            },
        )
    return {
        "ok": True,
        "workflow": "deterministic_read_only",
        "data": sources,
        "model_key_required": False,
        "synthetic_guide_configured": is_guide_configured(),
    }


@app.post("/api/claims/review")
def review_claim(body: ClaimReviewRequest):
    """Review one exact claim identifier and return source-linked diagnostics."""
    try:
        state = run_claim_review(body.claim_no)
    except DataSourceError:
        logger.exception("Claim review unavailable because source extracts failed validation")
        return _source_unavailable_response()
    if state["status"] == "invalid_request":
        raise HTTPException(status_code=422, detail=state["error"])
    payload = {
        "status": state["status"],
        "result": jsonable_encoder(state["result"]),
    }
    if state["status"] == "not_found":
        return JSONResponse(status_code=404, content=payload)
    return payload


@app.post("/api/reports/claims")
def report_claims(body: ClaimsReportRequest):
    """Return a descriptive, source-linked claims-register report."""
    try:
        state = run_claims_report(
            period_start=body.period_start,
            period_end=body.period_end,
            stockist_code=body.stockist_code,
        )
    except DataSourceError:
        logger.exception("Claims report unavailable because source extracts failed validation")
        return _source_unavailable_response()
    if state["status"] == "invalid_request":
        raise HTTPException(status_code=422, detail=state["error"])

    payload = jsonable_encoder(state["result"])
    report = payload["report"]
    source_refs = report["included_source_refs"]
    report["included_source_refs"] = source_refs[:MAX_SOURCE_REFS_IN_RESPONSE]
    report["source_refs_returned"] = len(report["included_source_refs"])
    report["source_refs_truncated"] = len(source_refs) > MAX_SOURCE_REFS_IN_RESPONSE
    return {"status": state["status"], "result": payload}


@app.post("/api/guide/ask")
def ask_synthetic_guide(body: GuideQuestionRequest):
    """Answer scoped project-guide questions from the synthetic RAG corpus."""
    try:
        state = run_guide_question(body.question)
    except GuideNotConfiguredError as exc:
        raise HTTPException(status_code=503, detail=str(exc)) from exc
    except SyntheticCorpusError:
        logger.exception("Synthetic guide corpus is unavailable or invalid")
        raise HTTPException(
            status_code=503,
            detail="Synthetic guide material is unavailable.",
        ) from None
    except GuideProviderError:
        logger.exception("Synthetic guide model provider request failed")
        raise HTTPException(
            status_code=502,
            detail="The guide model provider could not complete the request.",
        ) from None

    if state["status"] == "invalid_request":
        raise HTTPException(status_code=422, detail=state["error"])
    return {
        "status": state["status"],
        "result": jsonable_encoder(state["result"]),
        "retrieval_scope": "synthetic_guide_only",
        "source_data_sent_to_model": False,
        "user_question_sent_to_model": state["status"] == "guide_answered",
    }


def _source_unavailable_response() -> JSONResponse:
    return JSONResponse(
        status_code=503,
        content={
            "error": "Required source data is unavailable or invalid.",
            "code": "data_not_ready",
        },
    )


@app.get("/")
def index():
    return FileResponse(ROOT / "public" / "index.html")


# On Vercel the public/ folder is served by the platform, and Vercel's docs say not to
# mount it. On your laptop nothing serves it, so mount it only when not on Vercel.
if not os.getenv("VERCEL"):
    from fastapi.staticfiles import StaticFiles

    app.mount("/", StaticFiles(directory=ROOT / "public"), name="public")
