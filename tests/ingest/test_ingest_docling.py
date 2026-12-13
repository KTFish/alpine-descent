import csv
from pathlib import Path

import pytest
from src.ingest.docling_job import select_samples


def test_docling_sample_uses_only_approved_manifest_pages(tmp_path: Path) -> None:
    manifest = tmp_path / "manifest.csv"
    with manifest.open("w", encoding="utf-8", newline="") as stream:
        writer = csv.writer(stream)
        writer.writerow(["sha256", "path", "page_range", "pages_under_50_chars"])
        writer.writerow(["1" * 64, "DoPs/Fasteners/Example.pdf", "2-3;5", 0])
        writer.writerow(["2" * 64, "practice_set/SFS_test_set_5.pdf", "1", 0])

    (sample,) = select_samples(manifest, ["Example.pdf:2-3"])
    assert list(sample.pages) == [2, 3]
    assert sample.path.as_posix() == "DoPs/Fasteners/Example.pdf"
    with pytest.raises(ValueError, match="outside the approved manifest"):
        select_samples(manifest, ["Example.pdf:3-5"])
    with pytest.raises(ValueError, match="Invalid sample manifest entry"):
        select_samples(manifest, ["SFS_test_set_5.pdf:1"])
