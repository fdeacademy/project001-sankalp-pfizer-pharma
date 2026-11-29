"""Non-adjudicative diagnostics over supplied claim and reference rows."""

from collections import defaultdict
from dataclasses import dataclass
from datetime import date
from decimal import Decimal

from agent.data_access import ClaimRecord, SourceDataset, SourceRef


@dataclass(frozen=True)
class ClaimDiagnostics:
    source: SourceRef
    prior_history_candidate_refs: tuple[SourceRef, ...]
    batch_master_refs: tuple[SourceRef, ...]
    elapsed_claim_to_credit_calendar_days: int | None
    elapsed_date_basis: str


@dataclass(frozen=True)
class MonetarySummary:
    non_missing_count: int
    missing_count: int
    sum_of_non_missing_values: Decimal
    complete: bool


@dataclass(frozen=True)
class ClaimsReport:
    period_start: date
    period_end: date
    stockist_code: str | None
    date_basis: str
    row_count: int
    rows_without_claim_date: int
    included_source_refs: tuple[SourceRef, ...]
    claim_value_inr: MonetarySummary
    credit_value_inr: MonetarySummary
    exact_full_row_duplicate_groups: tuple[tuple[SourceRef, ...], ...]
    duplicate_treatment: str


def diagnose_claim(
    claim: ClaimRecord, dataset: SourceDataset
) -> ClaimDiagnostics:
    history = tuple(
        candidate.source.ref
        for candidate in dataset.claims
        if candidate.source.ref != claim.source.ref
        and candidate.stockist_code == claim.stockist_code
        and candidate.batch_no == claim.batch_no
    )
    batch_rows = tuple(
        row.source.ref
        for row in dataset.batches_by_number(claim.batch_no)
    )
    elapsed_days = None
    if claim.claim_date is not None and claim.credit_note_date is not None:
        elapsed_days = (claim.credit_note_date - claim.claim_date).days
    return ClaimDiagnostics(
        source=claim.source.ref,
        prior_history_candidate_refs=history,
        batch_master_refs=batch_rows,
        elapsed_claim_to_credit_calendar_days=elapsed_days,
        elapsed_date_basis=(
            "claim_date to credit_note_date, calendar days; not an SLA determination"
        ),
    )


def claims_report(
    dataset: SourceDataset,
    period_start: date,
    period_end: date,
    stockist_code: str | None = None,
) -> ClaimsReport:
    if period_end < period_start:
        raise ValueError("period_end must be on or after period_start")

    scoped = tuple(
        claim for claim in dataset.claims
        if stockist_code is None or claim.stockist_code == stockist_code
    )
    missing_dates = sum(claim.claim_date is None for claim in scoped)
    included = tuple(
        claim for claim in scoped
        if claim.claim_date is not None
        and period_start <= claim.claim_date <= period_end
    )
    claim_values = tuple(claim.claim_value_inr for claim in included)
    credit_values = tuple(claim.credit_value_inr for claim in included)
    return ClaimsReport(
        period_start=period_start,
        period_end=period_end,
        stockist_code=stockist_code,
        date_basis="claim_date as supplied; descriptive period grouping only",
        row_count=len(included),
        rows_without_claim_date=missing_dates,
        included_source_refs=tuple(claim.source.ref for claim in included),
        claim_value_inr=_monetary_summary(claim_values),
        credit_value_inr=_monetary_summary(credit_values),
        exact_full_row_duplicate_groups=_duplicate_groups(included),
        duplicate_treatment="Raw rows included; no deduplication performed.",
    )


def _monetary_summary(values: tuple[Decimal | None, ...]) -> MonetarySummary:
    present = tuple(value for value in values if value is not None)
    missing_count = len(values) - len(present)
    return MonetarySummary(
        non_missing_count=len(present),
        missing_count=missing_count,
        sum_of_non_missing_values=sum(present, Decimal("0")),
        complete=missing_count == 0,
    )


def _duplicate_groups(
    claims: tuple[ClaimRecord, ...],
) -> tuple[tuple[SourceRef, ...], ...]:
    refs_by_raw_row: dict[tuple[tuple[str, str], ...], list[SourceRef]] = defaultdict(list)
    for claim in claims:
        refs_by_raw_row[tuple(claim.source.raw.items())].append(claim.source.ref)
    return tuple(
        tuple(refs)
        for refs in refs_by_raw_row.values()
        if len(refs) > 1
    )
