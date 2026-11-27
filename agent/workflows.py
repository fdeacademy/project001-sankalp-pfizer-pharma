"""Read-only claim/report workflows and a separate synthetic-guide branch."""

from dataclasses import dataclass
from datetime import date, datetime
from functools import lru_cache
from typing import Literal, TypedDict

from langgraph.graph import END, START, StateGraph

from agent.data_access import ClaimRecord, SourceDataset, SourceRef
from agent.rag import (
    SyntheticDocument,
    generate_grounded_answer,
    retrieve_synthetic_documents,
    validate_guide_question,
)
from agent.rules import ClaimsReport, ClaimDiagnostics, claims_report, diagnose_claim

TaskName = Literal["claim_review", "claims_report", "guide_help"]
WorkflowStatus = Literal[
    "needs_review",
    "not_found",
    "descriptive_report",
    "guide_answered",
    "guide_no_context",
    "invalid_request",
]
MAX_CLAIM_NUMBER_LENGTH = 80
MAX_STOCKIST_CODE_LENGTH = 80
MAX_REPORT_DAYS = 366
SOURCE_COVERAGE_START = date(2024, 4, 1)
SOURCE_COVERAGE_END = date(2026, 9, 30)


@dataclass(frozen=True)
class CheckResult:
    check_id: str
    status: Literal["passed", "not_found", "candidate", "needs_review", "not_assessable"]
    detail: str
    evidence: tuple[SourceRef, ...] = ()


@dataclass(frozen=True)
class ClaimReviewResult:
    status: Literal["needs_review", "not_found"]
    claim_no: str
    claim_records: tuple[dict[str, str], ...]
    diagnostics: tuple[ClaimDiagnostics, ...]
    checks: tuple[CheckResult, ...]
    summary: str
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class ClaimsReportResult:
    status: Literal["descriptive_report"]
    report: ClaimsReport
    summary: str
    limitations: tuple[str, ...]


@dataclass(frozen=True)
class GuideCitation:
    document_id: str
    title: str
    source_file: str
    synthetic: bool


@dataclass(frozen=True)
class GuideAnswer:
    answer: str
    citations: tuple[GuideCitation, ...]
    limitations: tuple[str, ...]


WorkflowResult = ClaimReviewResult | ClaimsReportResult | GuideAnswer


class WorkflowState(TypedDict, total=False):
    task: TaskName
    claim_no: str
    period_start: date
    period_end: date
    stockist_code: str | None
    question: str
    retrieved_documents: tuple[SyntheticDocument, ...]
    status: WorkflowStatus
    error: str
    result: WorkflowResult


def build_workflow(dataset: SourceDataset):
    """Build deterministic business workflows and an isolated synthetic guide branch."""

    def validate_request(state: WorkflowState) -> dict:
        task = state.get("task")
        if task == "claim_review":
            claim_no = state.get("claim_no")
            if not isinstance(claim_no, str) or not claim_no.strip():
                return _invalid("claim_no must be a non-empty string")
            if len(claim_no) > MAX_CLAIM_NUMBER_LENGTH:
                return _invalid(
                    f"claim_no must be at most {MAX_CLAIM_NUMBER_LENGTH} characters"
                )
            return {}

        if task == "claims_report":
            start = state.get("period_start")
            end = state.get("period_end")
            if not _is_date(start) or not _is_date(end):
                return _invalid("period_start and period_end must be dates")
            if end < start:
                return _invalid("period_end must be on or after period_start")
            if start < SOURCE_COVERAGE_START or end > SOURCE_COVERAGE_END:
                return _invalid(
                    "report period must be within the documented source coverage "
                    "(2024-04-01 through 2026-09-30)"
                )
            if (end - start).days + 1 > MAX_REPORT_DAYS:
                return _invalid(
                    f"report period must not exceed {MAX_REPORT_DAYS} calendar days"
                )
            stockist_code = state.get("stockist_code")
            if stockist_code is not None:
                if not isinstance(stockist_code, str) or not stockist_code.strip():
                    return _invalid("stockist_code must be non-empty when supplied")
                if len(stockist_code) > MAX_STOCKIST_CODE_LENGTH:
                    return _invalid(
                        f"stockist_code must be at most "
                        f"{MAX_STOCKIST_CODE_LENGTH} characters"
                    )
            return {}

        if task == "guide_help":
            question = state.get("question")
            error = validate_guide_question(question)
            if error:
                return _invalid(error)
            return {}

        return _invalid(
            "task must be 'claim_review', 'claims_report', or 'guide_help'"
        )

    def route_task(state: WorkflowState) -> str:
        if state.get("status") == "invalid_request":
            return END
        if state.get("task") == "claim_review":
            return "claim_review"
        if state.get("task") == "claims_report":
            return "claims_report"
        if state.get("task") == "guide_help":
            return "guide_retrieve"
        return END

    def retrieve_guide_context(state: WorkflowState) -> dict:
        question = state["question"]
        documents = retrieve_synthetic_documents(question)
        if not documents:
            return {
                "status": "guide_no_context",
                "result": GuideAnswer(
                    answer=(
                        "The synthetic project guide has no relevant material for "
                        "that question. It does not retrieve claim or client records."
                    ),
                    citations=(),
                    limitations=(
                        "No model call was made because no synthetic guide documents matched.",
                    ),
                ),
            }
        return {"retrieved_documents": documents}

    def generate_guide_response(state: WorkflowState) -> dict:
        documents = state["retrieved_documents"]
        answer = generate_grounded_answer(state["question"], documents)
        citations = tuple(
            GuideCitation(
                document_id=document["id"],
                title=document["title"],
                source_file=document["source_file"],
                synthetic=document["synthetic"],
            )
            for document in documents
        )
        return {
            "status": "guide_answered",
            "result": GuideAnswer(
                answer=answer,
                citations=citations,
                limitations=(
                    "The answer is generated from synthetic training guidance only.",
                    "It is not policy, legal advice, claim adjudication, or a financial decision.",
                ),
            ),
        }

    def route_after_retrieval(state: WorkflowState) -> str:
        if state.get("status") == "guide_no_context":
            return END
        return "guide_generate"

    def run_claim_review(state: WorkflowState) -> dict:
        claim_no = state["claim_no"]
        matches = dataset.claims_by_number(claim_no)
        if not matches:
            result = ClaimReviewResult(
                status="not_found",
                claim_no=claim_no,
                claim_records=(),
                diagnostics=(),
                checks=(
                    CheckResult(
                        check_id="exact_claim_lookup",
                        status="not_found",
                        detail="No exact claim_no match in the supplied claims extract.",
                    ),
                ),
                summary="No exact claim record was found in the supplied extract.",
                limitations=("No fuzzy or normalized identifier matching was performed.",),
            )
            return {"status": "not_found", "result": result}

        if len(matches) > 1:
            refs = tuple(claim.source.ref for claim in matches)
            result = ClaimReviewResult(
                status="needs_review",
                claim_no=claim_no,
                claim_records=tuple(_claim_values(claim) for claim in matches),
                diagnostics=(),
                checks=(
                    CheckResult(
                        check_id="exact_claim_lookup",
                        status="needs_review",
                        detail=(
                            "Multiple source rows have this exact claim_no; no row "
                            "was selected as authoritative."
                        ),
                        evidence=refs,
                    ),
                ),
                summary="Multiple exact claim rows need source-owner review.",
                limitations=(
                    "Repeated claim numbers are not automatically treated as duplicates.",
                    "No claim eligibility, approval, rejection, or financial action was determined.",
                ),
            )
            return {"status": "needs_review", "result": result}

        claim = matches[0]
        diagnostics = diagnose_claim(claim, dataset)
        batch_refs = diagnostics.batch_master_refs
        checks = [
            CheckResult(
                check_id="exact_claim_lookup",
                status="passed",
                detail="One exact claim_no source row was found.",
                evidence=(claim.source.ref,),
            ),
            CheckResult(
                check_id="prior_stockist_batch_history",
                status=(
                    "candidate"
                    if diagnostics.prior_history_candidate_refs
                    else "passed"
                ),
                detail=(
                    "Other rows share the raw stockist_code and batch_no; this is a "
                    "history candidate, not a duplicate determination."
                    if diagnostics.prior_history_candidate_refs
                    else "No other matching raw stockist_code and batch_no rows were found."
                ),
                evidence=diagnostics.prior_history_candidate_refs,
            ),
            CheckResult(
                check_id="batch_master_presence",
                status="passed" if batch_refs else "not_assessable",
                detail=(
                    "Batch is present in the supplied batch master."
                    if batch_refs
                    else "Batch is absent from the supplied batch master; historical completeness is unknown."
                ),
                evidence=batch_refs,
            ),
            CheckResult(
                check_id="claim_to_credit_elapsed_days",
                status="not_assessable",
                detail=(
                    f"{diagnostics.elapsed_date_basis}. "
                    + (
                        f"Recorded elapsed days: "
                        f"{diagnostics.elapsed_claim_to_credit_calendar_days}."
                        if diagnostics.elapsed_claim_to_credit_calendar_days is not None
                        else "One or both recorded dates are missing."
                    )
                ),
                evidence=(claim.source.ref,),
            ),
        ]
        result = ClaimReviewResult(
            status="needs_review",
            claim_no=claim_no,
            claim_records=(_claim_values(claim),),
            diagnostics=(diagnostics,),
            checks=tuple(checks),
            summary="Review the supplied claim evidence before deciding claim treatment.",
            limitations=(
                "The claim_date field is not confirmed as the authoritative first-received date.",
                "History matches are candidates only; they do not prove duplicate or recoverable claims.",
                "Presence or absence in the supplied batch master does not establish claim eligibility.",
                "No policy eligibility, SLA breach, approval, rejection, or financial action was determined.",
            ),
        )
        return {"status": "needs_review", "result": result}

    def run_claims_report(state: WorkflowState) -> dict:
        report = claims_report(
            dataset=dataset,
            period_start=state["period_start"],
            period_end=state["period_end"],
            stockist_code=state.get("stockist_code"),
        )
        result = ClaimsReportResult(
            status="descriptive_report",
            report=report,
            summary=(
                f"Descriptive view of {report.row_count} raw claim rows by "
                f"{report.date_basis}."
            ),
            limitations=(
                "This is an extract view, not a signed financial reconciliation.",
                "Missing monetary values are not treated as zero.",
                "Rows with missing claim_date cannot be assigned to the requested period; their count is reported for the selected stockist scope.",
                "Raw rows are included; no deduplication was performed.",
                "No claim eligibility, SLA, or financial decision was determined.",
            ),
        )
        return {"status": "descriptive_report", "result": result}

    builder = StateGraph(WorkflowState)
    builder.add_node("validate_request", validate_request)
    builder.add_node("guide_retrieve", retrieve_guide_context)
    builder.add_node("guide_generate", generate_guide_response)
    builder.add_node("claim_review", run_claim_review)
    builder.add_node("claims_report", run_claims_report)
    builder.add_edge(START, "validate_request")
    builder.add_conditional_edges(
        "validate_request",
        route_task,
        {
            "claim_review": "claim_review",
            "claims_report": "claims_report",
            "guide_retrieve": "guide_retrieve",
            END: END,
        },
    )
    builder.add_conditional_edges(
        "guide_retrieve",
        route_after_retrieval,
        {"guide_generate": "guide_generate", END: END},
    )
    builder.add_edge("guide_generate", END)
    builder.add_edge("claim_review", END)
    builder.add_edge("claims_report", END)
    return builder.compile()


@lru_cache(maxsize=1)
def _default_dataset() -> SourceDataset:
    return SourceDataset.load()


@lru_cache(maxsize=1)
def _default_workflow():
    return build_workflow(_default_dataset())


def data_readiness() -> dict[str, int | bool]:
    dataset = _default_dataset()
    return {
        "ready": True,
        "claim_rows": len(dataset.claims),
        "batch_rows": len(dataset.batches),
        "stockist_rows": len(dataset.stockists),
        "sku_rows": len(dataset.skus),
    }


def run_claim_review(claim_no: str) -> WorkflowState:
    return _default_workflow().invoke(
        {"task": "claim_review", "claim_no": claim_no}
    )


def run_claims_report(
    period_start: date,
    period_end: date,
    stockist_code: str | None = None,
) -> WorkflowState:
    return _default_workflow().invoke(
        {
            "task": "claims_report",
            "period_start": period_start,
            "period_end": period_end,
            "stockist_code": stockist_code,
        }
    )


def run_guide_question(question: str) -> WorkflowState:
    return _default_workflow().invoke(
        {"task": "guide_help", "question": question}
    )


def _invalid(message: str) -> dict:
    return {"status": "invalid_request", "error": message}


def _is_date(value: object) -> bool:
    return isinstance(value, date) and not isinstance(value, datetime)


def _claim_values(claim: ClaimRecord) -> dict[str, str]:
    return dict(claim.source.raw)
