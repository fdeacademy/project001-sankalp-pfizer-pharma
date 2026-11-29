"""Package the supplied synthetic source extracts for the read-only workbench."""

import argparse
import csv
import hashlib
import json
import os
import shutil
import tempfile
from pathlib import Path
from typing import TypedDict

from agent.data_access import SourceDataset


class FileMetadata(TypedDict):
    rows_excluding_header: int
    bytes: int
    sha256: str


class DatasetCounts(TypedDict):
    claim_rows: int
    batch_rows: int
    stockist_rows: int
    sku_rows: int


class PackageManifest(TypedDict):
    format_version: int
    dataset_counts: DatasetCounts
    files: dict[str, FileMetadata]
    source_row_map_sha256: str | None


REQUIRED_FILES = (
    "expiry_claims.csv",
    "batch_master.csv",
    "stockist_master.csv",
    "sku_master.csv",
    "claim_emails.csv",
    "cnf_stock_snapshot.csv",
    "primary_sales.csv",
)
PROJECT_ROOT = Path(__file__).resolve().parent
DEFAULT_SOURCE = PROJECT_ROOT / "data" / "refined"
DEFAULT_DESTINATION = PROJECT_ROOT / "data" / "packaged"
SOURCE_ROW_MAP = "source_row_map.json"


def _sha256(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def _atomic_copy(source: Path, destination: Path) -> None:
    with tempfile.NamedTemporaryFile(
        dir=destination.parent,
        prefix=f".{destination.name}.",
        suffix=".tmp",
        delete=False,
    ) as temporary:
        temporary_path = Path(temporary.name)
    try:
        shutil.copyfile(source, temporary_path)
        os.replace(temporary_path, destination)
    finally:
        temporary_path.unlink(missing_ok=True)


def package_data(source: Path, destination: Path) -> PackageManifest:
    """Validate and copy the four required CSVs, then write a hash manifest."""
    source = source.expanduser().resolve()
    destination = destination.expanduser().resolve()
    source_dataset = SourceDataset.load(source)
    destination.mkdir(parents=True, exist_ok=True)

    file_manifest: dict[str, FileMetadata] = {}
    for filename in REQUIRED_FILES:
        source_file = source / filename
        destination_file = destination / filename
        _atomic_copy(source_file, destination_file)
        with source_file.open(encoding="utf-8-sig", newline="") as stream:
            row_count = sum(1 for _ in csv.reader(stream)) - 1
        file_manifest[filename] = {
            "rows_excluding_header": row_count,
            "bytes": destination_file.stat().st_size,
            "sha256": _sha256(destination_file),
        }

    source_row_map = source / SOURCE_ROW_MAP
    source_row_map_hash = None
    if source_row_map.is_file():
        packaged_row_map = destination / SOURCE_ROW_MAP
        _atomic_copy(source_row_map, packaged_row_map)
        source_row_map_hash = _sha256(packaged_row_map)

    packaged = SourceDataset.load(destination)
    packaged_counts: DatasetCounts = {
        "claim_rows": len(packaged.claims),
        "batch_rows": len(packaged.batches),
        "stockist_rows": len(packaged.stockists),
        "sku_rows": len(packaged.skus),
    }
    expected_counts: DatasetCounts = {
        "claim_rows": len(source_dataset.claims),
        "batch_rows": len(source_dataset.batches),
        "stockist_rows": len(source_dataset.stockists),
        "sku_rows": len(source_dataset.skus),
    }
    if packaged_counts != expected_counts:
        raise ValueError("Packaged source row counts do not match validated inputs")

    manifest: PackageManifest = {
        "format_version": 1,
        "dataset_counts": packaged_counts,
        "files": file_manifest,
        "source_row_map_sha256": source_row_map_hash,
    }
    manifest_path = destination / "manifest.json"
    manifest_tmp = destination / ".manifest.json.tmp"
    manifest_tmp.write_text(
        json.dumps(manifest, indent=2) + "\n",
        encoding="utf-8",
    )
    os.replace(manifest_tmp, manifest_path)
    return manifest


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--source", type=Path, default=DEFAULT_SOURCE)
    parser.add_argument("--destination", type=Path, default=DEFAULT_DESTINATION)
    args = parser.parse_args()

    manifest = package_data(args.source, args.destination)
    total_bytes = sum(item["bytes"] for item in manifest["files"].values())
    print(
        f"Packaged {len(manifest['files'])} required CSVs "
        f"({total_bytes:,} bytes) to {args.destination.resolve()}"
    )
    print(
        "Rows: "
        + ", ".join(
            f"{name}={count}"
            for name, count in manifest["dataset_counts"].items()
        )
    )
    print("Manifest: manifest.json")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
