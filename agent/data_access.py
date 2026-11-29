"""Typed, read-only access to the supplied claims and reference extracts."""

import csv
import json
import os
import re
from dataclasses import dataclass
from datetime import date, datetime
from decimal import Decimal, InvalidOperation
from pathlib import Path
from types import MappingProxyType
from typing import Mapping


CLAIM_COLUMNS = {
    "claim_no",
    "claim_date",
    "stockist_code",
    "batch_no",
    "qty_claimed",
    "claim_value_inr",
    "credit_note_date",
    "credit_value_inr",
}
BATCH_COLUMNS = {"batch_no", "sku_code", "mfg_date", "expiry_date", "batch_qty_packs"}
STOCKIST_COLUMNS = {"stockist_code", "stockist_name"}
SKU_COLUMNS = {"sku_code", "product_description"}
DATE_FORMATS = ("%Y-%m-%d", "%d-%m-%Y")
AMOUNT_PATTERN = re.compile(r"[+-]?(?:\d+|\d{1,3}(?:,\d{3})+)(?:\.\d+)?")
NAMED_DATE_PATTERN = re.compile(r"(\d{1,2})-([A-Za-z]{3})-(\d{4})")
MONTH_NUMBERS = {
    "jan": 1, "feb": 2, "mar": 3, "apr": 4, "may": 5, "jun": 6,
    "jul": 7, "aug": 8, "sep": 9, "oct": 10, "nov": 11, "dec": 12,
}


class DataSourceError(ValueError):
    """A required source extract is missing or structurally invalid."""


@dataclass(frozen=True)
class SourceRef:
    source_file: str
    source_row: int


@dataclass(frozen=True)
class SourceRow:
    ref: SourceRef
    raw: Mapping[str, str]


@dataclass(frozen=True)
class ClaimRecord:
    source: SourceRow
    claim_no: str
    claim_date: date | None
    stockist_code: str
    batch_no: str
    qty_claimed: int
    claim_value_inr: Decimal | None
    credit_note_date: date | None
    credit_value_inr: Decimal | None


@dataclass(frozen=True)
class BatchRecord:
    source: SourceRow
    batch_no: str
    sku_code: str
    mfg_date: date | None
    expiry_date: date | None
    batch_qty_packs: int


@dataclass(frozen=True)
class StockistRecord:
    source: SourceRow
    stockist_code: str
    stockist_name: str


@dataclass(frozen=True)
class SkuRecord:
    source: SourceRow
    sku_code: str
    product_description: str


@dataclass(frozen=True)
class SourceDataset:
    claims: tuple[ClaimRecord, ...]
    batches: tuple[BatchRecord, ...]
    stockists: tuple[StockistRecord, ...]
    skus: tuple[SkuRecord, ...]

    @classmethod
    def load(cls, data_dir: Path | None = None) -> "SourceDataset":
        directory = data_dir or default_data_dir()
        source_row_map = _load_source_row_map(directory)
        claim_rows = _read_csv(
            directory / "expiry_claims.csv",
            CLAIM_COLUMNS,
            source_row_map.get("expiry_claims.csv"),
        )
        batch_rows = _read_csv(
            directory / "batch_master.csv",
            BATCH_COLUMNS,
            source_row_map.get("batch_master.csv"),
        )
        stockist_rows = _read_csv(
            directory / "stockist_master.csv",
            STOCKIST_COLUMNS,
            source_row_map.get("stockist_master.csv"),
        )
        sku_rows = _read_csv(
            directory / "sku_master.csv",
            SKU_COLUMNS,
            source_row_map.get("sku_master.csv"),
        )
        claims = tuple(_claim_record(row) for row in claim_rows)
        return cls(
            claims=claims,
            batches=tuple(_batch_record(row) for row in batch_rows),
            stockists=tuple(_stockist_record(row) for row in stockist_rows),
            skus=tuple(_sku_record(row) for row in sku_rows),
        )

    def claims_by_number(self, claim_no: str) -> tuple[ClaimRecord, ...]:
        if not claim_no or not claim_no.strip():
            raise ValueError("claim_no must not be empty")
        return tuple(record for record in self.claims if record.claim_no == claim_no)

    def batches_by_number(self, batch_no: str) -> tuple[BatchRecord, ...]:
        if not batch_no or not batch_no.strip():
            raise ValueError("batch_no must not be empty")
        return tuple(row for row in self.batches if row.batch_no == batch_no)

    def stockists_by_code(self, stockist_code: str) -> tuple[StockistRecord, ...]:
        if not stockist_code or not stockist_code.strip():
            raise ValueError("stockist_code must not be empty")
        return tuple(
            row for row in self.stockists if row.stockist_code == stockist_code
        )

    def skus_by_code(self, sku_code: str) -> tuple[SkuRecord, ...]:
        if not sku_code or not sku_code.strip():
            raise ValueError("sku_code must not be empty")
        return tuple(row for row in self.skus if row.sku_code == sku_code)


def default_data_dir() -> Path:
    project_root = Path(__file__).resolve().parents[1]
    configured = os.environ.get("SANKALP_DATA_DIR")
    if configured:
        configured_path = Path(configured).expanduser()
        if not configured_path.is_absolute():
            configured_path = project_root / configured_path
        return configured_path.resolve()

    refined_data = project_root / "data" / "refined"
    packaged_data = project_root / "data" / "packaged"
    if os.environ.get("VERCEL") and packaged_data.is_dir():
        return packaged_data
    if refined_data.is_dir():
        return refined_data
    if packaged_data.is_dir():
        return packaged_data
    return refined_data


def _load_source_row_map(data_dir: Path) -> dict[str, tuple[int, ...]]:
    path = data_dir / "source_row_map.json"
    if not path.exists():
        return {}
    try:
        payload = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as error:
        raise DataSourceError("source_row_map.json is unavailable or invalid") from error

    if not isinstance(payload, dict):
        raise DataSourceError("source_row_map.json has an invalid structure")
    source_files = payload.get("source_files")
    if payload.get("format_version") != 1 or not isinstance(source_files, dict):
        raise DataSourceError("source_row_map.json has an invalid structure")

    row_map: dict[str, tuple[int, ...]] = {}
    for filename, rows in source_files.items():
        if (
            not isinstance(filename, str)
            or not isinstance(rows, list)
            or any(type(row) is not int or row < 2 for row in rows)
            or any(current <= previous for previous, current in zip(rows, rows[1:]))
        ):
            raise DataSourceError("source_row_map.json has invalid source row numbers")
        row_map[filename] = tuple(rows)
    return row_map


def _read_csv(
    path: Path,
    required_columns: set[str],
    source_row_numbers: tuple[int, ...] | None = None,
) -> tuple[SourceRow, ...]:
    try:
        stream = path.open(encoding="utf-8-sig", newline="")
    except FileNotFoundError as error:
        raise DataSourceError(f"Required source extract not found: {path}") from error

    with stream:
        reader = csv.DictReader(stream)
        headers = reader.fieldnames or []
        if len(headers) != len(set(headers)):
            raise DataSourceError(f"Duplicate column names in {path.name}")
        missing = required_columns.difference(headers)
        if missing:
            columns = ", ".join(sorted(missing))
            raise DataSourceError(f"{path.name} is missing required columns: {columns}")

        rows = []
        for line_number, row in enumerate(reader, start=2):
            if None in row or any(value is None for value in row.values()):
                raise DataSourceError(
                    f"Malformed CSV row in {path.name} at source row {line_number}"
                )
            row_index = len(rows)
            if source_row_numbers is not None and row_index >= len(source_row_numbers):
                raise DataSourceError(
                    f"source_row_map.json has too few rows for {path.name}"
                )
            source_row = (
                source_row_numbers[row_index]
                if source_row_numbers is not None
                else line_number
            )
            raw = MappingProxyType(dict(row))
            rows.append(SourceRow(SourceRef(path.name, source_row), raw))
        if source_row_numbers is not None and len(rows) != len(source_row_numbers):
            raise DataSourceError(
                f"source_row_map.json row count does not match {path.name}"
            )
    return tuple(rows)


def _claim_record(source: SourceRow) -> ClaimRecord:
    raw = source.raw
    for field in ("claim_no", "stockist_code", "batch_no"):
        if not raw[field].strip():
            raise DataSourceError(
                f"Blank required value for {field} at "
                f"{source.ref.source_file}:{source.ref.source_row}"
            )
    return ClaimRecord(
        source=source,
        claim_no=raw["claim_no"],
        claim_date=_parse_optional_date(raw["claim_date"], source, "claim_date"),
        stockist_code=raw["stockist_code"],
        batch_no=raw["batch_no"],
        qty_claimed=_parse_integer(raw["qty_claimed"], source, "qty_claimed"),
        claim_value_inr=_parse_optional_decimal(
            raw["claim_value_inr"], source, "claim_value_inr"
        ),
        credit_note_date=_parse_optional_date(
            raw["credit_note_date"], source, "credit_note_date"
        ),
        credit_value_inr=_parse_optional_decimal(
            raw["credit_value_inr"], source, "credit_value_inr"
        ),
    )


def _batch_record(source: SourceRow) -> BatchRecord:
    raw = source.raw
    for field in ("batch_no", "sku_code"):
        if not raw[field].strip():
            raise DataSourceError(
                f"Blank required value for {field} at "
                f"{source.ref.source_file}:{source.ref.source_row}"
            )
    return BatchRecord(
        source=source,
        batch_no=raw["batch_no"],
        sku_code=raw["sku_code"],
        mfg_date=_parse_optional_date(raw["mfg_date"], source, "mfg_date"),
        expiry_date=_parse_optional_date(raw["expiry_date"], source, "expiry_date"),
        batch_qty_packs=_parse_integer(
            raw["batch_qty_packs"], source, "batch_qty_packs"
        ),
    )


def _stockist_record(source: SourceRow) -> StockistRecord:
    if not source.raw["stockist_code"].strip():
        raise DataSourceError(
            f"Blank required value for stockist_code at "
            f"{source.ref.source_file}:{source.ref.source_row}"
        )
    return StockistRecord(
        source=source,
        stockist_code=source.raw["stockist_code"],
        stockist_name=source.raw["stockist_name"],
    )


def _sku_record(source: SourceRow) -> SkuRecord:
    if not source.raw["sku_code"].strip():
        raise DataSourceError(
            f"Blank required value for sku_code at "
            f"{source.ref.source_file}:{source.ref.source_row}"
        )
    return SkuRecord(
        source=source,
        sku_code=source.raw["sku_code"],
        product_description=source.raw["product_description"],
    )


def _parse_optional_date(
    value: str, source: SourceRow, field: str
) -> date | None:
    value = value.strip()
    if not value:
        return None
    for date_format in DATE_FORMATS:
        try:
            return datetime.strptime(value, date_format).date()
        except ValueError:
            continue
    named_date = NAMED_DATE_PATTERN.fullmatch(value)
    if named_date:
        day, month, year = named_date.groups()
        try:
            return date(int(year), MONTH_NUMBERS[month.lower()], int(day))
        except (KeyError, ValueError):
            pass
    raise DataSourceError(
        f"Invalid date in {field} at "
        f"{source.ref.source_file}:{source.ref.source_row}"
    )


def _parse_integer(value: str, source: SourceRow, field: str) -> int:
    try:
        return int(value.strip())
    except ValueError as error:
        raise DataSourceError(
            f"Invalid integer in {field} at "
            f"{source.ref.source_file}:{source.ref.source_row}"
        ) from error


def _parse_optional_decimal(
    value: str, source: SourceRow, field: str
) -> Decimal | None:
    value = value.strip()
    if not value:
        return None
    if not AMOUNT_PATTERN.fullmatch(value):
        raise DataSourceError(
            f"Invalid amount in {field} at "
            f"{source.ref.source_file}:{source.ref.source_row}"
        )
    try:
        amount = Decimal(value.replace(",", ""))
    except InvalidOperation as error:
        raise DataSourceError(
            f"Invalid amount in {field} at "
            f"{source.ref.source_file}:{source.ref.source_row}"
        ) from error
    if not amount.is_finite():
        raise DataSourceError(
            f"Non-finite amount in {field} at "
            f"{source.ref.source_file}:{source.ref.source_row}"
        )
    return amount
