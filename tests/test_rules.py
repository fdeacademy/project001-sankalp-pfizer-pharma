import csv
from datetime import date
from pathlib import Path

from agent.data_access import SourceDataset
from agent.rules import claims_report, diagnose_claim


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


def _write_report_fixture(directory: Path) -> None:
    _write_csv(
        directory / "expiry_claims.csv",
        [
            "claim_no", "claim_date", "stockist_code", "batch_no", "qty_claimed",
            "claim_value_inr", "credit_note_date", "credit_value_inr",
        ],
        [
            ["CLM-1", "18-04-2024", "STK1", "B1", "2", "3,936.80", "2024-05-30", "3936.80"],
            ["CLM-1", "18-04-2024", "STK1", "B1", "2", "3,936.80", "2024-05-30", "3936.80"],
            ["CLM-2", "25-Apr-2024", "STK2", "B2", "3", "", "", "100"],
        ],
    )
    _write_csv(
        directory / "batch_master.csv",
        ["batch_no", "sku_code", "mfg_date", "expiry_date", "batch_qty_packs"],
        [["B1", "SKU1", "01-01-2024", "31-12-2025", "500"]],
    )
    _write_csv(
        directory / "stockist_master.csv",
        ["stockist_code", "stockist_name"],
        [["STK1", "Example Stockist"]],
    )
    _write_csv(
        directory / "sku_master.csv",
        ["sku_code", "product_description"],
        [["SKU1", "Example product"]],
    )


def test_claim_diagnostics_are_candidates_not_decisions():
    dataset = SourceDataset.load(
        Path(__file__).resolve().parent / "fixtures" / "demo"
    )
    claim = dataset.claims_by_number("DEMO-CLM-001")[0]
    result = diagnose_claim(claim, dataset)

    assert result.source.source_file == "expiry_claims.csv"
    assert result.source.source_row == 2
    assert result.prior_history_candidate_refs
    assert len(result.batch_master_refs) == 1
    assert result.elapsed_claim_to_credit_calendar_days == 25
    assert "not an SLA determination" in result.elapsed_date_basis


def test_claim_report_keeps_raw_rows_and_marks_partial_amounts():
    dataset = SourceDataset.load(
        Path(__file__).resolve().parent / "fixtures" / "demo"
    )
    report = claims_report(
        dataset,
        period_start=date(2024, 4, 18),
        period_end=date(2024, 4, 18),
        stockist_code="STK-DEMO-01",
    )

    assert report.row_count == 1
    assert report.claim_value_inr.non_missing_count == 1
    assert report.claim_value_inr.missing_count == 0
    assert report.duplicate_treatment.startswith("Raw rows included")
    assert report.included_source_refs[0].source_row == 2


def test_report_marks_missing_values_and_duplicate_raw_rows(tmp_path: Path):
    _write_report_fixture(tmp_path)
    dataset = SourceDataset.load(tmp_path)
    report = claims_report(
        dataset,
        period_start=date(2024, 4, 18),
        period_end=date(2024, 4, 25),
    )

    assert report.row_count == 3
    assert report.claim_value_inr.non_missing_count == 2
    assert report.claim_value_inr.missing_count == 1
    assert report.claim_value_inr.complete is False
    assert str(report.claim_value_inr.sum_of_non_missing_values) == "7873.60"
    assert len(report.exact_full_row_duplicate_groups) == 1
    assert "no deduplication" in report.duplicate_treatment


def test_report_rejects_reversed_period():
    dataset = SourceDataset.load(
        Path(__file__).resolve().parent / "fixtures" / "demo"
    )
    try:
        claims_report(
            dataset,
            period_start=date(2024, 5, 1),
            period_end=date(2024, 4, 1),
        )
    except ValueError as error:
        assert str(error) == "period_end must be on or after period_start"
    else:
        raise AssertionError("Reversed report period should be rejected")
