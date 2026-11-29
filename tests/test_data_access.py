import csv
from pathlib import Path

import pytest

from agent.data_access import DataSourceError, SourceDataset


CLAIM_HEADERS = [
    "claim_no", "claim_date", "stockist_code", "batch_no", "qty_claimed",
    "claim_value_inr", "credit_note_date", "credit_value_inr",
]


def _write_csv(path: Path, headers: list[str], rows: list[list[str]]) -> None:
    with path.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(headers)
        writer.writerows(rows)


@pytest.fixture
def source_dir(tmp_path: Path) -> Path:
    _write_csv(
        tmp_path / "expiry_claims.csv",
        CLAIM_HEADERS,
        [
            ["CLM-1", "18-04-2024", "STK1", "B1", "2", "3,936.80", "2024-05-30", "3936.80"],
            ["CLM-1", "18-04-2024", "STK1", "B1", "2", "3,936.80", "2024-05-30", "3936.80"],
            ["CLM-2", "25-Apr-2024", "STK2", "B2", "3", "", "", "100"],
        ],
    )
    _write_csv(
        tmp_path / "batch_master.csv",
        ["batch_no", "sku_code", "mfg_date", "expiry_date", "batch_qty_packs"],
        [["B1", "SKU1", "01-01-2024", "31-12-2025", "500"]],
    )
    _write_csv(
        tmp_path / "stockist_master.csv",
        ["stockist_code", "stockist_name"],
        [["STK1", "Example Stockist"]],
    )
    _write_csv(
        tmp_path / "sku_master.csv",
        ["sku_code", "product_description"],
        [["SKU1", "Example product"]],
    )
    return tmp_path


def test_loads_typed_values_and_preserves_original_source_rows(source_dir: Path):
    dataset = SourceDataset.load(source_dir)
    first = dataset.claims[0]
    assert first.claim_date.isoformat() == "2024-04-18"
    assert str(first.claim_value_inr) == "3936.80"
    assert first.source.ref.source_row == 2
    assert first.source.raw["claim_date"] == "18-04-2024"


def test_source_row_map_preserves_original_rows_after_deduplication(source_dir: Path):
    import json

    row_map = {
        "format_version": 1,
        "source_files": {
            "expiry_claims.csv": [12, 19, 25],
            "batch_master.csv": [8],
            "stockist_master.csv": [4],
            "sku_master.csv": [6],
        },
    }
    (source_dir / "source_row_map.json").write_text(
        json.dumps(row_map),
        encoding="utf-8",
    )

    dataset = SourceDataset.load(source_dir)

    assert dataset.claims[0].source.ref.source_row == 12
    assert dataset.claims[1].source.ref.source_row == 19
    assert dataset.batches[0].source.ref.source_row == 8
    assert dataset.stockists[0].source.ref.source_row == 4
    assert dataset.skus[0].source.ref.source_row == 6


def test_source_row_map_rejects_non_increasing_lineage(source_dir: Path):
    import json

    (source_dir / "source_row_map.json").write_text(
        json.dumps(
            {
                "format_version": 1,
                "source_files": {"expiry_claims.csv": [12, 12, 25]},
            }
        ),
        encoding="utf-8",
    )

    with pytest.raises(DataSourceError, match="invalid source row numbers"):
        SourceDataset.load(source_dir)


def test_refined_dataset_maps_cleaned_rows_to_original_source_rows():
    import json

    project_root = Path(__file__).resolve().parents[1]
    data_dir = project_root / "data" / "refined"
    row_map = json.loads(
        (data_dir / "source_row_map.json").read_text(encoding="utf-8")
    )["source_files"]["expiry_claims.csv"]
    dataset = SourceDataset.load(data_dir)
    shifted_index = next(
        index for index, original_row in enumerate(row_map)
        if original_row != index + 2
    )

    assert dataset.claims[shifted_index].source.ref.source_row == row_map[shifted_index]


def test_exact_lookup_returns_all_rows_without_normalizing(source_dir: Path):
    dataset = SourceDataset.load(source_dir)
    assert len(dataset.claims_by_number("CLM-1")) == 2
    assert dataset.claims_by_number(" clm-1 ") == ()


def test_bad_dates_fail_with_source_location(source_dir: Path):
    path = source_dir / "expiry_claims.csv"
    contents = path.read_text(encoding="utf-8")
    path.write_text(contents.replace("18-04-2024", "not-a-date"), encoding="utf-8")
    with pytest.raises(DataSourceError, match=r"expiry_claims.csv:2"):
        SourceDataset.load(source_dir)


def test_missing_required_source_fails_explicitly(source_dir: Path):
    (source_dir / "stockist_master.csv").unlink()
    with pytest.raises(DataSourceError, match="stockist_master.csv"):
        SourceDataset.load(source_dir)


def test_missing_sku_master_fails_explicitly(source_dir: Path):
    (source_dir / "sku_master.csv").unlink()
    with pytest.raises(DataSourceError, match="sku_master.csv"):
        SourceDataset.load(source_dir)


def test_relative_data_directory_is_resolved_from_project_root(monkeypatch):
    from agent.data_access import default_data_dir

    monkeypatch.setenv("SANKALP_DATA_DIR", "data/packaged")
    resolved = default_data_dir()
    assert resolved.name == "packaged"
    assert resolved.parent.name == "data"


def test_default_data_directory_is_refined_dataset(monkeypatch):
    from agent.data_access import default_data_dir

    monkeypatch.delenv("SANKALP_DATA_DIR", raising=False)
    monkeypatch.delenv("VERCEL", raising=False)
    expected = Path(__file__).resolve().parents[1] / "data" / "refined"
    assert default_data_dir() == expected


def test_vercel_uses_the_explicit_data_directory(monkeypatch):
    from agent.data_access import default_data_dir

    monkeypatch.setenv("SANKALP_DATA_DIR", "tests/fixtures/demo")
    monkeypatch.setenv("VERCEL", "1")
    assert default_data_dir().name == "demo"
