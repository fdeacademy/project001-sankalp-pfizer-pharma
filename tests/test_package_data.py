import hashlib
import json
from pathlib import Path

from agent.data_access import SourceDataset
from package_data import REQUIRED_FILES, package_data


PROJECT_ROOT = Path(__file__).resolve().parents[1]
SOURCE_DATA = PROJECT_ROOT / "data" / "refined"


def test_package_contains_only_required_sources_and_validates_hashes(tmp_path: Path):
    destination = tmp_path / "package"
    manifest = package_data(SOURCE_DATA, destination)

    packaged_files = {path.name for path in destination.iterdir()}
    assert packaged_files == {
        *REQUIRED_FILES,
        "source_row_map.json",
        "manifest.json",
    }
    assert manifest["dataset_counts"] == {
        "claim_rows": 4503,
        "batch_rows": 663,
        "stockist_rows": 156,
        "sku_rows": 36,
    }
    for filename in REQUIRED_FILES:
        expected_hash = hashlib.sha256(
            (SOURCE_DATA / filename).read_bytes()
        ).hexdigest()
        assert manifest["files"][filename]["sha256"] == expected_hash
        assert (
            (destination / filename).stat().st_size
            == manifest["files"][filename]["bytes"]
        )
    expected_row_map_hash = hashlib.sha256(
        (SOURCE_DATA / "source_row_map.json").read_bytes()
    ).hexdigest()
    assert manifest["source_row_map_sha256"] == expected_row_map_hash
    assert len(SourceDataset.load(destination).claims) == 4503


def test_repackaging_updates_known_files_without_deleting_unrelated_files(
    tmp_path: Path,
):
    destination = tmp_path / "package"
    destination.mkdir()
    unrelated = destination / "keep.txt"
    unrelated.write_text("unrelated file", encoding="utf-8")

    package_data(SOURCE_DATA, destination)

    assert unrelated.read_text(encoding="utf-8") == "unrelated file"
    manifest = json.loads((destination / "manifest.json").read_text(encoding="utf-8"))
    assert set(manifest["files"]) == set(REQUIRED_FILES)
